import type {DraftResult,DraftCitation} from "./evidence-draft.ts";
import type {ContextResult} from "./context";
import type {ChunkDetail} from "./chunking";
import {chunkSegments} from "./chunking.ts";
import {normalizeQuestion} from "./retrieval.ts";
import {SECRET,UUID} from "./retrieval-validation.ts";
type Check=(value:unknown)=>any;
function fail():never{throw Error("The evidence draft or its exact citation boundary could not be verified.");}
const shape=(fields:Record<string,Check>):Check=>v=>{if(!v||typeof v!=="object"||Array.isArray(v))fail();const input=v as Record<string,unknown>;if(Object.keys(input).length!==Object.keys(fields).length||Object.keys(input).some(k=>!(k in fields)))fail();return Object.fromEntries(Object.entries(fields).map(([k,c])=>[k,c(input[k])]));};
const str=(max=2000):Check=>v=>typeof v==="string"&&Array.from(v).length<=max&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(v)&&!SECRET.test(v)?v:fail();
const one=(xs:unknown[]):Check=>v=>xs.includes(v)?v:fail();
const num=(max=1e9,min=0,integer=false):Check=>v=>typeof v==="number"&&Number.isFinite(v)&&v>=min&&v<=max&&(!integer||Number.isSafeInteger(v))?v:fail();
const array=(c:Check,max=20):Check=>v=>Array.isArray(v)&&v.length<=max?v.map(c):fail();
const nullable=(c:Check):Check=>v=>v===null?null:c(v);
const id:Check=v=>typeof v==="string"&&UUID.test(v)?v:fail();
const hash:Check=v=>typeof v==="string"&&/^[a-f0-9]{64}$/.test(v)?v:fail();
const date:Check=v=>typeof v==="string"&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(v)&&Number.isFinite(Date.parse(v))?v:fail();
const bool=one([true,false]),coverage=one(["full_text","abstract_only","identifier_only"]),empty=array(id,0),texts=array(str());
const missing:Check=v=>{const x=shape({status:one(["known","not_reported","not_extracted","not_applicable"]),value:nullable(str())})(v);if((x.status==="known")!==(typeof x.value==="string"&&x.value.trim().length>0)||x.status!=="known"&&x.value!==null)fail();return x;};
export const DRAFT_CHECKS=["identity_passed","identity_failed","location_passed","location_failed","numeric_passed","numeric_failed","numeric_not_applicable","support_supported","support_unsupported","support_unknown","count_basis_missing","evidence_missing","source_wording_passed","source_wording_failed","source_grounding_passed","source_grounding_failed"];
export const DRAFT_ERROR_CODES=["DRAFT_UNAVAILABLE","DRAFT_BUDGET_EXCEEDED","DRAFT_INCOMPLETE","DRAFT_LIMIT_REACHED","INVALID_REQUEST","NOT_FOUND","FILTER_SCOPE_MISMATCH","IDEMPOTENCY_CONFLICT"];
export function validateDraftRequest(v:unknown):{context_id:string;question:string}{const x=shape({context_id:id,question:str()})(v);if(!normalizeQuestion(x.question))fail();return x;}
const url:Check=v=>{str()(v);const u=new URL(String(v));if(u.protocol!=="https:"||u.username||u.password||u.port&&u.port!=="443")fail();return v;};
export function validateDraft(v:unknown):DraftResult{
 const d:DraftResult=shape({id,context_id:id,search_id:id,snapshot_id:id,query_hash:hash,configuration_hash:hash,created_at:date,finished_at:nullable(date),status:one(["queued","running","completed","failed"]),answer_status:one(["draft","supported","partial","insufficient"]),model:one(["gpt-5.4-mini-2026-03-17"]),revision:num(100,1,true),cached:bool,warnings:texts,limitations:texts,unanswered_questions:texts,conflicts:array(shape({claim_ids:array(id,8),summary:str()})),evidence:array(shape({id,claim_text:str(),source_span_ids:array(id,24),chunk_ids:array(id,8),gene_variant:missing,phenotype:missing,population:missing,study_id:one([null]),analysis_ids:empty,source_coverage:coverage,reported_measures:array(shape({name:str(),source_value:str(),unit:missing})),limitations:texts,extraction_status:one(["extracted","unresolved"])}),8),claims:array(shape({id,revision:num(100,1,true),claim_text:str(),evidence_ids:array(id,8),citation_ids:array(id,24),verification_status:one(["supported","unresolved"]),checks:array(one(DRAFT_CHECKS)),limitations:texts,count_summary_ids:empty}),8),citations:array(shape({id,claim_id:id,claim_revision:num(100,1,true),document_id:id,version_id:id,metadata_revision_id:id,chunk_id:id,source_span_id:id,source_start:num(2e6,0,true),source_end:num(2e6,1,true),quote:str(200000),title:nullable(str()),doi:nullable(str()),canonical_url:nullable(url),coverage,identity_check:one(["passed","failed"]),location_check:one(["passed","failed"]),numeric_check:one(["passed","failed","not_applicable"]),support_check:one(["supported","unsupported","unknown"]),rationale:str(),checked_at:date,checker_version:str(200)}),24),usage:shape({generation_calls:num(5,0,true),input_tokens:num(1e9,0,true),output_tokens:num(10000,0,true),estimated_generation_usd:num(.25),reserved_generation_usd:num(.25),uncertain:bool,cost_status:one(["partial"])}),stages:array(shape({stage:one(["validate_scope","extract_evidence","draft_answer","verify_citations","repair","recheck","finalize"]),started_at:date,ended_at:nullable(date),status:one(["running","succeeded","failed","skipped"])}),20),trace_id:id,trace_delivery_status:one(["disabled","pending","submitted","failed"])})(v);
 for(const xs of [d.evidence,d.claims,d.citations])if(new Set(xs.map(x=>x.id)).size!==xs.length)fail();
 // Only policies whose support rules are implemented here can authorize saved evidence.
 if(d.citations.some(c=>!["m08-v4","m08-v5"].includes(c.checker_version)))fail();
 for(const c of d.citations){const claim=d.claims.find(x=>x.id===c.claim_id);if(!claim||claim.revision!==c.claim_revision||!claim.citation_ids.includes(c.id)||c.source_end<=c.source_start||Array.from(c.quote).length!==c.source_end-c.source_start)fail();}
 if(new Set(d.citations.map(c=>c.checker_version)).size>1)fail();
 for(const c of d.claims){
  if(c.evidence_ids.some(id=>!d.evidence.some(e=>e.id===id))||c.citation_ids.some(id=>!d.citations.some(x=>x.id===id&&x.claim_id===c.id)))fail();
  if(c.verification_status!=="supported")continue;
  const citations=c.citation_ids.map(id=>d.citations.find(x=>x.id===id)!);
  const generated=citations.length>0&&citations.every(x=>x.checker_version==="m08-v5");
  const generatedChecks=["identity_passed","location_passed","source_grounding_passed","support_supported",...citations.map(x=>`numeric_${x.numeric_check}`)];
  const wordingSupported=generated
   ?generatedChecks.every(check=>c.checks.includes(check))&&!c.checks.some(check=>check.endsWith("_failed")||["count_basis_missing","evidence_missing","support_unknown","support_unsupported","source_wording_passed"].includes(check))
   :c.checks.includes("source_wording_passed")&&!c.checks.includes("source_wording_failed")&&citations.every(x=>x.quote.includes(c.claim_text));
  if(!c.claim_text.trim()||!wordingSupported||!c.evidence_ids.length||!citations.length||c.evidence_ids.some(id=>{const e=d.evidence.find(e=>e.id===id)!;return e.source_coverage==="identifier_only"||e.extraction_status!=="extracted";})||citations.some(x=>x.identity_check!=="passed"||x.location_check!=="passed"||x.numeric_check==="failed"||x.support_check!=="supported"||x.coverage==="identifier_only"))fail();
 }
 if(d.conflicts.some(x=>x.claim_ids.some(id=>!d.claims.some(c=>c.id===id))))fail();
 if(d.answer_status==="supported"&&(d.unanswered_questions.length>0||d.conflicts.length>0||!d.claims.length||d.claims.some(c=>c.verification_status!=="supported")||d.status!=="completed"))fail();
 if(d.answer_status==="partial"&&!d.claims.some(c=>c.verification_status==="supported"))fail();
 if((d.status==="queued"||d.status==="running")&&d.answer_status!=="draft"||d.status==="failed"&&d.answer_status!=="insufficient")fail();
 return d;
}
export function assertDraftBinding(d:DraftResult,c:ContextResult){if(d.context_id!==c.id||d.search_id!==c.search_id||d.snapshot_id!==c.snapshot_id||d.query_hash!==c.query_hash)fail();for(const e of d.evidence)if(e.chunk_ids.some(id=>!c.context_chunk_ids.includes(id)))fail();for(const citation of d.citations){const row=c.candidates.find(r=>r.candidate.chunk_id===citation.chunk_id&&r.included)?.candidate;if(!row||row.document_id!==citation.document_id||row.version_id!==citation.version_id||(citation.title!==null&&row.title!==citation.title)||row.coverage!==citation.coverage)fail();}}
export function assertCitationSource(c:DraftCitation,detail:ChunkDetail,context?:ContextResult){const chunk=detail.chunk;if(chunk.id!==c.chunk_id||chunk.document_id!==c.document_id||chunk.document_version_id!==c.version_id)fail();chunkSegments(detail);if(context){const row=context.candidates.find(r=>r.included&&r.candidate.chunk_id===c.chunk_id)?.candidate;if(!row||chunk.text!==row.text||chunk.chunk_set_id!==row.chunk_set_id||chunk.token_count!==row.token_count||chunk.quantitative_extraction_eligible!==row.quantitative_extraction_eligible)fail();}const mapping=chunk.span_mappings.find(m=>m.source_span_id===c.source_span_id&&m.source_start<=c.source_start&&m.source_end>=c.source_end);if(!mapping)fail();const start=mapping.chunk_start+c.source_start-mapping.source_start;if(Array.from(chunk.text).slice(start,start+c.source_end-c.source_start).join("")!==c.quote)fail();}
