import assert from "node:assert/strict";
import test from "node:test";
import {context, search, id} from "./context-fixtures.ts";
import {question, other} from "./hybrid-fixtures.ts";
const module = await import("../src/lib/context.ts").catch(() => ({})) as Record<string, any>;
function deferred() { let resolve!: (value: unknown) => void; const promise = new Promise(res => {resolve = res;}); return {promise, resolve}; }
test("context preparation binds the original question and search and sends a UUID key", async () => {
  assert.equal(typeof module.createEvidenceContext, "function"); let state: any, calls = 0;
  const controller = module.createEvidenceContext({search, question, onChange: (s: any) => state = s, request: async (path: string, init: RequestInit) => {
    calls++; assert.equal(path, "/api/contexts"); assert.deepEqual(JSON.parse(init.body as string), {search_id: id, question}); assert.match(new Headers(init.headers).get("Idempotency-Key")!, /^[a-f0-9-]{36}$/i); return context;
  }});
  await controller.prepare(); assert.equal(state.result.id, id); assert.equal(calls, 1); controller.dispose();
  const wrong = module.createEvidenceContext({search, question: "different question", onChange: (s: any) => state = s, request: async () => {calls++; return context;}});
  await wrong.prepare(); assert.equal(calls, 1); assert.equal(state.result, null); assert.ok(state.error); wrong.dispose();
});
test("disposed or cancelled context requests cannot restore stale results even when transport ignores abort", async () => {
  assert.equal(typeof module.createEvidenceContext, "function");
  for (const action of ["dispose", "cancel"]) {
    let state: any, signal: AbortSignal | undefined; const wait = deferred(), entered = deferred();
    const controller = module.createEvidenceContext({search, question, onChange: (s: any) => state = s, request: async (_: string, init: RequestInit) => {signal = init.signal as AbortSignal; entered.resolve(null); return wait.promise;}});
    const pending = controller.prepare(); await entered.promise; controller[action](); wait.resolve(context); await pending;
    assert.equal(signal?.aborted, true); assert.equal(state.result, null);
  }
});
test("source inspection rejects mismatched canonical source identity and late source responses", async () => {
  assert.equal(typeof module.createEvidenceContext, "function"); let state: any;
  const controller = module.createEvidenceContext({search, question, onChange: (s: any) => state = s, request: async (path: string) => path === "/api/contexts" ? context : {chunk: {id, document_id: other}}});
  await controller.prepare(); await controller.inspect(id); assert.equal(state.detail, null); assert.ok(state.error); controller.dispose();
});
test("local cancellation and ambiguous errors preserve the operation key and never start concurrent reranks", async () => {
  let state: any; const keys: string[] = [], wait = deferred(), entered = deferred();
  const controller = module.createEvidenceContext({search, question, onChange: (s: any) => state = s, request: async (_: string, init: RequestInit) => {
    keys.push(new Headers(init.headers).get("Idempotency-Key")!); entered.resolve(null); if (keys.length === 1) return wait.promise; throw new Error("The local operation is incomplete.");
  }});
  const first = controller.prepare(); await entered.promise; await controller.prepare(); assert.equal(keys.length, 1);
  controller.cancel(); wait.resolve(context); await first; await controller.prepare();
  assert.equal(keys.length, 2); assert.equal(keys[1], keys[0]); assert.equal(state.result, null); assert.match(state.error, /incomplete/); controller.dispose();
});
test("verified context inspection retains exact mapped source text and disposal blocks a late detail", async () => {
  const text = search.results[0].text, length = Array.from(text).length;
  const detail = {chunk: {id, document_id: id, document_version_id: id, chunk_set_id: id, text, token_count: 7, quantitative_extraction_eligible: false, span_mappings: [{source_span_id: other, chunk_start: 0, chunk_end: length, source_start: 0, source_end: length, role: "body"}], generated_ranges: []}, source_excerpts: [{source_span_id: other, source_start: 0, source_end: length, artifact_start: 0, artifact_end: length, text, context_text: text, context_start: 0, source_length: length}]};
  let state: any, delay = false; const wait = deferred();
  const controller = module.createEvidenceContext({search, question, onChange: (s: any) => state = s, request: async (path: string) => path === "/api/contexts" ? context : delay ? wait.promise : detail});
  await controller.prepare(); await controller.inspect(id); assert.deepEqual(state.detail, detail);
  delay = true; const pending = controller.inspect(id); controller.dispose(); wait.resolve(detail); await pending; assert.equal(state.detail, null);
});
