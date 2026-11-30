// The client cannot choose a backend host, workspace, or unvalidated source scope.
import {createHash} from "node:crypto";
import {normalizeQuestion} from "./retrieval.ts";
import {UUID} from "./retrieval-validation.ts";
import {assertHybridBinding, validateHybridSearch, validateHybridSnapshot} from "./hybrid-validation.ts";
import {assertContextBinding, validateContext} from "./context-validation.ts";
import {assertCitationSource, assertDraftBinding, DRAFT_ERROR_CODES, validateDraft, validateDraftRequest} from "./evidence-draft-validation.ts";
import type {DocumentDetail} from "./ingestion";
import type {ChunkDetail} from "./chunking";

const BASE = "http://127.0.0.1:8000/api/v1/";
const MESSAGES: Record<string, string> = {
  DRAFT_LIMIT_REACHED: "Two drafts are already active. Wait for a saved operation to finish.",
  DRAFT_UNAVAILABLE: "Draft generation is unavailable. Check local setup and the saved search.",
  DRAFT_BUDGET_EXCEEDED: "The shared evidence budget cannot admit this draft operation.",
  DRAFT_INCOMPLETE: "The draft operation is incomplete. Its existing reservation is retained; do not resend it with a new key.",
  IDEMPOTENCY_CONFLICT: "This request key was already used for different content.",
  NOT_FOUND: "The saved draft or prepared context was not found.",
  SNAPSHOT_REVOKED: "A source changed or became ineligible. Prepare a new snapshot after source review.",
  FILTER_SCOPE_MISMATCH: "The saved search scope could not be verified. Refresh your search and filters.",
};
function error(status: number, code: string, message: string, retryable = status >= 500, request_id = crypto.randomUUID()) {
  return Response.json({code, message, retryable, request_id}, {status, headers: {"Cache-Control": "no-store"}});
}
async function bounded(body: ReadableStream<Uint8Array> | null, max: number, signal: AbortSignal) {
  signal.throwIfAborted(); if (!body) return new Uint8Array();
  const reader = body.getReader(), chunks: Uint8Array[] = []; let size = 0, abort = () => {};
  const cancelled = new Promise<never>((_, reject) => {abort = () => reject(new Error("Request deadline reached.")); signal.addEventListener("abort", abort, {once: true}); if (signal.aborted) abort();});
  try {
    while (true) {const item = await Promise.race([reader.read(), cancelled]); if (item.done) break; size += item.value.byteLength; if (size > max) throw new RangeError(); chunks.push(item.value);}
  } catch (cause) {void reader.cancel().catch(() => {}); throw cause;}
  finally {signal.removeEventListener("abort", abort); reader.releaseLock();}
  const bytes = new Uint8Array(size); let offset = 0;
  for (const chunk of chunks) {bytes.set(chunk, offset); offset += chunk.length;}
  return bytes;
}
function route(path: string, method: string) {
  if (path === "evidence-drafts" && method === "POST") return true;
  const parts = path.split("/");
  return method === "GET" && parts.length === 2 && parts[0] === "evidence-drafts" && UUID.test(parts[1]);
}
export async function proxyDraft(path: string, method: "GET" | "POST", body?: unknown, fetcher: typeof fetch = fetch, key?: string, signal?: AbortSignal) {
  if (!route(path, method)) return error(400, "INVALID_REQUEST", "Unknown draft route or query.");
  let checkedBody: ReturnType<typeof validateDraftRequest> | undefined;
  try {if (method === "POST") {checkedBody = validateDraftRequest(body); if (!key || !UUID.test(key)) throw new Error();}}
  catch {return error(400, "INVALID_REQUEST", "Provide the prepared context and its original question.");}
  const deadline = AbortSignal.any([signal ?? new AbortController().signal, AbortSignal.timeout(35000)]);
  async function upstream(target: string, verb: "GET" | "POST", data?: unknown) {
    deadline.throwIfAborted();
    const response = await fetcher(new URL(target, BASE), {
      method: verb, headers: {Accept: "application/json", ...(verb === "POST" ? {"Content-Type": "application/json", "Idempotency-Key": key!} : {})},
      ...(verb === "POST" ? {body: JSON.stringify(data)} : {}), redirect: "error", cache: "no-store", signal: deadline,
    });
    const bytes = await bounded(response.body, 2_000_000, deadline);
    return {response, value: JSON.parse(new TextDecoder().decode(bytes))};
  }
  async function canonical(contextId: string) {
    const saved = await upstream(`contexts/${contextId}`, "GET"); if (saved.response.status !== 200) throw new Error();
    const context = validateContext(saved.value); if (context.id !== contextId) throw new Error();
    const savedSearch = await upstream(`hybrid/searches/${context.search_id}`, "GET"); if (savedSearch.response.status !== 200) throw new Error();
    const search = validateHybridSearch(savedSearch.value); if (search.id !== context.search_id) throw new Error();
    const pinned = await upstream(`hybrid/snapshots/${search.snapshot_id}`, "GET"); if (pinned.response.status !== 200) throw new Error();
    const snapshot = validateHybridSnapshot(pinned.value);
    assertHybridBinding(search, snapshot); assertContextBinding(context, search); return {context, snapshot};
  }
  try {
    if (checkedBody) {
      const {context} = await canonical(checkedBody.context_id);
      if (context.query_hash !== createHash("sha256").update(normalizeQuestion(checkedBody.question)).digest("hex")) throw new Error();
    }
    const {response, value} = await upstream(path, method, checkedBody);
    if (!response.ok) {
      if (!value || typeof value !== "object" || Array.isArray(value) || Object.keys(value).sort().join(",") !== "code,message,request_id,retryable" || ![400,404,409,413,415,422,429,500,503].includes(response.status) || !DRAFT_ERROR_CODES.includes(value.code) || !UUID.test(value.request_id) || typeof value.retryable !== "boolean") throw new Error();
      return error(response.status, value.code, MESSAGES[value.code] ?? "Draft generation stopped safely. Check local setup and saved source eligibility.", value.retryable, value.request_id);
    }
    if (![200,202].includes(response.status)) throw new Error();
    const result = validateDraft(value);
    if ((method === "GET" && result.id !== path.split("/")[1]) || (checkedBody && result.context_id !== checkedBody.context_id)) throw new Error();
    const {context, snapshot} = await canonical(result.context_id); assertDraftBinding(result, context);
    const documents = new Map<string, DocumentDetail>();
    const chunks = new Map<string, ChunkDetail>();
    for (const citation of result.citations) {
      const member = snapshot.members.find(m => m.document_id === citation.document_id && m.version_id === citation.version_id);
      if (!member || member.metadata_revision_id !== citation.metadata_revision_id) throw new Error();
      if (!documents.has(citation.document_id)) {
        const document = await upstream(`documents/${citation.document_id}`, "GET");
        if (document.response.status !== 200) throw new Error();
        documents.set(citation.document_id, document.value as DocumentDetail);
      }
      const source = documents.get(citation.document_id)!;
      if (source.document.id !== citation.document_id) throw new Error();
      const version = source.versions.find(v => v.id === citation.version_id && v.document_id === citation.document_id);
      if (!version) throw new Error();
      // Content version and bibliography revision are pinned independently by the search snapshot.
      // Resolve only the exact pinned revision within this same canonical document.
      const metadata = source.document.metadata_revision_id === citation.metadata_revision_id
        ? source.document.metadata
        : source.versions.find(v => v.document_id === citation.document_id && v.metadata_revision_id === citation.metadata_revision_id)?.metadata;
      if (!metadata || metadata.title !== citation.title || metadata.doi !== citation.doi || metadata.canonical_url !== citation.canonical_url) throw new Error();
      if (!chunks.has(citation.chunk_id)) {
        const chunk = await upstream(`chunks/${citation.chunk_id}`, "GET"); if (chunk.response.status !== 200) throw new Error();
        chunks.set(citation.chunk_id, chunk.value as ChunkDetail);
      }
      assertCitationSource(citation, chunks.get(citation.chunk_id)!, context);
    }
    if (checkedBody && result.query_hash !== createHash("sha256").update(normalizeQuestion(checkedBody.question)).digest("hex")) throw new Error();
    return Response.json(result, {status: response.status, headers: {"Cache-Control": "no-store"}});
  } catch {return error(502, "BACKEND_UNAVAILABLE", "The local API did not return a valid, source-bound draft. Check that it is running.");}
}
export async function submitDraft(request: Request, path: string, fetcher: typeof fetch = fetch) {
  const host = request.headers.get("host") ?? new URL(request.url).host;
  if (!["127.0.0.1:3000", "localhost:3000"].includes(host) || request.headers.get("origin") !== `http://${host}`) return error(403, "INVALID_ORIGIN", "Use the local Question page to prepare context.");
  if (!route(path, "POST")) return error(400, "INVALID_REQUEST", "Unknown draft route.");
  if (!/^application\/json(?:;|$)/i.test(request.headers.get("content-type") ?? "")) return error(415, "INVALID_REQUEST", "Provide JSON for draft generation.");
  const key = request.headers.get("idempotency-key") ?? undefined;
  if (!key || !UUID.test(key)) return error(400, "INVALID_REQUEST", "Provide a draft request key.");
  try {
    const bytes = await bounded(request.body, 16000, AbortSignal.any([request.signal, AbortSignal.timeout(8000)]));
    const body = validateDraftRequest(JSON.parse(new TextDecoder().decode(bytes)));
    return proxyDraft(path, "POST", body, fetcher, key, request.signal);
  } catch (cause) {return error(cause instanceof RangeError ? 413 : 400, "INVALID_REQUEST", "Provide the prepared context and its original question.");}
}
