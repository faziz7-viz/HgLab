import assert from "node:assert/strict";
import test from "node:test";
import { NextRequest } from "next/server.js";
import { proxyRequest, submitDiagnostic } from "../src/lib/backend.ts";

const canary = "M01_FAKE_SECRET_DO_NOT_SEND";
const id = "14b85ca1-4e4a-4e88-b979-a5213d03b583";
const record = { request_id: id, trace_id: id, status: "succeeded", trace_delivery_status: "disabled", created_at: "2026-10-30T00:00:00Z", code: null, message: "Request saved.", retryable: false };

test("success allows only the known record fields", async () => {
  const response = await proxyRequest("diagnostics", "POST", {mode:"success"}, async () => new Response(JSON.stringify({...record, api_key:canary}), {status:201}));
  assert.equal(response.status, 201);
  assert.deepEqual(await response.json(), record);
});

test("invalid user data never reaches backend", async () => {
  let calls = 0;
  const response = await proxyRequest("diagnostics", "POST", {mode:"success", extra:canary}, async () => { calls++; throw new Error(canary); });
  assert.equal(response.status, 400);
  assert.equal(calls, 0);
  assert.ok(!(await response.text()).includes(canary));
});

test("provider errors and malformed upstream JSON are not exposed", async () => {
  for (const fetcher of [async () => {throw new Error(canary);}, async () => new Response(canary, {status:500}), async () => new Response(JSON.stringify({...record, message:canary}))]) {
    const response = await proxyRequest("diagnostics", "POST", {mode:"success"}, fetcher);
    assert.equal(response.status, 502);
    assert.ok(!(await response.text()).includes(canary));
  }
});

test("only loopback upstreams and fixed paths are allowed", async () => {
  let calls = 0;
  const fetcher = async () => { calls++; return new Response("{}"); };
  for (const base of ["https://example.com", "http://127.0.0.1@evil.example", "http://127.0.0.1:8000/?token=secret"]) {
    assert.equal((await proxyRequest("health", "GET", undefined, fetcher, base)).status, 503);
  }
  assert.equal((await proxyRequest("../private", "GET", undefined, fetcher)).status, 400);
  assert.equal(calls, 0);
});

test("requests forbid redirects and have a deadline", async () => {
  let seen: RequestInit | undefined;
  await proxyRequest("health", "GET", undefined, async (_input, init) => { seen = init; return new Response(JSON.stringify({status:"ok",milestone:"M01"})); });
  assert.equal(seen?.redirect, "error");
  assert.ok(seen?.signal);
});

test("controlled failure retains safe record and ID", async () => {
  const failed = {...record, status:"failed", code:"CONTROLLED_FAILURE", message:"Controlled test failure."};
  const response = await proxyRequest("diagnostics", "POST", {mode:"failure"}, async () => new Response(JSON.stringify(failed), {status:500}));
  assert.equal(response.status, 500);
  assert.deepEqual(await response.json(), failed);
});

test("JSON type confusion is rejected before forwarding", async () => {
  let calls = 0;
  const response = await proxyRequest("diagnostics", "POST", {mode:["success"]}, async () => { calls++; return new Response("{}"); });
  assert.equal(response.status, 400);
  assert.equal(calls, 0);
  const malformed = await proxyRequest("diagnostics", "POST", {mode:"success"}, async () => new Response(JSON.stringify({...record, status:["succeeded"]}),{status:201}));
  assert.equal(malformed.status, 502);
});

test("browser submission accepts the original local origin after Next.js normalizes the URL", async (t) => {
  let calls = 0;
  t.mock.method(globalThis, "fetch", async () => { calls++; return Response.json(record, {status:201}); });
  for (const host of ["127.0.0.1:3000", "localhost:3000"]) {
    const request = new NextRequest(`http://${host}/api/diagnostics`, {
      method:"POST", headers:{host, origin:`http://${host}`, "content-type":"application/json"}, body:'{"mode":"success"}',
    });
    assert.equal(new URL(request.url).hostname, "localhost");
    const response = await submitDiagnostic(request);
    assert.equal(response.status, 201);
    assert.deepEqual(await response.json(), record);
  }
  assert.equal(calls, 2);
});

test("browser submission rejects foreign origins, mismatched hosts and forwarded-header spoofing", async (t) => {
  let calls = 0;
  t.mock.method(globalThis, "fetch", async () => { calls++; return Response.json(record, {status:201}); });
  for (const [host, origin] of [
    ["127.0.0.1:3000", "https://unrelated.example"],
    ["127.0.0.1:3000", "http://127.0.0.1:3001"],
    ["127.0.0.1:3000", "https://127.0.0.1:3000"],
    ["127.0.0.1:3000", "http://localhost:3000"],
    ["127.0.0.1:3000", "null"],
    ["unrelated.example", "http://unrelated.example"],
  ]) {
    const request = new NextRequest("http://127.0.0.1:3000/api/diagnostics", {
      method:"POST", headers:{host, origin, "x-forwarded-host":"unrelated.example", "x-forwarded-proto":"https", "content-type":"application/json"}, body:'{"mode":"success"}',
    });
    assert.equal((await submitDiagnostic(request)).status, 403);
  }
  assert.equal(calls, 0);
});

test("browser submission rejects foreign origin, wrong content type, oversized and malformed input", async () => {
  const base = "http://127.0.0.1:3000/api/diagnostics";
  const foreign = new Request(base,{method:"POST",headers:{origin:"https://unrelated.example","content-type":"application/json"},body:'{"mode":"success"}'});
  assert.equal((await submitDiagnostic(foreign)).status,403);
  const form = new Request(base,{method:"POST",body:"mode=success"});
  assert.equal((await submitDiagnostic(form)).status,415);
  for (const [body,status] of [["x".repeat(513),413],[canary,400]] as const) {
    const response = await submitDiagnostic(new Request(base,{method:"POST",headers:{"content-type":"application/json"},body}));
    assert.equal(response.status,status);
    assert.ok(!(await response.text()).includes(canary));
  }
});

test("unconfirmed trace delivery stays unconfirmed and proxy errors are correlatable", async () => {
  const pending = {...record, trace_delivery_status:"pending"};
  const response = await proxyRequest("diagnostics/" + id, "GET", undefined, async () => new Response(JSON.stringify(pending)));
  assert.equal(response.status,200);
  assert.equal((await response.json()).trace_delivery_status,"pending");
  const unavailable = await proxyRequest("health","GET",undefined,async () => {throw new Error(canary);});
  const error = await unavailable.json();
  assert.match(error.request_id,/^[0-9a-f-]{36}$/);
  assert.equal(error.retryable,true);
});
