import assert from "node:assert/strict";
import test from "node:test";
import { complexTableExclusionLabel } from "../src/lib/ingestion.ts";
import { proxyIngestion, submitImport, submitRetry } from "../src/lib/ingestion-backend.ts";

const id = "14b85ca1-4e4a-4e88-b979-a5213d03b583";
const canary = "M03_FAKE_SECRET_DO_NOT_SEND";
const accepted = {document_id:id,job_id:id,status:"received",status_url:`/api/v1/jobs/${id}`,reused_request:false};
const request = (body: string, headers: Record<string,string> = {}) => new Request("http://127.0.0.1:3000/api/documents", {method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","content-type":"application/json","idempotency-key":id,...headers},body});

test("intake accepts preset, keeps idempotency and never leaks extra response fields", async () => {
  let init: RequestInit | undefined;
  const response = await submitImport(request('{"kind":"preset","preset_id":"hsd17b13-first"}'), async (_url, options) => {init=options;return Response.json({...accepted,secret:canary},{status:202});});
  assert.equal(response.status,202);
  assert.deepEqual(await response.json(),accepted);
  assert.equal(new Headers(init?.headers).get("Idempotency-Key"),id);
  assert.equal(init?.redirect,"error");
  assert.ok(init?.signal);
});

test("invalid host, absent or mismatched origin cannot mutate intake or retry", async () => {
  let calls=0;
  const fetcher=async()=>{calls++;return Response.json(accepted,{status:202});};
  for (const headers of ([{origin:"https://evil.example"},{origin:"http://localhost:3000"},{host:"evil.example",origin:"http://evil.example"},{origin:""}] as Record<string,string>[])) {
    assert.equal((await submitImport(request('{"kind":"preset","preset_id":"hsd17b13-first"}',headers),fetcher)).status,403);
    assert.equal((await submitRetry(request("{}",headers),id,fetcher)).status,403);
  }
  assert.equal(calls,0);
});

test("invalid intake, oversized bytes and missing idempotency are rejected before forwarding", async () => {
  let calls=0;
  const fetcher=async()=>{calls++;return Response.json(accepted,{status:202});};
  for (const [body,headers,status] of [["{",{},400],[JSON.stringify({kind:"url",source_url:"https://evil.example"}),{},400],[JSON.stringify({kind:"preset",preset_id:"hsd17b13-first",api_key:canary}),{},400],[" ".repeat(300001),{},413],['{"kind":"preset","preset_id":"hsd17b13-first"}',{"idempotency-key":""},400]] as const) {
    const response=await submitImport(request(body,headers),fetcher);
    assert.equal(response.status,status);
    assert.ok(!(await response.text()).includes(canary));
  }
  assert.equal(calls,0);
});

test("fixed routes, bounded query and loopback base are enforced", async () => {
  let calls=0;
  const fetcher=async()=>{calls++;return Response.json({items:[],next_cursor:null});};
  for (const path of ["../private","documents/../../private",`documents/${id}?url=https://evil.example`,"documents?limit=101","documents?status=parsed&status=failed"]) assert.equal((await proxyIngestion(path,"GET",undefined,fetcher)).status,400);
  assert.equal((await proxyIngestion("documents","GET",undefined,fetcher,"https://example.com")).status,503);
  assert.equal(calls,0);
  assert.equal((await proxyIngestion("documents?limit=20&q=HSD17B13","GET",undefined,fetcher)).status,200);
});

test("malformed, oversized and private upstream failures are replaced by safe correlatable errors", async () => {
  for (const fetcher of [async()=>Response.json({items:[{id}],next_cursor:null}),async()=>new Response('"'+"x".repeat(2100000)+'"'),async()=>Response.json({code:"NOT_FOUND",message:canary,request_id:id,retryable:false},{status:404}),async()=>{throw new Error(canary); }]) {
    const response=await proxyIngestion("documents","GET",undefined,fetcher);
    assert.ok([404,502].includes(response.status));
    const body=await response.text();assert.ok(!body.includes(canary));assert.match(JSON.parse(body).request_id,/^[0-9a-f-]{36}$/);
  }
});

test("PDF multipart validates metadata and byte limits before forwarding", async () => {
  const metadata={kind:"upload",source_url:"https://example.org/paper.pdf",metadata:{authors:[],source_type:"unknown"},rights:{license_label:"CC BY 4.0",evidence_url:"https://example.org/rights",reuse_permitted:true},public_confirmed:true};
  const form=new FormData();form.set("metadata",JSON.stringify(metadata));form.set("file",new File(["%PDF-1.7\npublic"],"paper.pdf",{type:"application/pdf"}));
  const upload=new Request("http://127.0.0.1:3000/api/documents",{method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","idempotency-key":id},body:form});
  const response=await submitImport(upload,async (_url,init)=>{assert.ok(init?.body instanceof FormData);assert.equal(new Headers(init?.headers).has("content-type"),false);return Response.json(accepted,{status:202});});
  assert.equal(response.status,202);
  const bad=new FormData();bad.set("metadata",JSON.stringify(metadata));bad.set("file",new File(["executable"],"bad.exe"));
  const denied=await submitImport(new Request("http://127.0.0.1:3000/api/documents",{method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","idempotency-key":id},body:bad}));
  assert.equal(denied.status,400);
});

test("accepted import must point at its own job and use the intake status code", async()=>{
  const other="25b85ca1-4e4a-4e88-b979-a5213d03b583";
  for(const [body,status]of [[{...accepted,status_url:`/api/v1/jobs/${other}`},202],[accepted,200]]as const){
    const response=await submitImport(request('{"kind":"preset","preset_id":"hsd17b13-first"}'),async()=>Response.json(body,{status}));assert.equal(response.status,502);
  }
});

test("JSON lookalike media type and oversized PDF get explicit local rejection",async()=>{
  assert.equal((await submitImport(request('{"kind":"preset","preset_id":"hsd17b13-first"}',{"content-type":"application/json-evil"}))).status,415);
  const form=new FormData();form.set("metadata",JSON.stringify({kind:"upload",source_url:"https://example.org/paper.pdf",rights:{license_label:"CC BY 4.0",evidence_url:"https://example.org/rights",reuse_permitted:true},public_confirmed:true}));form.set("file",new File([new Uint8Array(25*1024*1024+1)],"large.pdf",{type:"application/pdf"}));
  const upload=new Request("http://127.0.0.1:3000/api/documents",{method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","idempotency-key":id},body:form});assert.equal((await submitImport(upload)).status,413);
});

test("cancelled intake never starts an upstream import",async()=>{
  const controller=new AbortController();controller.abort();let calls=0;
  const incoming=new Request("http://127.0.0.1:3000/api/documents",{method:"POST",signal:controller.signal,headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","content-type":"application/json","idempotency-key":id},body:'{"kind":"preset","preset_id":"hsd17b13-first"}'});
  const response=await submitImport(incoming,async()=>{calls++;return Response.json(accepted,{status:202});});assert.equal(response.status,400);assert.equal(calls,0);
});

const sourceMetadata={title:"Rights provenance fixture",authors:[],publication_year:null,doi:null,pmid:null,pmcid:null,canonical_url:null,source_type:"unknown",publication_status:"not_checked",status_checked_at:null,status_check_note:null};
const assertedRights={license_label:"CC BY 4.0",license_url:"https://creativecommons.org/licenses/by/4.0/",evidence_url:"https://example.org/permission",statement:"Recorded by submitter",reuse_permitted:true};
function sourceDetail(){return {document:{id,workspace_id:id,metadata:sourceMetadata,identity_status:"needs_review",state:"needs_review",warnings:[],created_at:"2026-10-31T00:00:00Z",indexing_status:"not_started",last_indexed_version_id:null,latest_version_id:id,latest_version_access_level:"full_text",metadata_revision_id:id},versions:[{id,workspace_id:id,document_id:id,content_hash:"a".repeat(64),artifact_uri:"sha256:"+"a".repeat(64),acquired_at:"2026-10-31T00:00:00Z",source_url:"https://example.org/paper.xml",access_level:"full_text",rights:assertedRights,rights_status:"review_required",parser_version:"m03-parser-v1",parse_status:"needs_review",warnings:[],supplements:[],metadata_revision_id:id,metadata:sourceMetadata,metadata_provenance:{submitted:sourceMetadata,extracted:sourceMetadata,conflicts:[],rights:{asserted:assertedRights,observed_license_label:"All rights reserved",observed_license_url:"https://example.org/restrictive-license",status:"review_required"}},parsed_artifact_hash:null,raw_text_hash:null}]};}

test("source proxy preserves asserted and observed rights without extra internal fields",async()=>{
  const detail=sourceDetail();const response=await proxyIngestion(`documents/${id}`,"GET",undefined,async()=>Response.json({...detail,versions:[{...detail.versions[0],metadata_provenance:{...detail.versions[0].metadata_provenance,rights:{...detail.versions[0].metadata_provenance.rights,private_extra:"internal"}}}]}));assert.equal(response.status,200);
  const data=await response.json();assert.deepEqual(data.versions[0].metadata_provenance.rights,{asserted:assertedRights,observed_license_label:"All rights reserved",observed_license_url:"https://example.org/restrictive-license",status:"review_required"});
});

test("invalid rights provenance cannot pass as recorded or verified rights",async()=>{
  const detail=sourceDetail();const response=await proxyIngestion(`documents/${id}`,"GET",undefined,async()=>Response.json({...detail,versions:[{...detail.versions[0],metadata_provenance:{...detail.versions[0].metadata_provenance,rights:{...detail.versions[0].metadata_provenance.rights,status:"verified"}}}]}));assert.equal(response.status,502);
});

test("source search rejects text above the API limit before forwarding",async()=>{
  let calls=0;const fetcher=async()=>{calls++;return Response.json({items:[],next_cursor:null});};
  assert.equal((await proxyIngestion("documents?q="+"x".repeat(201),"GET",undefined,fetcher)).status,400);assert.equal(calls,0);
  assert.equal((await proxyIngestion("documents?q="+"x".repeat(200),"GET",undefined,fetcher)).status,200);
});

test("library criteria bind publication year, source type and explicit unknown population",async()=>{
  const path="documents?q=rights&status=needs_review&publication_year=2024&source_type=review&human_status=unknown";
  const document={...sourceDetail().document,latest_version_access_level:"full_text",last_indexed_version_id:null,metadata:{...sourceMetadata,publication_year:2024,source_type:"review"}};
  const response=await proxyIngestion(path,"GET",undefined,async(url)=>{
    assert.equal(String(url),`http://127.0.0.1:8000/api/v1/${path}`);
    return Response.json({items:[document],next_cursor:null});
  });
  assert.equal(response.status,200);
  const wrong={...document,metadata:{...document.metadata,publication_year:2023}};
  assert.equal((await proxyIngestion(path,"GET",undefined,async()=>Response.json({items:[wrong],next_cursor:null}))).status,502);
  assert.equal((await proxyIngestion(path,"GET",undefined,async()=>Response.json({items:[document],next_cursor:"bad-cursor"}))).status,502);
  for(const invalid of ["publication_year=1599","publication_year=2024.0","publication_year=2024&publication_year=2023","source_type=other","human_status=any","cursor=bad-cursor"]){
    assert.equal((await proxyIngestion(`documents?${invalid}`,"GET",undefined,async()=>{throw Error("Must not reach upstream");})).status,400);
  }
});

test("library retains the real newest successful index version separately from current coverage and state",async()=>{
  const prior="25b85ca1-4e4a-4e88-b979-a5213d03b583";
  const document={...sourceDetail().document,latest_version_access_level:"abstract_only",last_indexed_version_id:prior,indexing_status:"sync_pending"};
  const read=(row:unknown)=>proxyIngestion("documents","GET",undefined,async()=>Response.json({items:[row],next_cursor:null}));
  const response=await read(document);
  assert.equal(response.status,200);
  const [row]=(await response.json()).items;
  assert.equal(row.indexing_status,"sync_pending");
  assert.equal(row.latest_version_access_level,"abstract_only");
  assert.equal(row.last_indexed_version_id,prior);
  const indexed=await read({...document,indexing_status:"indexed"});
  assert.equal(indexed.status,200);
  assert.equal((await indexed.json()).items[0].last_indexed_version_id,prior);
  for(const wrong of [{...document,last_indexed_version_id:"unknown"},{...document,indexing_status:"indexed",last_indexed_version_id:null},{...document,indexing_status:"not_started"},{...document,latest_version_id:null}]){
    assert.equal((await read(wrong)).status,502);
  }
});

test("reused request notice survives intake without changing the persisted job",async()=>{
  const response=await submitImport(request('{"kind":"preset","preset_id":"hsd17b13-first"}'),async()=>Response.json({...accepted,reused_request:true},{status:202}));assert.equal(response.status,202);assert.equal((await response.json()).reused_request,true);
});

test("source rows retain their own latest job for reopening import status",async()=>{
  for(const latest_job_id of ["25b85ca1-4e4a-4e88-b979-a5213d03b583",null]){
    const response=await proxyIngestion("documents","GET",undefined,async()=>Response.json({items:[{...sourceDetail().document,latest_job_id}],next_cursor:null}));assert.equal(response.status,200);assert.equal((await response.json()).items[0].latest_job_id,latest_job_id);
  }
});

test("multiple complex table exclusions have one shared plain-language label", () => {
  const exclusions = ["Tab1", "Tab2", "Tab3"].map(id=>`complex_table:${id}:quantitative_extraction_excluded`);
  assert.deepEqual([...new Set(exclusions.map(complexTableExclusionLabel))], [
    "Complex tables need manual review. Their numbers are excluded from automatic extraction.",
  ]);
  assert.equal(complexTableExclusionLabel("table_unreadable:Tab1"), undefined);
  assert.equal(complexTableExclusionLabel("complex_table:Tab1:review_required"), undefined);
});
