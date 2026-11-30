import assert from "node:assert/strict";
import test from "node:test";
import {context, search, id} from "./context-fixtures.ts";
import {snapshot, question, other} from "./hybrid-fixtures.ts";
const backend = await import("../src/lib/context-backend.ts").catch(() => ({})) as Record<string, any>;
const body = {search_id: id, question};
const req = (data: unknown, headers: Record<string,string> = {}) => new Request("http://127.0.0.1:3000/api/contexts", {method: "POST", headers: {host: "127.0.0.1:3000", origin: "http://127.0.0.1:3000", "content-type": "application/json", "idempotency-key": id, ...headers}, body: JSON.stringify(data)});
function transport(value: unknown = context, readSearch: unknown = search) { return async (url: URL, init: RequestInit) => {assert.ok(String(url).startsWith("http://127.0.0.1:8000/api/v1/")); assert.equal(init.redirect, "error"); assert.equal(init.cache, "no-store"); return Response.json(String(url).includes("hybrid/searches/") ? readSearch : String(url).includes("hybrid/snapshots/") ? snapshot : value);}; }
test("context proxy rejects unsafe paths, origin, body, scopes and missing key before egress", async () => {
  assert.equal(typeof backend.submitContext, "function"); let calls = 0; const fetcher = async () => {calls++; return Response.json(context);};
  for (const path of ["../contexts", "contexts?workspace=x", `contexts/${id}#x`]) assert.equal((await backend.proxyContext(path, "GET", undefined, fetcher)).status, 400);
  for (const bad of [{...body, workspace_id: other}, {...body, question: " "}, {...body, question: "x".repeat(2001)}]) assert.equal((await backend.submitContext(req(bad), "contexts", fetcher)).status, 400);
  assert.equal((await backend.submitContext(req(body, {origin: "https://evil.test"}), "contexts", fetcher)).status, 403);
  assert.equal((await backend.submitContext(req(body, {"idempotency-key": ""}), "contexts", fetcher)).status, 400);
  assert.equal((await backend.submitContext(req({...body, padding: "x".repeat(16001)}), "contexts", fetcher)).status, 413);
  assert.equal(calls, 0);
});
test("context proxy validates search question before paid POST and binds returned candidates and requested IDs", async () => {
  assert.equal(typeof backend.proxyContext, "function");
  assert.equal((await backend.proxyContext("contexts", "POST", body, transport(), id)).status, 200);
  let posted = false; const mismatch = async (url: URL, init: RequestInit) => {if (init.method === "POST") posted = true; return transport(context, {...search, query_hash: "b".repeat(64)})(url, init);};
  assert.equal((await backend.proxyContext("contexts", "POST", body, mismatch, id)).status, 502); assert.equal(posted, false);
  for (const bad of [{...context, search_id: other}, {...context, candidates: [{...context.candidates[0], candidate: {...context.candidates[0].candidate, text: "foreign"}}]}]) assert.equal((await backend.proxyContext("contexts", "POST", body, transport(bad), id)).status, 502);
  assert.equal((await backend.proxyContext(`contexts/${other}`, "GET", undefined, transport())).status, 502);
  assert.equal((await backend.proxyContext(`contexts/${id}`, "GET", undefined, transport())).status, 200);
});
test("context proxy bounds response streams, keeps safe error text and rechecks revoked scope after POST", async () => {
  assert.equal(typeof backend.proxyContext, "function");
  assert.equal((await backend.proxyContext(`contexts/${id}`, "GET", undefined, async () => new Response("x".repeat(2000001)))).status, 502);
  const safe = await backend.proxyContext(`contexts/${id}`, "GET", undefined, async () => Response.json({code: "CONTEXT_UNAVAILABLE", message: "private provider error", request_id: id, retryable: false}, {status: 503}));
  assert.equal(safe.status, 503); assert.ok(!(await safe.text()).includes("private provider error"));
  let posted = false; const revoked = async (url: URL, init: RequestInit) => {if (init.method === "POST") posted = true; return String(url).includes("hybrid/snapshots/") && posted ? Response.json({...snapshot, status: "revoked"}) : transport()(url, init);};
  assert.equal((await backend.proxyContext("contexts", "POST", body, revoked, id)).status, 502);
});
test("context proxy keeps preflight, write and revalidation inside one deadline and cancellation prevents egress", async () => {
  const timeout = AbortSignal.timeout, deadlines: number[] = [], signals: unknown[] = [];
  AbortSignal.timeout = (ms: number) => {deadlines.push(ms); return timeout(ms);};
  try {
    const response = await backend.proxyContext("contexts", "POST", body, async (url: URL, init: RequestInit) => {signals.push(init.signal); return transport()(url, init);}, id);
    assert.equal(response.status, 200); assert.deepEqual(deadlines, [65000]); assert.equal(signals.length, 5); assert.ok(signals.every(signal => signal === signals[0]));
  } finally {AbortSignal.timeout = timeout;}
  const cancelled = new AbortController(); cancelled.abort(); let calls = 0;
  const request = new Request("http://localhost:3000/api/contexts", {method: "POST", headers: {host: "localhost:3000", origin: "http://localhost:3000", "content-type": "application/json", "idempotency-key": id}, body: JSON.stringify(body), signal: cancelled.signal});
  assert.equal((await backend.submitContext(request, "contexts", async () => {calls++; return Response.json(context);})).status, 400); assert.equal(calls, 0);
});
test("a stalled context response is cancelled without revealing partial upstream text", async () => {
  let started!: () => void, cancelled = false;
  const reading = new Promise<void>(resolve => {started = resolve;});
  const controller = new AbortController();
  const stream = new ReadableStream<Uint8Array>({pull() {started(); return new Promise(() => {});}, cancel() {cancelled = true;}});
  const pending = backend.proxyContext(`contexts/${id}`, "GET", undefined, async () => new Response(stream), undefined, controller.signal);
  await reading; controller.abort(); const response = await pending;
  assert.equal(response.status, 502); assert.equal(cancelled, true); assert.equal((await response.json()).code, "BACKEND_UNAVAILABLE");
});
