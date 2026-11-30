// The client cannot choose a backend host, workspace, or unvalidated source scope.
import {createHash} from "node:crypto";
import {normalizeQuestion} from "./retrieval.ts";
import {UUID} from "./retrieval-validation.ts";
import {assertHybridBinding, validateHybridSearch, validateHybridSnapshot} from "./hybrid-validation.ts";
import {assertContextBinding, CONTEXT_ERROR_CODES, validateContext, validateContextRequest} from "./context-validation.ts";

const BASE = "http://127.0.0.1:8000/api/v1/";
const MESSAGES: Record<string, string> = {
  CONTEXT_UNAVAILABLE: "Context preparation is unavailable. Check local setup and the saved search.",
  CONTEXT_BUDGET_EXCEEDED: "The shared retrieval budget cannot admit this context operation.",
  CONTEXT_INCOMPLETE: "The context operation is incomplete. Its existing reservation is retained; do not resend it with a new key.",
  IDEMPOTENCY_CONFLICT: "This request key was already used for different content.",
  NOT_FOUND: "The saved search or context was not found.",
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
  if (path === "contexts" && method === "POST") return true;
  const parts = path.split("/");
  return method === "GET" && parts.length === 2 && parts[0] === "contexts" && UUID.test(parts[1]);
}
export async function proxyContext(path: string, method: "GET" | "POST", body?: unknown, fetcher: typeof fetch = fetch, key?: string, signal?: AbortSignal) {
  if (!route(path, method)) return error(400, "INVALID_REQUEST", "Unknown context route or query.");
  let checkedBody: ReturnType<typeof validateContextRequest> | undefined;
  try {if (method === "POST") {checkedBody = validateContextRequest(body); if (!key || !UUID.test(key)) throw new Error();}}
  catch {return error(400, "INVALID_REQUEST", "Provide the saved search and its original question.");}
  const deadline = AbortSignal.any([signal ?? new AbortController().signal, AbortSignal.timeout(65000)]);
  async function upstream(target: string, verb: "GET" | "POST", data?: unknown) {
    const response = await fetcher(new URL(target, BASE), {
      method: verb, headers: {Accept: "application/json", ...(verb === "POST" ? {"Content-Type": "application/json", "Idempotency-Key": key!} : {})},
      ...(verb === "POST" ? {body: JSON.stringify(data)} : {}), redirect: "error", cache: "no-store", signal: deadline,
    });
    const bytes = await bounded(response.body, 2_000_000, deadline);
    return {response, value: JSON.parse(new TextDecoder().decode(bytes))};
  }
  async function canonical(searchId: string) {
    const saved = await upstream(`hybrid/searches/${searchId}`, "GET"); if (saved.response.status !== 200) throw new Error();
    const search = validateHybridSearch(saved.value); if (search.id !== searchId) throw new Error();
    const pinned = await upstream(`hybrid/snapshots/${search.snapshot_id}`, "GET"); if (pinned.response.status !== 200) throw new Error();
    assertHybridBinding(search, validateHybridSnapshot(pinned.value)); return search;
  }
  try {
    if (checkedBody) {
      const search = await canonical(checkedBody.search_id);
      if (search.query_hash !== createHash("sha256").update(normalizeQuestion(checkedBody.question)).digest("hex")) throw new Error();
    }
    const {response, value} = await upstream(path, method, checkedBody);
    if (!response.ok) {
      if (!value || typeof value !== "object" || Array.isArray(value) || Object.keys(value).sort().join(",") !== "code,message,request_id,retryable" || ![400,404,409,413,415,422,429,500,503].includes(response.status) || !CONTEXT_ERROR_CODES.includes(value.code) || !UUID.test(value.request_id) || typeof value.retryable !== "boolean") throw new Error();
      return error(response.status, value.code, MESSAGES[value.code] ?? "Context preparation stopped safely. Check local setup and saved source eligibility.", value.retryable, value.request_id);
    }
    if (response.status !== 200) throw new Error();
    const result = validateContext(value);
    if ((method === "GET" && result.id !== path.split("/")[1]) || (checkedBody && result.search_id !== checkedBody.search_id)) throw new Error();
    const search = await canonical(result.search_id); assertContextBinding(result, search);
    if (checkedBody && result.query_hash !== createHash("sha256").update(normalizeQuestion(checkedBody.question)).digest("hex")) throw new Error();
    return Response.json(result, {status: 200, headers: {"Cache-Control": "no-store"}});
  } catch {return error(502, "BACKEND_UNAVAILABLE", "The local API did not return a valid, source-bound context. Check that it is running.");}
}
export async function submitContext(request: Request, path: string, fetcher: typeof fetch = fetch) {
  const host = request.headers.get("host") ?? new URL(request.url).host;
  if (!["127.0.0.1:3000", "localhost:3000"].includes(host) || request.headers.get("origin") !== `http://${host}`) return error(403, "INVALID_ORIGIN", "Use the local Question page to prepare context.");
  if (!route(path, "POST")) return error(400, "INVALID_REQUEST", "Unknown context route.");
  if (!/^application\/json(?:;|$)/i.test(request.headers.get("content-type") ?? "")) return error(415, "INVALID_REQUEST", "Provide JSON for context preparation.");
  const key = request.headers.get("idempotency-key") ?? undefined;
  if (!key || !UUID.test(key)) return error(400, "INVALID_REQUEST", "Provide a context request key.");
  try {
    const bytes = await bounded(request.body, 16000, AbortSignal.any([request.signal, AbortSignal.timeout(8000)]));
    const body = validateContextRequest(JSON.parse(new TextDecoder().decode(bytes)));
    return proxyContext(path, "POST", body, fetcher, key, request.signal);
  } catch (cause) {return error(cause instanceof RangeError ? 413 : 400, "INVALID_REQUEST", "Provide the saved search and its original question.");}
}
