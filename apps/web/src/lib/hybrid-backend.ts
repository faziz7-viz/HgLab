// Fixed local API boundary. Client input never chooses the upstream host or scope.
import {createHash} from "node:crypto";
import {normalizeQuestion} from "./retrieval.ts";
import {UUID} from "./retrieval-validation.ts";
import {assertHybridBinding, HYBRID_ERROR_CODES, MAX_FILTERED_REQUEST_BYTES, validateHybridEnvelope, validateHybridOptions, validateHybridPage, validateHybridPrepare, validateHybridRequest, validateHybridRetry, validateHybridSearch, validateHybridSnapshot} from "./hybrid-validation.ts";

const BASE = "http://127.0.0.1:8000/api/v1/";
const MESSAGES: Record<string, string> = {
  HYBRID_STAGE_INCOMPLETE: "Hybrid preparation stopped before both indexes were verified. Check status before retrying.",
  HYBRID_UNAVAILABLE: "Hybrid search is unavailable. Check local setup and snapshot readiness.",
  FILTER_SCOPE_MISMATCH: "The search scope could not be verified. Refresh the snapshot and filters.",
  SNAPSHOT_NOT_READY: "This snapshot is still being prepared. Refresh its status.",
  SNAPSHOT_REVOKED: "A source changed or became ineligible. Prepare a new snapshot after source review.",
  RETRY_NOT_ALLOWED: "This snapshot has no retry available.",
  DENSE_BUDGET_EXCEEDED: "The embedding budget cannot admit this operation.",
  DENSE_LIMIT_EXCEEDED: "The selection or question exceeds the retrieval limits.",
  EMBEDDING_UNCERTAIN: "The embedding outcome is uncertain. Its reservation remains charged; inspect local status.",
  IDEMPOTENCY_CONFLICT: "This request key was already used for different content.",
  NOT_FOUND: "The saved snapshot or search was not found.",
};
function error(status: number, code: string, message: string, retryable = status >= 500, request_id = crypto.randomUUID()) {
  return Response.json({code, message, retryable, request_id}, {status, headers: {"Cache-Control": "no-store"}});
}
async function bounded(body: ReadableStream<Uint8Array> | null, max: number, signal: AbortSignal) {
  signal.throwIfAborted();
  if (!body) return new Uint8Array();
  const reader = body.getReader(), chunks: Uint8Array[] = [];
  let size = 0, abort = () => {};
  const cancelled = new Promise<never>((_, reject) => {
    abort = () => reject(new Error("Request deadline reached."));
    signal.addEventListener("abort", abort, {once: true});
    if (signal.aborted) abort();
  });
  try {
    while (true) {
      const item = await Promise.race([reader.read(), cancelled]);
      if (item.done) break;
      size += item.value.byteLength;
      if (size > max) throw new RangeError();
      chunks.push(item.value);
    }
  } catch (cause) {
    void reader.cancel().catch(() => {}); throw cause;
  } finally { signal.removeEventListener("abort", abort); reader.releaseLock(); }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length; }
  return bytes;
}
function route(path: string, method: string) {
  if (path.includes("?") || path.includes("#") || path.length > 150) return null;
  if (path === "hybrid/options" && method === "GET") return validateHybridOptions;
  if (path === "hybrid/snapshots") return method === "GET" ? validateHybridPage : method === "POST" ? validateHybridEnvelope : null;
  if (path === "hybrid/search" && method === "POST") return validateHybridSearch;
  const parts = path.split("/");
  if (parts[0] !== "hybrid" || !UUID.test(parts[2] ?? "")) return null;
  if (parts.length === 3 && method === "GET") {
    if (parts[1] === "snapshots") return validateHybridSnapshot;
    if (parts[1] === "searches") return validateHybridSearch;
  }
  if (parts.length === 4 && parts[1] === "snapshots" && parts[3] === "retry" && method === "POST") return validateHybridEnvelope;
  return null;
}
function payload(path: string, value: unknown) {
  if (path === "hybrid/search") return validateHybridRequest(value);
  if (path === "hybrid/snapshots") return validateHybridPrepare(value);
  if (path.endsWith("/retry")) return validateHybridRetry(value);
  throw new Error();
}
export async function proxyHybrid(path: string, method: "GET" | "POST", body?: unknown, fetcher: typeof fetch = fetch, key?: string, signal?: AbortSignal) {
  const check = route(path, method);
  if (!check) return error(400, "INVALID_REQUEST", "Unknown hybrid route or query.");
  let checkedBody: any;
  try {
    if (method === "POST") {
      checkedBody = payload(path, body);
      if (!path.endsWith("/retry") && (!key || !UUID.test(key))) throw new Error();
    }
  } catch { return error(400, "INVALID_REQUEST", "Check the snapshot, question, filters, and search settings."); }
  const deadline = AbortSignal.any([signal ?? new AbortController().signal, AbortSignal.timeout(path === "hybrid/search" ? 65000 : 30000)]);
  async function upstream(target: string, verb: string, data?: unknown) {
    const response = await fetcher(new URL(target, BASE), {
      method: verb, headers: {Accept: "application/json", ...(verb === "POST" ? {"Content-Type": "application/json"} : {}), ...(verb === "POST" && key ? {"Idempotency-Key": key} : {})},
      ...(verb === "POST" ? {body: JSON.stringify(data)} : {}), redirect: "error", cache: "no-store", signal: deadline,
    });
    const bytes = await bounded(response.body, 2_000_000, deadline);
    return {response, value: JSON.parse(new TextDecoder().decode(bytes))};
  }
  try {
    const {response, value} = await upstream(path, method, checkedBody);
    if (!response.ok) {
      if (!value || typeof value !== "object" || Array.isArray(value) || Object.keys(value).sort().join(",") !== "code,message,request_id,retryable" || ![400,404,409,413,415,422,429,500,503].includes(response.status) || !HYBRID_ERROR_CODES.includes(value.code) || !UUID.test(value.request_id) || typeof value.retryable !== "boolean") throw new Error();
      return error(response.status, value.code, MESSAGES[value.code] ?? "Hybrid retrieval stopped safely. Check local setup, source eligibility, and snapshot status.", value.retryable, value.request_id);
    }
    const expected = method === "POST" && path !== "hybrid/search" ? 202 : 200;
    if (response.status !== expected) throw new Error();
    const checked = check(value);
    const parts = path.split("/");
    if (method === "GET" && parts.length === 3 && (checked as any).id !== parts[2]) throw new Error();
    if (method === "POST" && path !== "hybrid/search") {
      const envelope = validateHybridEnvelope(checked);
      if (path === "hybrid/snapshots" && envelope.snapshot.dense_snapshot_id !== checkedBody.dense_snapshot_id) throw new Error();
      if (path.endsWith("/retry") && (envelope.snapshot.id !== parts[2] || envelope.reused)) throw new Error();
    }
    if (path === "hybrid/search" || parts[1] === "searches") {
      const result = validateHybridSearch(checked);
      const pinned = await upstream(`hybrid/snapshots/${result.snapshot_id}`, "GET");
      if (pinned.response.status !== 200) throw new Error();
      const snapshot = validateHybridSnapshot(pinned.value);
      assertHybridBinding(result, snapshot, path === "hybrid/search" ? checkedBody : undefined, path === "hybrid/search" ? createHash("sha256").update(normalizeQuestion(checkedBody.question)).digest("hex") : undefined);
    }
    return Response.json(checked, {status: expected, headers: {"Cache-Control": "no-store"}});
  } catch { return error(502, "BACKEND_UNAVAILABLE", "The local API did not return a valid hybrid response. Check that it is running."); }
}
export async function submitHybrid(request: Request, path: string, fetcher: typeof fetch = fetch) {
  const host = request.headers.get("host") ?? new URL(request.url).host;
  if (!["127.0.0.1:3000", "localhost:3000"].includes(host) || request.headers.get("origin") !== `http://${host}`) return error(403, "INVALID_ORIGIN", "Use the local Question page for hybrid search.");
  if (!route(path, "POST")) return error(400, "INVALID_REQUEST", "Unknown hybrid route.");
  if (!/^application\/json(?:;|$)/i.test(request.headers.get("content-type") ?? "")) return error(415, "INVALID_REQUEST", "Provide JSON for hybrid search.");
  const key = request.headers.get("idempotency-key") ?? undefined;
  if (!path.endsWith("/retry") && (!key || !UUID.test(key))) return error(400, "INVALID_REQUEST", "Start a new retrieval request.");
  try {
    const maximum = path === "hybrid/search" ? MAX_FILTERED_REQUEST_BYTES : 16000;
    const bytes = await bounded(request.body, maximum, AbortSignal.any([request.signal, AbortSignal.timeout(8000)]));
    const body = payload(path, JSON.parse(new TextDecoder().decode(bytes)));
    return proxyHybrid(path, "POST", body, fetcher, key, request.signal);
  } catch (cause) { return error(cause instanceof RangeError ? 413 : 400, "INVALID_REQUEST", "Check the snapshot, question, filters, and search settings."); }
}
