import {chunkEligibility, type BuildChunkSetResponse, type ChunkSet} from './chunking.ts';
import {chunkBuildResponse} from './chunking-validation.ts';
import {documentStates, type DocumentDetail, type DocumentSummary, type Version} from './ingestion.ts';
import type {HybridSnapshot} from './hybrid.ts';
import type {Member,Snapshot} from './retrieval.ts';
import {assertFrozenMembers,assertScope,UUID,validateEnvelope,validateSnapshot} from './retrieval-validation.ts';
import {assertHybridMembers,validateHybridEnvelope,validateHybridPage,validateHybridSnapshot} from './hybrid-validation.ts';

export type CorpusSource={document_id:string;version_id:string;metadata_revision_id:string;title:string;coverage:'full_text'|'abstract_only'};
export type LibraryCorpusState={loading:boolean;preparing:boolean;sources:CorpusSource[];excluded:{id:string;title:string;reason:string}[];snapshot:HybridSnapshot|null;denseSnapshot:Snapshot|null;error:string;notice:string};
export const emptyLibraryCorpusState=():LibraryCorpusState=>({loading:false,preparing:false,sources:[],excluded:[],snapshot:null,denseSnapshot:null,error:'',notice:''});
type RequestJson=(path:string,init?:RequestInit)=>Promise<unknown>;
type Inventory={sources:CorpusSource[];excluded:LibraryCorpusState['excluded'];details:Map<string,DocumentDetail>};
const fields=['document_id','version_id','metadata_revision_id','title','coverage'] as const;
const limitMessage='All parsed sources exceed the limit of 20 documents, 5,000 chunks, or 500,000 prepared input tokens. Choose an explicit custom scope.';
const changedMessage='The parsed Library changed. Prepare all parsed sources again before starting a review.';
function sourceKey(sources:CorpusSource[]){return JSON.stringify([...sources].sort((a,b)=>a.document_id.localeCompare(b.document_id)).map(source=>fields.map(field=>source[field])));}
/** A full equality check, never a subset check or a comparison of document counts alone. */
export function corpusMatches(snapshot:Pick<Snapshot,'members'>|null,sources:CorpusSource[]):boolean {
 return !!snapshot&&sources.length>0&&snapshot.members.length===sources.length&&new Set(sources.map(s=>s.document_id)).size===sources.length&&new Set(snapshot.members.map(m=>m.document_id)).size===sources.length&&snapshot.members.every(member=>sources.some(source=>fields.every(field=>member[field]===source[field])));
}
function object(value:unknown):Record<string,any>{if(!value||typeof value!=='object'||Array.isArray(value))throw Error('The Library returned an invalid source response.');return value as Record<string,any>;}
function validId(value:unknown):value is string{return typeof value==='string'&&UUID.test(value);}
function summary(value:unknown):DocumentSummary {
 const d=object(value),metadata=object(d.metadata);
 if(!validId(d.id)||!validId(d.workspace_id)||!documentStates.includes(d.state)||!(metadata.title===null||typeof metadata.title==='string'&&metadata.title.length<=1000)||typeof metadata.publication_status!=='string'||!(d.latest_version_id===null||validId(d.latest_version_id))||!(d.metadata_revision_id===null||validId(d.metadata_revision_id)))throw Error('The Library returned an invalid source identity.');
 return d as DocumentSummary;
}
function detail(value:unknown,expected:DocumentSummary):DocumentDetail {
 const raw=object(value),d=summary(raw.document);
 if(d.id!==expected.id||d.workspace_id!==expected.workspace_id||d.state!==expected.state||d.latest_version_id!==expected.latest_version_id||d.metadata_revision_id!==expected.metadata_revision_id||d.metadata.title!==expected.metadata.title||!Array.isArray(raw.versions)||raw.versions.length>100)throw Error(changedMessage);
 const versions=raw.versions as Version[];
 if(versions.some(v=>!v||!validId(v.id)||v.document_id!==d.id||v.workspace_id!==d.workspace_id)||new Set(versions.map(v=>v.id)).size!==versions.length)throw Error('The Library returned an invalid source version.');
 return {document:d,versions};
}
function currentVersion(d:DocumentDetail):Version {
 const v=d.versions.find(version=>version.id===d.document.latest_version_id);
 if(!v||!validId(d.document.metadata_revision_id))throw Error('A parsed source is missing its current version or metadata revision. Refresh the Library.');
 if(!['full_text','abstract_only','metadata_only'].includes(v.access_level)||v.access_level!==d.document.latest_version_access_level||typeof v.parse_status!=='string'||!v.metadata||typeof v.metadata.publication_status!=='string'||!v.metadata_provenance||!v.rights||typeof v.rights.reuse_permitted!=='boolean'||!['recorded','review_required'].includes(v.rights_status))throw Error('The Library returned invalid source eligibility details.');
 return v;
}
function assertDense(updated:Snapshot,expected:Snapshot){
 if(updated.id!==expected.id||updated.configuration_hash!==expected.configuration_hash||JSON.stringify(updated.config)!==JSON.stringify(expected.config))throw Error('The prepared source snapshot identity changed.');
 assertFrozenMembers(updated,expected.members);
}
function assertHybrid(updated:HybridSnapshot,expected:HybridSnapshot){
 if(updated.id!==expected.id||updated.dense_snapshot_id!==expected.dense_snapshot_id||updated.configuration_hash!==expected.configuration_hash||updated.lexical_config_hash!==expected.lexical_config_hash||JSON.stringify(updated.config)!==JSON.stringify(expected.config))throw Error('The prepared search snapshot identity changed.');
 assertHybridMembers(updated,expected.members);
}
function bindHybrid(hybrid:HybridSnapshot,dense:Snapshot,sources:CorpusSource[]){
 if(dense.status!=='dense_ready'||hybrid.dense_snapshot_id!==dense.id||!corpusMatches(dense,sources)||!corpusMatches(hybrid,sources)||JSON.stringify(hybrid.config)!==JSON.stringify(dense.config))throw Error('The search snapshot does not match all current parsed sources.');
 assertHybridMembers(hybrid,dense.members);
}

/** One operation owns the corpus, including transports that finish after cancellation. */
export function createLibraryCorpus({request,onChange}:{request:RequestJson;onChange:(state:LibraryCorpusState)=>void}) {
 let state=emptyLibraryCorpusState(),active=true,pending:AbortController|null=null,inventoryReady=false;
 let hybridSubmission:{denseId:string;key:string}|null=null;
 const publish=(patch:Partial<LibraryCorpusState>)=>{if(active){state={...state,...patch};onChange(state);}};
 function start(){pending?.abort();const controller=new AbortController();pending=controller;return {signal:controller.signal,current:()=>active&&pending===controller&&!controller.signal.aborted};}
 type Operation=ReturnType<typeof start>;
 async function read(op:Operation,path:string,init?:RequestInit){
  if(!op.current())throw Error('Source preparation cancelled.');
  const signal=AbortSignal.any([op.signal,AbortSignal.timeout(init?.method==='POST'?40000:15000)]);signal.throwIfAborted();
  const result=await request(path,{...init,signal});signal.throwIfAborted();
  if(!op.current())throw Error('Source preparation cancelled.');return result;
 }
 const post=(op:Operation,path:string,body:unknown,key?:string)=>read(op,path,{method:'POST',headers:{'Content-Type':'application/json',...(key?{'Idempotency-Key':key}:{})},body:JSON.stringify(body)});
 const fail=(op:Operation,cause:unknown)=>{if(op.current()){inventoryReady=false;publish({snapshot:null,denseSnapshot:null,error:cause instanceof Error&&cause.message?cause.message:'The complete parsed Library could not be verified. Refresh its sources.',notice:''});}};
 async function inventory(op:Operation):Promise<Inventory>{
  const documents:DocumentSummary[]=[],seen=new Set<string>(),cursors=new Set<string>();let cursor:string|null=null;
  do {
   const page=object(await read(op,`/api/documents?limit=100${cursor?`&cursor=${cursor}`:''}`));
   if(!Array.isArray(page.items)||page.items.length>100||!(page.next_cursor===null||validId(page.next_cursor)))throw Error('The Library returned an incomplete document page.');
   const items=page.items.map(summary);
   if(page.next_cursor!==null&&page.next_cursor!==items.at(-1)?.id)throw Error('The Library returned an invalid page cursor.');
   for(const d of items){if(seen.has(d.id))throw Error('The Library changed while its pages were loaded. Refresh all sources.');seen.add(d.id);documents.push(d);}
   if(documents.length>10000)throw Error('The complete Library exceeds the source inventory limit; no subset was selected.');
   cursor=page.next_cursor;
   if(cursor){if(cursors.has(cursor))throw Error('The Library repeated a page cursor. Refresh all sources.');cursors.add(cursor);}
  }while(cursor);
  const sources:CorpusSource[]=[],excluded:LibraryCorpusState['excluded']=[],details=new Map<string,DocumentDetail>();
  for(const d of documents){
   const title=d.metadata.title||'Untitled source';
   if(d.state!=='parsed'){excluded.push({id:d.id,title,reason:d.state==='received'?'Received; parsed text is not available.':`Source status: ${d.state.replaceAll('_',' ')}.`});continue;}
   const loaded=detail(await read(op,`/api/documents/${d.id}`),d),version=currentVersion(loaded);
   const reason=chunkEligibility(loaded.document,version)||(!version.rights.evidence_url||!version.rights.license_label||version.rights.license_label==='Unknown'?'Recorded reuse rights need review before this source can be searched.':null);
   if(reason){excluded.push({id:d.id,title,reason});continue;}
   if(!/^[a-f0-9]{64}$/.test(version.parsed_artifact_hash??'')||version.raw_text_hash!==version.parsed_artifact_hash)throw Error('A parsed source has invalid text provenance. Review it in Library.');
   sources.push({document_id:d.id,version_id:version.id,metadata_revision_id:d.metadata_revision_id!,title,coverage:version.access_level as CorpusSource['coverage']});details.set(d.id,loaded);
  }
  sources.sort((a,b)=>a.document_id.localeCompare(b.document_id));
  return {sources,excluded,details};
 }
 function acceptInventory(value:Inventory){inventoryReady=true;publish({sources:value.sources,excluded:value.excluded});}
 async function exact(op:Operation,hybrid:HybridSnapshot,sources:CorpusSource[],knownDense?:Snapshot|null){
  const dense=validateSnapshot(await read(op,`/api/corpus-snapshots/${hybrid.dense_snapshot_id}`));
  if(dense.id!==hybrid.dense_snapshot_id)throw Error('The selected source snapshot returned a different identity.');
  if(knownDense)assertDense(dense,knownDense);
  const updated=validateHybridSnapshot(await read(op,`/api/hybrid/snapshots/${hybrid.id}`));assertHybrid(updated,hybrid);bindHybrid(updated,dense,sources);
  return {dense,hybrid:updated};
 }
 async function load(){
  if(!active)return;const previous=state.snapshot,parent=state.denseSnapshot,op=start();inventoryReady=false;publish({loading:true,preparing:false,snapshot:null,denseSnapshot:null,error:'',notice:''});
  try{
   const value=await inventory(op);acceptInventory(value);
   if(value.sources.length>20)throw Error(limitMessage);
   if(!value.sources.length){publish({notice:'No eligible parsed sources are available. Review the excluded sources in Library.'});return;}
   let candidate=previous&&corpusMatches(previous,value.sources)?previous:null;
   if(!candidate){const history=validateHybridPage(await read(op,'/api/hybrid/snapshots'));candidate=history.items.find(item=>item.status==='ready'&&corpusMatches(item,value.sources))??null;}
   if(candidate){const found=await exact(op,candidate,value.sources,candidate===previous?parent:null);if(found.hybrid.status==='ready')publish({snapshot:found.hybrid,denseSnapshot:found.dense,notice:'Search is ready across all eligible parsed sources.'});}
   else publish({notice:'Prepare search to include every eligible parsed source.'});
  }catch(cause){fail(op,cause);}finally{if(op.current()){pending=null;publish({loading:false});}}
 }
 async function advance(op:Operation,dense:Snapshot,hybrid:HybridSnapshot|null){
  if(!corpusMatches(dense,state.sources))throw Error('The prepared snapshot does not include all current parsed sources.');
  if(dense.status==='failed'||dense.status==='revoked'){publish({denseSnapshot:dense,snapshot:null,error:'Source preparation stopped. Inspect the saved snapshot or prepare again after reviewing the source status.'});return;}
  publish({denseSnapshot:dense});
  if(dense.status!=='dense_ready')return;
  if(!hybrid){
   if(hybridSubmission?.denseId!==dense.id)hybridSubmission={denseId:dense.id,key:crypto.randomUUID()};
   const envelope=validateHybridEnvelope(await post(op,'/api/hybrid/snapshots',{dense_snapshot_id:dense.id},hybridSubmission.key));
   if(envelope.status_url!==`/api/v1/hybrid/snapshots/${envelope.snapshot.id}`)throw Error('Search preparation returned an invalid status location.');
   hybrid=envelope.snapshot;
  }else{const updated=validateHybridSnapshot(await read(op,`/api/hybrid/snapshots/${hybrid.id}`));assertHybrid(updated,hybrid);hybrid=updated;}
  bindHybrid(hybrid,dense,state.sources);
  publish({snapshot:hybrid,notice:hybrid.status==='ready'?'Search is ready across all eligible parsed sources.':'Checking every saved source for search.',error:hybrid.status==='failed'||hybrid.status==='revoked'?'Search preparation stopped. Inspect the saved snapshot before retrying.':''});
 }
 async function prepare(){
  if(!active||state.loading||state.preparing)return;
  if(!inventoryReady){publish({error:state.error||'Refresh the complete Library before preparing search.'});return;}
  const op=start();publish({preparing:true,snapshot:null,denseSnapshot:null,error:'',notice:'Preparing all eligible parsed sources…'});
  try{
   const value=await inventory(op);acceptInventory(value);
   if(!value.sources.length)throw Error('No eligible parsed sources are available to prepare.');
   if(value.sources.length>20)throw Error(limitMessage);
   const sets:ChunkSet[]=[],members:Member[]=[];
   for(const source of value.sources){
    const loaded=value.details.get(source.document_id)!,version=currentVersion(loaded);
    const built=chunkBuildResponse(await post(op,`/api/documents/${source.document_id}/chunk-sets`,{version_id:source.version_id,config:{max_tokens:500,overlap_tokens:75}})) as BuildChunkSetResponse;
    const set=built.chunk_set;
    if(set.document_id!==source.document_id||set.document_version_id!==source.version_id||set.workspace_id!==loaded.document.workspace_id||set.coverage!==source.coverage||set.parsed_artifact_hash!==version.parsed_artifact_hash||set.parser_version!==version.parser_version||set.config.max_tokens!==500||set.config.overlap_tokens!==75||set.chunk_count===0)throw Error('Saved passages do not match the requested current source version and settings.');
    sets.push(set);members.push({...source,chunk_set_id:set.id,chunk_count:set.chunk_count});
   }
   if(new Set(sets.map(set=>set.id)).size!==sets.length||sets.reduce((n,set)=>n+set.chunk_count,0)>5000||sets.reduce((n,set)=>n+set.total_embedding_input_tokens,0)>500000)throw Error(limitMessage);
   const current=await inventory(op);acceptInventory(current);if(sourceKey(current.sources)!==sourceKey(value.sources))throw Error(changedMessage);
   const envelope=validateEnvelope(await post(op,'/api/corpus-snapshots',{chunk_set_ids:sets.map(set=>set.id)},crypto.randomUUID()));
   if(envelope.status_url!==`/api/v1/corpus-snapshots/${envelope.snapshot.id}`)throw Error('Source preparation returned an invalid status location.');
   assertScope(envelope.snapshot,sets.map(set=>set.id));assertFrozenMembers(envelope.snapshot,members);
   await advance(op,envelope.snapshot,null);
  }catch(cause){fail(op,cause);}finally{if(op.current()){pending=null;publish({preparing:false});}}
 }
 async function refresh(){
  if(!active||state.loading||state.preparing||!state.denseSnapshot)return;
  const previous=state.denseSnapshot,hybrid=state.snapshot,op=start();publish({preparing:true,error:''});
  try{const dense=validateSnapshot(await read(op,`/api/corpus-snapshots/${previous.id}`));assertDense(dense,previous);await advance(op,dense,hybrid);}catch(cause){fail(op,cause);}finally{if(op.current()){pending=null;publish({preparing:false});}}
 }
 async function revalidate():Promise<HybridSnapshot|null>{
  if(!active||state.loading||state.preparing||!state.snapshot||state.snapshot.status!=='ready'||!state.denseSnapshot)return null;
  const previous=state.snapshot,parent=state.denseSnapshot,original=state.sources,op=start();inventoryReady=false;publish({loading:true,snapshot:null,error:''});
  try{
   const value=await inventory(op);acceptInventory(value);
   if(sourceKey(original)!==sourceKey(value.sources)||!corpusMatches(previous,value.sources))throw Error(changedMessage);
   const result=await exact(op,previous,value.sources,parent);
   if(result.hybrid.status!=='ready')throw Error('The complete search snapshot is no longer ready. Refresh its preparation status.');
   publish({snapshot:result.hybrid,denseSnapshot:result.dense});return result.hybrid;
  }catch(cause){fail(op,cause);return null;}finally{if(op.current()){pending=null;publish({loading:false});}}
 }
 return {load,prepare,refresh,revalidate,dispose(){active=false;pending?.abort();pending=null;}};
}
