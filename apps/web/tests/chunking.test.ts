import assert from "node:assert/strict";
import test from "node:test";
import { buildChunkPayload, chunkEligibility, chunkPageForOrdinal, chunkSegments, createChunkPreview, highlightSourceExcerpt, type ChunkDetail, type ChunkPreviewState, type ChunkSet } from "../src/lib/chunking.ts";
import type { DocumentSummary, Version } from "../src/lib/ingestion.ts";

const documentId="14b85ca1-4e4a-4e88-b979-a5213d03b583", versionId="25b85ca1-4e4a-4e88-b979-a5213d03b583";
const setId="36b85ca1-4e4a-4e88-b979-a5213d03b583", chunkId="47b85ca1-4e4a-4e88-b979-a5213d03b583", spanId="58b85ca1-4e4a-4e88-b979-a5213d03b583";
const config={max_tokens:500,overlap_tokens:75,tokenizer:"cl100k_base",tokenizer_version:"0.14.0",splitter_version:"m04-recursive-v1",boundary_policy:"paragraph-sentence-word-character-v1",context_policy:"title-section-v1",table_policy:"header-row-groups-v1"} as const;
const savedSet:ChunkSet={id:setId,workspace_id:documentId,document_id:documentId,document_version_id:versionId,parsed_artifact_hash:"a".repeat(64),config,config_hash:"b".repeat(64),parser_version:"m04-parser-v1",created_at:"2026-10-31T00:00:00Z",chunk_count:2,total_text_tokens:8,total_embedding_input_tokens:20,total_overlap_tokens:1,exclusions:[],warnings:[],coverage:"full_text",indexing_status:"not_started"};
// Illustrative — not research evidence. The repeated word occurs twice after an astral code point.
const detail:ChunkDetail={chunk:{id:chunkId,workspace_id:documentId,document_id:documentId,document_version_id:versionId,chunk_set_id:setId,ordinal:0,kind:"text",section_path:["Illustrative — not research evidence."],table_id:null,text:"same\nβ",token_count:4,overlap_token_count:1,repeated_header_token_count:0,text_hash:"c".repeat(64),embedding_input_hash:"d".repeat(64),config_hash:"b".repeat(64),parser_version:"m04-parser-v1",splitter_version:"m04-recursive-v1",embedding_input:"Illustrative — not research evidence.\nsame\nβ",embedding_input_token_count:15,span_mappings:[{source_span_id:spanId,chunk_start:0,chunk_end:4,source_start:7,source_end:11,role:"overlap"},{source_span_id:spanId,chunk_start:5,chunk_end:6,source_start:12,source_end:13,role:"body"}],generated_ranges:[{chunk_start:4,chunk_end:5,kind:"separator"}],quantitative_extraction_eligible:true,warnings:[]},source_excerpts:[{source_span_id:spanId,source_start:7,source_end:11,artifact_start:107,artifact_end:111,text:"same",context_text:"🧬 same same β",context_start:0,source_length:13,kind:"paragraph",paragraph_id:"p1",page_label:null,table_id:null,section_path:["Illustrative — not research evidence."]},{source_span_id:spanId,source_start:12,source_end:13,artifact_start:112,artifact_end:113,text:"β",context_text:"🧬 same same β",context_start:0,source_length:13,kind:"paragraph",paragraph_id:"p1",page_label:null,table_id:null,section_path:["Illustrative — not research evidence."]}]};
const listItem=({id,ordinal,kind,section_path,table_id,token_count,overlap_token_count,repeated_header_token_count,quantitative_extraction_eligible,warnings}:ChunkDetail["chunk"])=>({id,ordinal,kind,section_path,table_id,token_count,overlap_token_count,repeated_header_token_count,quantitative_extraction_eligible,warnings});
function deferred(){let resolve!:(value:unknown)=>void;let reject!:(reason:unknown)=>void;const promise=new Promise<unknown>((yes,no)=>{resolve=yes;reject=no;});return{promise,resolve,reject};}
async function flush(){for(let i=0;i<8;i++)await Promise.resolve();}

test("build payload rejects invalid numbers and sends only version plus editable configuration",()=>{
  assert.deepEqual(buildChunkPayload(versionId,"500","75"),{version_id:versionId,config:{max_tokens:500,overlap_tokens:75}});
  assert.deepEqual(buildChunkPayload(versionId,"100","0").config,{max_tokens:100,overlap_tokens:0});
  for(const [max,overlap] of [["99","0"],["1001","75"],["500.5","75"],["500","201"],["100","100"],["500","-1"],["","0"],["500",""],["NaN","0"]])assert.throws(()=>buildChunkPayload(versionId,max,overlap));
});

test("source highlighting uses code points and exact occurrence offsets without trimming",()=>{
  assert.deepEqual(highlightSourceExcerpt(detail.source_excerpts[0]),{before:"🧬 same ",highlight:"same",after:" β"});
  const excerpt={...detail.source_excerpts[1],context_text:" same β ",context_start:6,source_length:14};
  assert.deepEqual(highlightSourceExcerpt(excerpt),{before:" same ",highlight:"β",after:" "});
  assert.throws(()=>highlightSourceExcerpt({...excerpt,text:"x"}),/source|match/i);
});

test("comparison reconstructs exact mapped text and labels generated separators as unquoteable",()=>{
  const parts=chunkSegments(detail);
  assert.deepEqual(parts.map(part=>[part.text,part.role,part.quoteable]),[["same","overlap",true],["\n","separator",false],["β","body",true]]);
  assert.equal(parts.map(part=>part.text).join(""),"same\nβ");
  assert.throws(()=>chunkSegments({...detail,source_excerpts:[...detail.source_excerpts].reverse()}),/source|match/i);
  assert.throws(()=>chunkSegments({...detail,chunk:{...detail.chunk,generated_ranges:[]}}),/range|cover/i);
  assert.throws(()=>chunkSegments({...detail,chunk:{...detail.chunk,span_mappings:[{...detail.chunk.span_mappings[0],chunk_end:5},detail.chunk.span_mappings[1]]}}),/source|match|range/i);
});

test("repeated table headers retain noncontiguous mappings and their distinct role",()=>{
  const table={...detail,chunk:{...detail.chunk,kind:"table" as const,span_mappings:[{...detail.chunk.span_mappings[0],role:"table_header" as const},{...detail.chunk.span_mappings[1],role:"table_row" as const}],repeated_header_token_count:1,overlap_token_count:0}};
  assert.deepEqual(chunkSegments(table).map(part=>part.role),["table_header","separator","table_row"]);
});

test("eligibility explains citation-only, rights review, quarantine and abstract-only coverage",()=>{
  const metadata={title:"Illustrative — not research evidence.",authors:[],publication_year:null,doi:null,pmid:null,pmcid:null,canonical_url:null,source_type:"unknown" as const,publication_status:"not_checked" as const,status_checked_at:null,status_check_note:null};
  const rights={license_label:"CC BY",license_url:null,evidence_url:null,statement:"Fixture",reuse_permitted:true};
  const current={...metadata,human_status:null,target_ids:[],phenotype_ids:[],ancestries:[],variant_ids:[],study_types:[]};
  const document:DocumentSummary={id:documentId,workspace_id:documentId,metadata:current,identity_status:"verified",state:"parsed",warnings:[],created_at:savedSet.created_at,indexing_status:"not_started",last_indexed_version_id:null,latest_version_id:versionId,latest_version_access_level:"full_text",latest_job_id:null,metadata_revision_id:null};
  const version:Version={id:versionId,workspace_id:documentId,document_id:documentId,metadata,metadata_provenance:{submitted:metadata,extracted:metadata,conflicts:[],rights:null},content_hash:"a".repeat(64),artifact_uri:"sha256:a",acquired_at:savedSet.created_at,source_url:null,access_level:"full_text",rights,rights_status:"recorded",parser_version:"m04-parser-v1",parse_status:"parsed",warnings:[],supplements:[],metadata_revision_id:null,parsed_artifact_hash:"a".repeat(64),raw_text_hash:"a".repeat(64)};
  assert.equal(chunkEligibility(document,version),null);
  assert.equal(chunkEligibility(document,{...version,access_level:"abstract_only"}),null);
  assert.match(chunkEligibility(document,{...version,access_level:"metadata_only"})??"",/citation|metadata/i);
  assert.match(chunkEligibility(document,{...version,rights_status:"review_required"})??"",/rights/i);
  assert.match(chunkEligibility({...document,state:"quarantined"},version)??"",/quarantin/i);
  assert.match(chunkEligibility(document,{...version,parse_status:"needs_review"})??"",/pars|review/i);
  assert.match(chunkEligibility({...document,metadata:{...current,publication_status:"retraction_notice"}},version)??"",/publication/i);
});

test("first, middle and final chunk positions resolve to bounded pages",()=>{
  assert.equal(chunkPageForOrdinal(0,53),0);assert.equal(chunkPageForOrdinal(26,53),20);assert.equal(chunkPageForOrdinal(52,53),40);
  assert.equal(chunkPageForOrdinal(900,53),40);assert.equal(chunkPageForOrdinal(-1,53),0);assert.equal(chunkPageForOrdinal(0,0),0);
});

test("saved set selection ignores late list and build results after a newer selection",async()=>{
  const lateList=deferred(),lateBuild=deferred(),states:ChunkPreviewState[]=[];let lists=0;
  const other={...savedSet,id:"69b85ca1-4e4a-4e88-b979-a5213d03b583",config:{...config,max_tokens:300,overlap_tokens:50}};
  const controller=createChunkPreview({documentId,versionId,onChange:state=>states.push(state),request:async(path,init)=>{
    if(init?.method==="POST")return lateBuild.promise;
    if(path.includes("/documents/"))return ++lists===1?{items:[savedSet,other],next_cursor:null}:lateList.promise;
    if(path.includes("/chunk-sets/"))return {items:[],next_cursor:null};
    throw new Error("Unexpected request");
  }});
  await controller.loadSets();await flush();
  const refresh=controller.loadSets(),build=controller.build("500","75");controller.selectSet(other.id);
  lateList.resolve({items:[savedSet],next_cursor:null});lateBuild.resolve({chunk_set:savedSet,reused:true});await Promise.all([refresh,build]);await flush();
  assert.equal(states.at(-1)?.selectedSetId,other.id);assert.equal(states.at(-1)?.building,false);assert.equal(states.at(-1)?.sets.length,2);controller.dispose();
});

test("changing chunk or set ignores late details, pages and errors even when abort is ignored",async()=>{
  const oldDetail=deferred(),oldPage=deferred(),states:ChunkPreviewState[]=[];
  const nextId="7ab85ca1-4e4a-4e88-b979-a5213d03b583",other={...savedSet,id:"69b85ca1-4e4a-4e88-b979-a5213d03b583"};let pages=0;
  const controller=createChunkPreview({documentId,versionId,onChange:state=>states.push(state),request:async path=>{
    if(path.includes("/documents/"))return {items:[savedSet,other],next_cursor:null};
    if(path.includes(`/chunk-sets/${other.id}`))return {items:[],next_cursor:null};
    if(path.includes("/chunk-sets/"))return ++pages===1?{items:[listItem(detail.chunk),listItem({...detail.chunk,id:nextId,ordinal:1})],next_cursor:null}:oldPage.promise;
    if(path.endsWith(chunkId))return oldDetail.promise;
    if(path.endsWith(nextId))return {...detail,chunk:{...detail.chunk,id:nextId,ordinal:1}};
    throw new Error("Unexpected request");
  }});
  await controller.loadSets();await flush();controller.selectChunk(nextId);await flush();assert.equal(states.at(-1)?.detail?.chunk.id,nextId);
  oldDetail.reject(new Error("Stale detail failure"));await flush();assert.equal(states.at(-1)?.detailError,"");
  controller.goToOrdinal(0,true);controller.selectSet(other.id);oldPage.resolve({items:[listItem(detail.chunk)],next_cursor:null});await flush();
  assert.equal(states.at(-1)?.selectedSetId,other.id);assert.deepEqual(states.at(-1)?.chunks,[]);assert.equal(states.at(-1)?.detail,null);controller.dispose();
});

test("version disposal aborts pending requests and prevents old state from being published",async()=>{
  const pending=deferred(),states:ChunkPreviewState[]=[],signals:AbortSignal[]=[];
  const controller=createChunkPreview({documentId,versionId,onChange:state=>states.push(state),request:async(_path,init)=>{signals.push(init!.signal!);return pending.promise;}});
  const load=controller.loadSets();controller.dispose();const count=states.length;
  pending.resolve({items:[savedSet],next_cursor:null});await load;
  assert.ok(signals[0].aborted);assert.equal(states.length,count);
});

test("failed builds remain retryable and successful builds preserve prior configurations",async()=>{
  const states:ChunkPreviewState[]=[],payloads:unknown[]=[];let builds=0;
  const smaller={...savedSet,id:"69b85ca1-4e4a-4e88-b979-a5213d03b583",config:{...config,max_tokens:300,overlap_tokens:50}};
  const controller=createChunkPreview({documentId,versionId,onChange:state=>states.push(state),request:async(path,init)=>{
    if(init?.method==="POST"){payloads.push(JSON.parse(init.body as string));if(++builds===1)throw new Error("Try again later");return {chunk_set:smaller,reused:false};}
    return path.includes("/documents/")?{items:[savedSet],next_cursor:null}:{items:[],next_cursor:null};
  }});
  await controller.loadSets();await controller.build("300","50");assert.equal(states.at(-1)?.buildError,"Try again later");
  await controller.build("300","50");await flush();assert.equal(states.at(-1)?.sets.length,2);assert.equal(states.at(-1)?.selectedSetId,smaller.id);assert.equal(states.at(-1)?.buildError,"");
  assert.deepEqual(payloads[1],{version_id:versionId,config:{max_tokens:300,overlap_tokens:50}});controller.dispose();
});

test("navigation requests only the needed bounded page and selects the target ordinal",async()=>{
  const states:ChunkPreviewState[]=[],pagePaths:string[]=[];
  const chunkIdAt=(ordinal:number)=>`${String(ordinal).padStart(8,"0")}-4e4a-4e88-b979-a5213d03b583`;
  const controller=createChunkPreview({documentId,versionId,onChange:state=>states.push(state),request:async path=>{
    if(path.includes("/documents/"))return {items:[{...savedSet,chunk_count:53}],next_cursor:null};
    if(path.includes("/chunk-sets/")){
      pagePaths.push(path);const cursor=Number(new URL(path,"https://example.org").searchParams.get("cursor"));
      return {items:Array.from({length:Math.min(20,53-cursor)},(_,index)=>listItem({...detail.chunk,id:chunkIdAt(cursor+index),ordinal:cursor+index})),next_cursor:cursor+20<53?String(cursor+20):null};
    }
    const id=path.split("/").at(-1)!;return {...detail,chunk:{...detail.chunk,id,ordinal:Number(id.slice(0,8))}};
  }});
  await controller.loadSets();await flush();assert.equal(states.at(-1)?.detail?.chunk.ordinal,0);
  await controller.goToOrdinal(26);await flush();assert.equal(states.at(-1)?.detail?.chunk.ordinal,26);
  await controller.goToOrdinal(27);await flush();assert.equal(states.at(-1)?.detail?.chunk.ordinal,27);assert.equal(pagePaths.length,2);
  await controller.goToOrdinal(52);await flush();assert.equal(states.at(-1)?.detail?.chunk.ordinal,52);assert.equal(states.at(-1)?.nextCursor,null);
  assert.deepEqual(pagePaths,[`/api/chunk-sets/${setId}/chunks?cursor=0&limit=20`,`/api/chunk-sets/${setId}/chunks?cursor=20&limit=20`,`/api/chunk-sets/${setId}/chunks?cursor=40&limit=20`]);controller.dispose();
});

test("a response for a different source version never becomes a selectable saved set",async()=>{
  const states:ChunkPreviewState[]=[];
  const controller=createChunkPreview({documentId,versionId,onChange:state=>states.push(state),request:async()=>({items:[{...savedSet,document_version_id:documentId}],next_cursor:null})});
  await controller.loadSets();assert.deepEqual(states.at(-1)?.sets,[]);assert.match(states.at(-1)?.setsError??"",/different source version/);controller.dispose();
});

test("a second build cannot start while the current build is pending",async()=>{
  const pending=deferred(),states:ChunkPreviewState[]=[];let builds=0;
  const controller=createChunkPreview({documentId,versionId,onChange:state=>states.push(state),request:async(_path,init)=>{if(init?.method==="POST"){builds++;return pending.promise;}return {items:[],next_cursor:null};}});
  const first=controller.build("500","75");await controller.build("300","50");assert.equal(builds,1);
  pending.resolve({chunk_set:savedSet,reused:false});await first;assert.equal(states.at(-1)?.selectedSetId,setId);controller.dispose();
});
