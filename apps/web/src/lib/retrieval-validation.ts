import type { DenseOptions, Snapshot, SearchResult } from "./retrieval.ts";
export const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
export const SECRET=/sk-(?:proj-)?[A-Za-z0-9_-]{20,}|lsv2_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|M0[1345]_FAKE_SECRET_DO_NOT_SEND/;
type Check=(value:unknown)=>any;
export function object(value:unknown):Record<string,any>{if(!value||typeof value!=="object"||Array.isArray(value))throw Error();return value as Record<string,any>;}
const shape=(fields:Record<string,Check>):Check=>value=>{const input=object(value);return Object.fromEntries(Object.entries(fields).map(([key,check])=>[key,check(input[key])]));};
const str=(max=2000):Check=>v=>{if(typeof v!=="string"||v.length>max||v.includes("\0")||SECRET.test(v))throw Error();return v;};
const one=(choices:unknown[]):Check=>v=>{if(!choices.includes(v))throw Error();return v;};
const bool=one([true,false]);
const num=(max=1e12,min=0,integer=false):Check=>v=>{if(typeof v!=="number"||!Number.isFinite(v)||v<min||v>max||(integer&&!Number.isSafeInteger(v)))throw Error();return v;};
const count=(max=1e9)=>num(max,0,true);
const nullable=(check:Check):Check=>v=>v===null?null:check(v);
const array=(check:Check,max=100):Check=>v=>{if(!Array.isArray(v)||v.length>max)throw Error();return v.map(check);};
const id:Check=v=>{if(typeof v!=="string"||!UUID.test(v))throw Error();return v;};
const hash:Check=v=>{if(typeof v!=="string"||! /^[a-f0-9]{64}$/.test(v))throw Error();return v;};
const date:Check=v=>{if(typeof v!=="string"||!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(v)||!Number.isFinite(Date.parse(v)))throw Error();return v;};
const url:Check=v=>{str()(v);const u=new URL(String(v));if(u.protocol!=="https:"||u.username||u.password||(u.port&&u.port!=="443"))throw Error();return v;};
const coverage=one(["full_text","abstract_only"]);
const config=shape({model:one(["text-embedding-3-small"]),dimensions:one([1536]),metric:one(["cosine"]),normalization_version:one(["m05-input-v1"]),config_hash:hash});
const usage=shape({input_tokens:count(),embedding_calls:count(),cache_hits:count(),estimated_embedding_usd:num(),reserved_embedding_usd:num(),cost_status:one(["partial"]),uncertain:bool,read_units:num(),write_units:num()});
const stageNames=["validate_scope","normalize_query","embed","upsert","reconcile","retrieve_dense","finalize"];
const countNames=["chunks","inputs","cache_hits","candidates","rejected","attempt","expected","actual"];
const counts:Check=v=>{const input=object(v);if(Object.keys(input).length>30||Object.keys(input).some(k=>!countNames.includes(k)))throw Error();return Object.fromEntries(Object.entries(input).map(([key,value])=>[key,num()(value)]));};
const stage=shape({id,stage:one(stageNames),status:one(["running","succeeded","failed"]),started_at:date,ended_at:nullable(date),elapsed_ms:nullable(num()),counts});
const trace={trace_id:id,trace_delivery_status:one(["disabled","pending","submitted","failed"])};
const member=shape({document_id:id,version_id:id,metadata_revision_id:id,chunk_set_id:id,title:str(1000),coverage,chunk_count:count(5000)});
const option=shape({document_id:id,version_id:id,metadata_revision_id:id,chunk_set_id:id,title:str(1000),coverage,chunk_count:count(5000),embedding_input_tokens:count(40_955_000),max_tokens:num(1000,100,true),overlap_tokens:count(200),created_at:date});
function unique(items:Record<string,any>[],field:string){if(new Set(items.map(item=>item[field])).size!==items.length)throw Error();}
export const SAFE_ERROR_CODES=["INVALID_REQUEST","INVALID_ORIGIN","NOT_FOUND","IDEMPOTENCY_CONFLICT","SNAPSHOT_NOT_READY","SNAPSHOT_REVOKED","RETRY_NOT_ALLOWED","DENSE_LIMIT_EXCEEDED","DENSE_BUDGET_EXCEEDED","DENSE_STAGE_INCOMPLETE","EMBEDDING_UNCERTAIN","RECONCILIATION_INCOMPLETE","SEARCH_INCOMPLETE","DENSE_UNAVAILABLE","DATABASE_UNAVAILABLE","INVALID_IDEMPOTENCY_KEY","provider_not_configured","embedding_configuration_invalid","embedding_input_invalid","embedding_response_invalid","embedding_unavailable","vector_invalid","index_configuration_invalid","index_not_ready","index_unavailable","index_response_invalid","index_request_invalid","provider_response_too_large"];
const safeCode=one(SAFE_ERROR_CODES);
const snapshotShape=shape({id,status:one(["indexing","dense_ready","failed","revoked"]),created_at:date,config,configuration_hash:hash,members:array(member,20),chunk_count:count(5000),attempt:num(3,0,true),max_attempts:one([3]),retryable:bool,error_code:nullable(safeCode),usage,events:array(stage,100),...trace});
export function validateSnapshot(value:unknown):Snapshot {const result=snapshotShape(value);unique(result.members,"document_id");unique(result.members,"chunk_set_id");if(!result.members.length||result.members.reduce((n:number,m:any)=>n+m.chunk_count,0)!==result.chunk_count)throw Error();return result;}
export function validateOptions(value:unknown):DenseOptions {const result=shape({configured:shape({openai:bool,pinecone:bool,index:bool}),config,chunk_sets:array(option,100),next_cursor:one([null]),price:shape({version:str(100),currency:one(["USD"]),input_per_million:num(100),source_url:url,checked_at:str(100),total_status:one(["partial"])})})(value);unique(result.chunk_sets,"chunk_set_id");if(result.chunk_sets.some((item:any)=>item.overlap_tokens>=item.max_tokens))throw Error();return result;}
const candidate=shape({rank:num(40,1,true),chunk_id:id,document_id:id,version_id:id,chunk_set_id:id,title:str(1000),source_url:nullable(url),section_path:array(str(),30),text:str(200000),token_count:count(8191),coverage,quantitative_extraction_eligible:bool,score:num(1.000001,-1.000001)});
export function validateSearch(value:unknown):SearchResult {const result=shape({id,snapshot_id:id,created_at:date,query_hash:hash,configuration_hash:hash,cached:bool,results:array(candidate,40),candidate_count:count(40),rejected_count:count(40),warnings:array(str(1000),40),usage,events:array(stage,100),...trace})(value);unique(result.results,"chunk_id");if(result.results.length+result.rejected_count>result.candidate_count||result.results.some((item:any,index:number)=>item.rank!==index+1))throw Error();return result;}
export function validateSnapshotPage(value:unknown){const result=shape({items:array(validateSnapshot,20),next_cursor:one([null])})(value);unique(result.items,"id");return result as {items:Snapshot[];next_cursor:null};}
export function validateEnvelope(value:unknown){return shape({snapshot:validateSnapshot,reused:bool,status_url:str(100)})(value) as {snapshot:Snapshot;reused:boolean;status_url:string};}
export function assertScope(snapshot:Snapshot,setIds:string[]){if(snapshot.members.length!==setIds.length||snapshot.members.some(member=>!setIds.includes(member.chunk_set_id)))throw Error("The snapshot does not match the selected saved sets.");}
export function assertResultScope(result:SearchResult,snapshot:Snapshot){if(result.snapshot_id!==snapshot.id||result.configuration_hash!==snapshot.configuration_hash||result.results.some(candidate=>!snapshot.members.some(member=>candidate.document_id===member.document_id&&candidate.version_id===member.version_id&&candidate.chunk_set_id===member.chunk_set_id&&candidate.title===member.title&&candidate.coverage===member.coverage)))throw Error("The search response does not match the selected snapshot.");}

export function assertFrozenMembers(snapshot:Snapshot,expected:Snapshot["members"]){if(snapshot.members.length!==expected.length||snapshot.members.some(member=>!expected.some(source=>(["document_id","version_id","metadata_revision_id","chunk_set_id","title","coverage","chunk_count"] as const).every(key=>source[key]===member[key]))))throw Error("The snapshot source version or metadata differs from the selected source boundary.");}
