import assert from "node:assert/strict";
import test from "node:test";
import * as backend from "../src/lib/ingestion-backend.ts";

const id="14b85ca1-4e4a-4e88-b979-a5213d03b583",other="25b85ca1-4e4a-4e88-b979-a5213d03b583",hash="a".repeat(64);
const config={max_tokens:500,overlap_tokens:75,tokenizer:"cl100k_base",tokenizer_version:"0.14.0",splitter_version:"m04-recursive-v1",boundary_policy:"paragraph-sentence-word-character-v1",context_policy:"title-section-v1",table_policy:"header-row-groups-v1"};
const chunkSet={id,workspace_id:id,document_id:id,document_version_id:id,parsed_artifact_hash:hash,config,config_hash:hash,parser_version:"m04-parser-v1.2",created_at:"2026-10-31T16:00:00Z",chunk_count:1,total_text_tokens:5,total_embedding_input_tokens:15,total_overlap_tokens:0,exclusions:[],warnings:[],coverage:"full_text",indexing_status:"not_started"};
const chunk={id,workspace_id:id,document_id:id,document_version_id:id,chunk_set_id:id,ordinal:0,kind:"text",section_path:["Illustrative — not research evidence."],table_id:null,text:"α😀β",token_count:5,overlap_token_count:0,repeated_header_token_count:0,text_hash:hash,embedding_input_hash:hash,config_hash:hash,parser_version:"m04-parser-v1.2",splitter_version:"m04-recursive-v1",embedding_input:"Illustrative — not research evidence.\nα😀β",embedding_input_token_count:15,span_mappings:[{source_span_id:other,chunk_start:0,chunk_end:3,source_start:1,source_end:4,role:"body"}],generated_ranges:[],quantitative_extraction_eligible:true,warnings:[]};
const excerpt={source_span_id:other,source_start:1,source_end:4,artifact_start:101,artifact_end:104,text:"α😀β",context_text:"xα😀βy",context_start:0,source_length:5,kind:"paragraph",paragraph_id:"p1",page_label:null,table_id:null,section_path:chunk.section_path};
const detail={chunk,source_excerpts:[excerpt]};
const request=(body:unknown,headers:Record<string,string>={})=>new Request(`http://127.0.0.1:3000/api/documents/${id}/chunk-sets`,{method:"POST",headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","content-type":"application/json",...headers},body:typeof body==="string"?body:JSON.stringify(body)});
const build=(backend as unknown as {submitChunkBuild?:(request:Request,documentId:string,fetcher?:typeof fetch)=>Promise<Response>}).submitChunkBuild;

test("chunk build accepts only a bounded version/config request and returns a typed immutable set",async()=>{
  assert.equal(typeof build,"function");
  const response=await build!(request({version_id:id,config:{max_tokens:500,overlap_tokens:75}}),id,async(url,init)=>{
    assert.equal(String(url),`http://127.0.0.1:8000/api/v1/documents/${id}/chunk-sets`);
    assert.deepEqual(JSON.parse(String(init?.body)),{version_id:id,config:{max_tokens:500,overlap_tokens:75}});assert.equal(init?.redirect,"error");
    return Response.json({chunk_set:chunkSet,reused:false,secret:"must be stripped"});
  });assert.equal(response.status,200);assert.deepEqual(await response.json(),{chunk_set:chunkSet,reused:false});
});

test("chunk build rejects origin spoofing, malformed config and oversized input before forwarding",async()=>{
  assert.equal(typeof build,"function");let calls=0;const fetcher=async()=>{calls++;return Response.json({chunk_set:chunkSet,reused:false});};
  for(const config of [{max_tokens:99,overlap_tokens:10},{max_tokens:1001,overlap_tokens:75},{max_tokens:100,overlap_tokens:100},{max_tokens:500,overlap_tokens:-1},{max_tokens:"500",overlap_tokens:75},{max_tokens:500,overlap_tokens:75,tokenizer:"other"}])assert.equal((await build!(request({version_id:id,config}),id,fetcher)).status,400);
  assert.equal((await build!(request({version_id:id},{origin:"https://evil.example"}),id,fetcher)).status,403);
  assert.equal((await build!(request("x".repeat(4097)),id,fetcher)).status,413);
  assert.equal((await build!(request({version_id:id}),"../private",fetcher)).status,400);assert.equal(calls,0);
});

test("chunk routes require scoped UUIDs and bounded unique queries",async()=>{
  let calls=0;const fetcher=async()=>{calls++;return Response.json({items:[],next_cursor:null});};
  for(const path of [`documents/${id}/chunk-sets`,`documents/${id}/chunk-sets?version_id=bad`,`chunk-sets/${id}/chunks?cursor=-1`,`chunk-sets/${id}/chunks?limit=101`,`chunk-sets/${id}/chunks?cursor=0&cursor=20`,`chunks/${id}?workspace_id=${other}`])assert.equal((await backend.proxyIngestion(path,"GET",undefined,fetcher)).status,400);
  assert.equal(calls,0);
  for(const path of [`documents/${id}/chunk-sets?version_id=${id}`,`chunk-sets/${id}/chunks?cursor=0&limit=20`])assert.equal((await backend.proxyIngestion(path,"GET",undefined,fetcher)).status,200);
});

test("chunk source comparison uses Unicode code points and strips unexpected internal fields",async()=>{
  const response=await backend.proxyIngestion(`chunks/${id}`,"GET",undefined,async()=>Response.json({...detail,internal_secret:"private"}));
  assert.equal(response.status,200);assert.deepEqual(await response.json(),detail);
});

test("invalid chunk source mappings and invented coverage never reach the browser",async()=>{
  for(const bad of [
    {...detail,chunk:{...chunk,span_mappings:[{...chunk.span_mappings[0],chunk_end:4}]}},
    {...detail,source_excerpts:[{...excerpt,text:"wrong"}]},
    {...detail,source_excerpts:[{...excerpt,context_text:"wrong"}]},
    {...detail,chunk:{...chunk,span_mappings:[]}},
    {...detail,chunk:{...chunk,text:"M03_FAKE_SECRET_DO_NOT_SEND"}},
  ])assert.equal((await backend.proxyIngestion(`chunks/${id}`,"GET",undefined,async()=>Response.json(bad))).status,502);
  assert.equal((await backend.proxyIngestion(`documents/${id}/chunk-sets?version_id=${id}`,"GET",undefined,async()=>Response.json({items:[{...chunkSet,indexing_status:"ready"}],next_cursor:null}))).status,502);
});

test("chunk failure details stay safe and actionable",async()=>{
  const response=await backend.proxyIngestion(`chunks/${id}`,"GET",undefined,async()=>Response.json({code:"CHUNK_SOURCE_INVALID",message:"private source dump",request_id:id,retryable:false},{status:422}));
  assert.equal(response.status,422);const result=await response.json();assert.equal(result.code,"CHUNK_SOURCE_INVALID");assert.ok(!result.message.includes("private source dump"));
});

test("chunk responses are bound to the requested document, version, chunk and configuration",async()=>{
  assert.equal((await backend.proxyIngestion(`chunks/${other}`,"GET",undefined,async()=>Response.json(detail))).status,502);
  for(const path of [`documents/${other}/chunk-sets?version_id=${id}`,`documents/${id}/chunk-sets?version_id=${other}`])
    assert.equal((await backend.proxyIngestion(path,"GET",undefined,async()=>Response.json({items:[chunkSet],next_cursor:null}))).status,502);
  for(const body of [{version_id:other,config:{max_tokens:500,overlap_tokens:75}},{version_id:id,config:{max_tokens:300,overlap_tokens:50}}])
    assert.equal((await build!(request(body),id,async()=>Response.json({chunk_set:chunkSet,reused:false}))).status,502);
});

test("source excerpt provenance agrees with its chunk and bounded context",async()=>{
  for(const bad of [
    {...excerpt,section_path:["Wrong section"]}, {...excerpt,table_id:"wrong-table"},
    {...excerpt,artifact_start:0,artifact_end:3},
    {...excerpt,context_text:"xα😀β"+"y".repeat(121),source_length:125},
  ])assert.equal((await backend.proxyIngestion(`chunks/${id}`,"GET",undefined,async()=>Response.json({chunk,source_excerpts:[bad]}))).status,502);
});

test("chunk pages honor requested bounds and advance without duplicates",async()=>{
  for(const page of [
    {items:[chunk],next_cursor:"0"}, {items:[],next_cursor:"0"},
    {items:[{...chunk,ordinal:1}],next_cursor:null},
    {items:[chunk,{...chunk,ordinal:1}],next_cursor:null},
  ])assert.equal((await backend.proxyIngestion(`chunk-sets/${id}/chunks?cursor=0&limit=1`,"GET",undefined,async()=>Response.json(page))).status,502);
});
