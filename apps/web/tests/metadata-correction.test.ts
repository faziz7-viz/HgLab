import assert from "node:assert/strict";
import test from "node:test";
import {SourceRequestError,type CurrentSourceMetadata,type SourceMetadata} from "../src/lib/ingestion.ts";
import * as client from "../src/lib/metadata-correction.ts";
import * as ingestion from "../src/lib/ingestion-backend.ts";

const doc="10000000-0000-4000-8000-000000000001";
const previous="10000000-0000-4000-8000-000000000002";
const current="10000000-0000-4000-8000-000000000003";
const key="10000000-0000-4000-8000-000000000004";
const path=`/api/documents/${doc}`;
const original={title:"Synthetic source",authors:[],publication_year:2024,doi:null,pmid:null,pmcid:null,canonical_url:null,source_type:"primary_research",publication_status:"not_checked",status_checked_at:null,status_check_note:null} satisfies SourceMetadata;
const annotations={human_status:"human",target_ids:[],phenotype_ids:[],ancestries:[],variant_ids:["rs12345"],study_types:["cohort"]} satisfies Pick<CurrentSourceMetadata,"human_status"|"target_ids"|"phenotype_ids"|"ancestries"|"variant_ids"|"study_types">;
const correction={expected_metadata_revision_id:previous,reason:"Corrected the source record after inspection",metadata:{...original,...annotations}};
const receipt={document_id:doc,previous_metadata_revision_id:previous,metadata_revision_id:current};
const incoming=(body: string,headers: Record<string,string>={})=>new Request(`http://127.0.0.1:3000${path}`,{method:"PATCH",headers:{origin:"http://127.0.0.1:3000","content-type":"application/json","idempotency-key":key,...headers},body});
const proxy=ingestion.submitMetadataCorrection;

test("correction proxy forwards a complete, bounded, same-origin patch and binds the receipt",async()=>{
 assert.equal(typeof proxy,"function");
 const response=await proxy(incoming(JSON.stringify(correction)),doc,async(url,init)=>{
  assert.equal(String(url),`http://127.0.0.1:8000/api/v1/documents/${doc}`);
  assert.equal(init?.method,"PATCH");
  assert.equal(init?.redirect,"error");
  assert.equal(new Headers(init?.headers).get("idempotency-key"),key);
  assert.equal(new Headers(init?.headers).get("origin"),"http://127.0.0.1:3000");
  assert.deepEqual(JSON.parse(String(init?.body)),correction);
  return Response.json(receipt);
 });
 assert.equal(response.status,200);
 assert.deepEqual(await response.json(),receipt);
 for(const bad of [{...receipt,document_id:current},{...receipt,previous_metadata_revision_id:current},{...receipt,metadata_revision_id:previous},{...receipt,private_text:"internal"}])
  assert.equal((await proxy(incoming(JSON.stringify(correction)),doc,async()=>Response.json(bad))).status,502);
});

test("correction rejects invalid replacement shapes and redacts upstream conflict details",async()=>{
 assert.equal(typeof proxy,"function");
 const denied=()=>{throw Error("A denied correction reached the backend");};
 for(const [body,headers,status] of [
  [correction,{origin:"http://localhost:3000"},403],
  [correction,{"idempotency-key":""},422],
  [{...correction,reason:"   "},{},422],
  [{...correction,metadata:{...correction.metadata,study_types:undefined}},{},422],
  [{...correction,metadata:{...correction.metadata,variant_ids:["rs\u200b123"]}},{},422],
  [{...correction,metadata:{...correction.metadata,status_checked_at:"mistyped date"}},{},422],
  [{...correction,attest_human:true},{},422],
 ] as const) assert.equal((await proxy(incoming(JSON.stringify(body),headers as Record<string,string>),doc,denied)).status,status);
 const response=await proxy(incoming(JSON.stringify(correction)),doc,async()=>Response.json({code:"METADATA_REVISION_CONFLICT",message:"M03_FAKE_SECRET_DO_NOT_SEND",request_id:key,retryable:false},{status:409}));
 assert.equal(response.status,409);
 const error=await response.json();
 assert.equal(error.code,"METADATA_REVISION_CONFLICT");
 assert.doesNotMatch(error.message,/FAKE_SECRET/);
});

test("detail keeps current reviewed metadata separate from frozen source-version metadata",async()=>{
 const metadata={...original,...annotations};
 const rights={license_label:"CC BY 4.0",license_url:null,evidence_url:null,statement:"",reuse_permitted:true};
 const document={id:doc,workspace_id:doc,metadata,identity_status:"verified",state:"parsed",warnings:[],created_at:"2026-11-22T00:00:00Z",indexing_status:"not_started",last_indexed_version_id:null,latest_version_id:doc,latest_version_access_level:"abstract_only",latest_job_id:null,metadata_revision_id:current};
 const version={id:doc,workspace_id:doc,document_id:doc,content_hash:"a".repeat(64),artifact_uri:"sha256:"+"a".repeat(64),acquired_at:document.created_at,source_url:null,access_level:"abstract_only",rights,rights_status:"recorded",parser_version:"m04-parser-v1",parse_status:"parsed",warnings:[],supplements:[],metadata_revision_id:previous,parsed_artifact_hash:null,raw_text_hash:null,metadata:{...original,title:"Immutable source title"},metadata_provenance:{submitted:original,extracted:original,conflicts:[],rights:null,lookup:null}};
 const response=await ingestion.proxyIngestion(`documents/${doc}`,"GET",undefined,async()=>Response.json({document,versions:[version]}));
 assert.equal(response.status,200);
 const checked=await response.json();
 assert.deepEqual(checked.document.metadata,metadata);
 assert.equal(checked.document.metadata_revision_id,current);
 assert.deepEqual(checked.versions[0],version);
});

test("annotation-only corrections preserve unchanged title line breaks and citation shaping characters",async()=>{
 const legacy={...correction.metadata,title:"Synthetic 👩\u200d🔬\nsource",authors:["A\u200duthor"]};
 const data=new FormData();
 data.set("title","Synthetic 👩\u200d🔬source");
 data.set("authors",legacy.authors.join("\n"));
 const response=await proxy(incoming(JSON.stringify({...correction,metadata:legacy})),doc,async(_url,init)=>{
  assert.deepEqual(JSON.parse(String(init?.body)).metadata,legacy);
  return Response.json(receipt);
 });
 assert.equal(response.status,200);
 const apply=client.applyCitationFields;
 assert.deepEqual(apply(legacy,data,new Set()),legacy);
 assert.equal(apply(legacy,data,new Set(["title"])).title,"Synthetic 👩\u200d🔬source");
});

test("reviewed metadata bounds the length used by canonical matching",()=>{
 assert.throws(()=>client.validateMetadataCorrection({...correction,metadata:{...correction.metadata,study_types:["ß".repeat(51)]}}),/Study types/);
});

test("correction uses the same key after an unconfirmed response and stops on stale revision",async()=>{
 const keys:(string|null)[]=[],states:string[]=[];
 const editor=client.createMetadataCorrection({documentId:doc,onChange:(state:{status:string})=>states.push(state.status),request:async(target:string,init:RequestInit)=>{
  assert.equal(target,path);
  assert.deepEqual(JSON.parse(String(init.body)),correction);
  keys.push(new Headers(init.headers).get("idempotency-key"));
  if(keys.length===1)throw new Error("Request outcome unknown");
  throw new SourceRequestError({code:"METADATA_REVISION_CONFLICT",message:"Metadata has changed."},409);
 }});
 await editor.submit(correction,false);
 assert.equal(keys.length,0);
 await editor.submit(correction,true);
 await editor.retry();
 await editor.retry();
 await editor.submit(correction,true);
 assert.equal(keys.length,2);
 assert.match(keys[0]??"",/^[a-f0-9-]{36}$/);
 assert.equal(keys[0],keys[1]);
 assert.deepEqual(states,["error","saving","uncertain","saving","stale"]);
});

test("an unconfirmed correction freezes its payload and key across an editor remount",async()=>{
 const pending=new Map(),states:string[]=[],outbound:{key:string|null;body:string}[]=[];
 const request=async(target:string,init:RequestInit)=>{
  assert.equal(target,path);
  outbound.push({key:new Headers(init.headers).get("Idempotency-Key"),body:String(init.body)});
  if(outbound.length===1)throw Error("Response lost after commit");
  return receipt;
 };
 const args={documentId:doc,pending,onChange:(state:{status:string})=>states.push(state.status),request};
 const first=client.createMetadataCorrection(args);
 await first.submit(correction,true);
 await first.submit({...correction,metadata:{...correction.metadata,doi:"invalid candidate edit"}},true);
 assert.equal(outbound.length,1);
 first.dispose();
 const reopened=client.createMetadataCorrection(args);
 assert.equal(outbound.length,1);
 await reopened.submit(correction,true);
 assert.equal(outbound.length,1);
 assert.deepEqual(await reopened.retry(),receipt);
 assert.deepEqual(outbound,[outbound[0],outbound[0]]);
 assert.deepEqual(states,["saving","uncertain","saving","saved"]);
 assert.equal(pending.size,0);
});

test("loading the same revision leaves a correction unresolved without resending",async()=>{
 const pending=new Map();let calls=0;
 const editor=client.createMetadataCorrection({documentId:doc,pending,onChange(){},request:async()=>{calls++;throw Error("Unconfirmed");}});
 await editor.submit(correction,true);
 assert.equal(editor.observe(previous),false);
 assert.equal(pending.size,1);
 assert.equal(editor.observe(current),true);
 assert.equal(pending.size,0);
 assert.equal(calls,1);
});

test("an unresolved correction can be discarded only after observing the current metadata",async()=>{
 const pending=new Map();let calls=0;
 const editor=client.createMetadataCorrection({documentId:doc,pending,onChange(){},request:async()=>{calls++;throw Error("Unconfirmed");}});
 await editor.submit(correction,true);
 const discard=(editor as Record<string,any>).discard;
 assert.equal(typeof discard,"function");
 assert.equal(discard(),false);
 assert.equal(pending.size,1);
 assert.equal(editor.observe(previous),false);
 assert.equal(discard(),true);
 assert.equal(pending.size,0);
 assert.equal(calls,1);
});
