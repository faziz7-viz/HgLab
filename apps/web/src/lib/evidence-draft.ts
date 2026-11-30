import type {ContextResult} from "./context";
import type {ChunkDetail} from "./chunking";
import {normalizeQuestion} from "./retrieval.ts";
import {UUID} from "./retrieval-validation.ts";
import {assertCitationSource, assertDraftBinding, validateDraft} from "./evidence-draft-validation.ts";
export type MissingText={status:"known"|"not_reported"|"not_extracted"|"not_applicable";value:string|null};
export type DraftEvidence={id:string;claim_text:string;source_span_ids:string[];chunk_ids:string[];gene_variant:MissingText;phenotype:MissingText;population:MissingText;study_id:null;analysis_ids:never[];source_coverage:"full_text"|"abstract_only"|"identifier_only";reported_measures:{name:string;source_value:string;unit:MissingText}[];limitations:string[];extraction_status:"extracted"|"unresolved"};
export type DraftClaim={id:string;revision:number;claim_text:string;evidence_ids:string[];citation_ids:string[];verification_status:"supported"|"unresolved";checks:string[];limitations:string[];count_summary_ids:never[]};
export type DraftCitation={id:string;claim_id:string;claim_revision:number;document_id:string;version_id:string;metadata_revision_id:string;chunk_id:string;source_span_id:string;source_start:number;source_end:number;quote:string;title:string|null;doi:string|null;canonical_url:string|null;coverage:"full_text"|"abstract_only"|"identifier_only";identity_check:"passed"|"failed";location_check:"passed"|"failed";numeric_check:"passed"|"failed"|"not_applicable";support_check:"supported"|"unsupported"|"unknown";rationale:string;checked_at:string;checker_version:string};
export type DraftResult={id:string;context_id:string;search_id:string;snapshot_id:string;query_hash:string;configuration_hash:string;created_at:string;finished_at:string|null;status:"queued"|"running"|"completed"|"failed";answer_status:"draft"|"supported"|"partial"|"insufficient";model:"gpt-5.4-mini-2026-03-17";revision:number;cached:boolean;warnings:string[];limitations:string[];unanswered_questions:string[];conflicts:{claim_ids:string[];summary:string}[];evidence:DraftEvidence[];claims:DraftClaim[];citations:DraftCitation[];usage:{generation_calls:number;input_tokens:number;output_tokens:number;estimated_generation_usd:number;reserved_generation_usd:number;uncertain:boolean;cost_status:"partial"};stages:{stage:string;started_at:string;ended_at:string|null;status:"running"|"succeeded"|"failed"|"skipped"}[];trace_id:string;trace_delivery_status:string};
export type DraftState={result:DraftResult|null;loading:boolean;inspecting:boolean;error:string;excerpt:{citation:DraftCitation;detail:ChunkDetail}|null};
export const emptyDraftState=():DraftState=>({result:null,loading:false,inspecting:false,error:"",excerpt:null});
type Storage=Pick<globalThis.Storage,"getItem"|"setItem">;
const memory=new Map<string,string>();
const fallback:Storage={getItem:key=>memory.get(key)??null,setItem:(key,value)=>{memory.set(key,value);}};
export function draftStorage():Storage {try {return typeof window!=="undefined"?window.sessionStorage:fallback;}catch{return fallback;}}
/** Persistent opaque keys/IDs only: source text and the question never enter browser storage. */
export function createEvidenceDraft({context,question,request,onChange,storage=draftStorage(),draftId,boundResult}:{context?:ContextResult;question?:string;request:(path:string,init?:RequestInit)=>Promise<unknown>;onChange:(state:DraftState)=>void;storage?:Storage;draftId?:string;boundResult?:DraftResult}) {
 let active=true,state=emptyDraftState();const pending=new Map<string,AbortController>();
 const storageKey=context?`m08:${context.id}:${context.configuration_hash}`:"";
 let saved:{key:string;id?:string}|null=null;
 try {saved=JSON.parse(storage.getItem(storageKey)??fallback.getItem(storageKey)??"null");}catch{try {saved=JSON.parse(fallback.getItem(storageKey)??"null");}catch{}}
 // A quota failure can leave a readable key-only primary record beside a newer accepted ID.
 // Merge only matching operation keys; unrelated storage records cannot change this operation.
 try {
  const remembered=JSON.parse(fallback.getItem(storageKey)??"null");
  if(saved&&remembered?.key===saved.key&&typeof remembered.id==="string"&&UUID.test(remembered.id)&&!saved.id)saved={...saved,id:remembered.id};
 } catch {}
 if(!saved||!UUID.test(saved.key)||saved.id&&!UUID.test(saved.id))saved={key:crypto.randomUUID()};
 let resultId=draftId??saved.id;
 function persist(){if(storageKey)try {storage.setItem(storageKey,JSON.stringify(saved));}catch{fallback.setItem(storageKey,JSON.stringify(saved));}}
 persist();
 function publish(patch:Partial<DraftState>){if(active){state={...state,...patch};onChange(state);}}
 function stop(){for(const ctrl of pending.values())ctrl.abort();pending.clear();}
 function start(slot:string){pending.get(slot)?.abort();const ctrl=new AbortController();pending.set(slot,ctrl);return {signal:AbortSignal.any([ctrl.signal,AbortSignal.timeout(40000)]),current:()=>active&&pending.get(slot)===ctrl&&!ctrl.signal.aborted};}
 function assertBound(result:DraftResult){if(boundResult){const immutable=(d:DraftResult)=>({...d,cached:false,trace_delivery_status:'disabled'});if(JSON.stringify(immutable(result))!==JSON.stringify(immutable(boundResult)))throw Error("The run-bound draft changed its saved scientific content.");}}
 function accept(value:unknown){const result=validateDraft(value);assertBound(result);if(context)assertDraftBinding(result,context);if(resultId&&result.id!==resultId)throw Error("The saved draft identity changed.");resultId=result.id;saved!.id=result.id;persist();publish({result});}
 async function poll(){if(!active||!resultId||state.loading)return;const op=start("draft");pending.get("detail")?.abort();pending.delete("detail");publish({loading:true,result:null,error:"",excerpt:null,inspecting:false});try{const value=await request(`/api/evidence-drafts/${resultId}`,{signal:op.signal});if(op.current())accept(value);}catch{if(op.current())publish({result:null,error:"The saved draft is unavailable or its source boundary changed. Reload the saved draft after reviewing local sources."});}finally{if(op.current())publish({loading:false});}}
 async function prepare(){if(!active||state.loading)return;if(resultId){await poll();return;}const op=start("draft");publish({loading:true,error:"",result:null,excerpt:null});try{if(!context||!question||!normalizeQuestion(question)||Array.from(question).length>2000)throw Error("The original question and prepared context are required.");const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(normalizeQuestion(question)));const hash=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");if(!op.current())return;if(hash!==context.query_hash)throw Error("The question changed. Prepare a new context first.");const value=await request("/api/evidence-drafts",{method:"POST",headers:{"Content-Type":"application/json","Idempotency-Key":saved!.key},body:JSON.stringify({context_id:context.id,question}),signal:op.signal});if(op.current())accept(value);}catch(cause){if(op.current())publish({error:cause instanceof Error?cause.message:"Draft creation stopped safely. Reuse this operation key when checking again."});}finally{if(op.current())publish({loading:false});}}
 async function inspect(id:string) {
  const result=state.result,citation=result?.citations.find(c=>c.id===id);
  if(!active||!result||!citation)return;
  const op=start("detail");
  publish({excerpt:null,inspecting:true,error:""});
  // Chunk reads establish location, but only a saved-draft read rechecks current source eligibility.
  async function revalidate() {
   const current=validateDraft(await request(`/api/evidence-drafts/${result!.id}`,{signal:op.signal}));assertBound(current);
   if(!op.current()||state.result!==result)return false;
   if(context)assertDraftBinding(current,context);
   const keys=["id","context_id","search_id","snapshot_id","query_hash","configuration_hash","revision","model","status","answer_status"] as const;
   if(keys.some(key=>current[key]!==result![key])||
      JSON.stringify(current.citations.find(c=>c.id===id))!==JSON.stringify(citation)||
      JSON.stringify(current.claims.find(c=>c.id===citation!.claim_id))!==JSON.stringify(result!.claims.find(c=>c.id===citation!.claim_id))) {
    throw Error("The immutable draft or citation revision changed.");
   }
   return true;
  }
  try {
   if(!await revalidate())return;
   const detail=await request(`/api/chunks/${citation.chunk_id}`,{signal:op.signal}) as ChunkDetail;
   if(!op.current()||state.result!==result)return;
   assertCitationSource(citation,detail,context);
   // A source may be revoked while its chunk is loading; do not publish across that boundary.
   if(!await revalidate())return;
   publish({excerpt:{citation,detail}});
  } catch {
   if(op.current())publish({result:null,error:"The exact cited passage is unavailable or no longer matches its source or current eligibility. No verified excerpt is displayed."});
  } finally {
   if(op.current())publish({inspecting:false});
  }
 }

 return {prepare,poll,inspect,closeExcerpt(){pending.get("detail")?.abort();pending.delete("detail");publish({excerpt:null,inspecting:false});},cancel(){stop();publish({result:null,loading:false,inspecting:false,excerpt:null,error:""});},dispose(){stop();active=false;}};
}
