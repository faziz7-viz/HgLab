import assert from "node:assert/strict";
import test from "node:test";
import * as backend from "../src/lib/ingestion-backend.ts";

const id="14b85ca1-4e4a-4e88-b979-a5213d03b583";
const url="https://doi.org/10.1234/illustrative";
const metadata={title:"Illustrative — not research evidence.",authors:["Example Author"],publication_year:2021,doi:"10.1234/illustrative",pmid:null,pmcid:null,canonical_url:url,source_type:"unknown",publication_status:"not_checked",status_checked_at:null,status_check_note:null};
const rights={license_label:"CC-BY-4.0",license_url:"https://creativecommons.org/licenses/by/4.0/",evidence_url:"https://www.ebi.ac.uk/example.xml",statement:"Illustrative — not research evidence.",reuse_permitted:false};
const preview={lookup_id:id,input_url:url,metadata,rights,source_url:"https://www.ebi.ac.uk/example.xml",availability:"full_text_candidate",checked_at:"2026-10-31T00:00:00Z",expires_at:"2026-10-31T00:30:00Z",provider_url:"https://www.ebi.ac.uk/example.xml",warnings:[]};
const request=(body:unknown,headers:Record<string,string>={})=>new Request("http://127.0.0.1:3000/api/sources/lookup",{method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","content-type":"application/json",...headers},body:typeof body==="string"?body:JSON.stringify(body)});
const lookup=(backend as unknown as {submitLookup?:(request:Request,fetcher?:typeof fetch)=>Promise<Response>}).submitLookup;

test("lookup forwards only a paper URL to the fixed local route and validates its preview",async()=>{
  assert.equal(typeof lookup,"function","automatic paper lookup must have a web boundary");
  const response=await lookup!(request({url}),async(target,init)=>{
    assert.equal(String(target),"http://127.0.0.1:8000/api/v1/sources/lookup");
    assert.deepEqual(JSON.parse(String(init?.body)),{url});
    assert.equal(init?.redirect,"error");assert.ok(init?.signal);
    return Response.json({...preview,internal_secret:"must be stripped"});
  });
  assert.equal(response.status,200);assert.deepEqual(await response.json(),preview);
});

test("lookup rejects malformed, oversized, private and cross-origin requests before network",async()=>{
  assert.equal(typeof lookup,"function");let calls=0;
  const fetcher=async()=>{calls++;return Response.json(preview);};
  for(const body of [{url:"http://127.0.0.1/private"},{url,"api_key":"M03_FAKE_SECRET_DO_NOT_SEND"},{url:42},{url:"https://name:password@example.org/paper"},"{","x".repeat(4097)]){
    assert.ok([400,413].includes((await lookup!(request(body),fetcher)).status));
  }
  assert.equal((await lookup!(request({url},{origin:"https://evil.example"}),fetcher)).status,403);
  assert.equal((await lookup!(request({url},{"content-type":"text/plain"}),fetcher)).status,415);
  assert.equal(calls,0);
});

test("lookup rejects invalid availability and secret-bearing upstream metadata",async()=>{
  assert.equal(typeof lookup,"function");
  for(const data of [{...preview,availability:"full_text_acquired"},{...preview,rights:{...rights,reuse_permitted:true}},{...preview,metadata:{...metadata,title:"M03_FAKE_SECRET_DO_NOT_SEND"}},{...preview,source_url:"javascript:alert(1)"}]){
    assert.equal((await lookup!(request({url}),async()=>Response.json(data))).status,502);
  }
});

test("lookup errors have useful fixed messages without reflecting private upstream details",async()=>{
  assert.equal(typeof lookup,"function");
  const response=await lookup!(request({url}),async()=>Response.json({code:"LOOKUP_NOT_FOUND",message:"M03_FAKE_SECRET_DO_NOT_SEND",request_id:id,retryable:false},{status:422}));
  assert.equal(response.status,422);const body=await response.json();assert.equal(body.code,"LOOKUP_NOT_FOUND");assert.ok(!body.message.includes("M03_FAKE_SECRET_DO_NOT_SEND"));
});

test("preview reference survives import and invalid references are rejected locally",async()=>{
  const body={kind:"url",lookup_id:id,source_url:preview.source_url,metadata,rights:{...rights,reuse_permitted:true},public_confirmed:true};
  const incoming=(value:unknown)=>request(value,{"idempotency-key":id});
  const response=await backend.submitImport(incoming(body),async(_url,init)=>{
    assert.equal(JSON.parse(String(init?.body)).lookup_id,id);
    return Response.json({document_id:id,job_id:id,status:"received",reused_request:false,status_url:`/api/v1/jobs/${id}`},{status:202});
  });
  assert.equal(response.status,202);
  assert.equal((await backend.submitImport(incoming({...body,lookup_id:"not-a-reference"}))).status,400);
});

test("source inspection retains the lookup evidence used for import",async()=>{
  const document={id,workspace_id:id,metadata,identity_status:"verified",state:"parsed",warnings:[],created_at:preview.checked_at,indexing_status:"not_started",last_indexed_version_id:null,latest_version_id:id,latest_version_access_level:"full_text",latest_job_id:id,metadata_revision_id:id};
  const version={id,workspace_id:id,document_id:id,content_hash:"a".repeat(64),artifact_uri:"sha256:"+"a".repeat(64),acquired_at:preview.checked_at,source_url:preview.source_url,access_level:"full_text",rights:{...rights,reuse_permitted:true},rights_status:"recorded",parser_version:"m03-parser-v1.1",parse_status:"parsed",warnings:[],supplements:[],metadata_revision_id:id,metadata,metadata_provenance:{submitted:metadata,extracted:metadata,conflicts:[],rights:{asserted:{...rights,reuse_permitted:true},observed_license_label:rights.license_label,observed_license_url:rights.license_url,status:"recorded"},lookup:preview},parsed_artifact_hash:null,raw_text_hash:null};
  const response=await backend.proxyIngestion(`documents/${id}`,"GET",undefined,async()=>Response.json({document,versions:[version]}));
  assert.equal(response.status,200);const body=await response.json();assert.deepEqual(body.versions[0].metadata_provenance.lookup,preview);
});
