import assert from 'node:assert/strict';
import test from 'node:test';
import {createRunAdmission} from '../src/lib/run-controller.ts';
import {proxyRun,submitRun} from '../src/lib/run-backend.ts';
import {validateRun,validateRunEvidence,validateRunEvent,validateRunRequest} from '../src/lib/run-validation.ts';
import {handleBriefRequest} from '../src/lib/brief-backend.ts';
import {assertExportBytes,sha256,validateBrief,validateBriefMutation} from '../src/lib/brief-validation.ts';
import {envelope,evidence,event,finalRun,id,input,other,pending,run} from './run-fixtures.ts';
import {fresh} from './brief-fixtures.ts';

import {ambiguous,enrichedInput,enrichedRun,largeExternalContext,partial,record,scope,target,unavailable} from './m15-fixtures.ts';

test('admission accepts both explicit profiles and rejects missing, invalid or profile-mismatched scope',async()=>{
 assert.deepEqual(validateRunRequest(input),input);
 assert.deepEqual(validateRunRequest({...input,external_scope:null}),{...input,external_scope:null});
 assert.deepEqual(validateRunRequest(enrichedInput),enrichedInput);
 for(const bad of [
  {...input,external_scope:scope},
  {...enrichedInput,external_scope:null},
  {...enrichedInput,external_scope:undefined},
  {...enrichedInput,external_scope:{...scope,target_label:' '}},
  {...enrichedInput,external_scope:{...scope,target_label:scope.phenotype_label}},
  {...enrichedInput,external_scope:{...scope,selected_target_id:'guess'}},
  {...enrichedInput,external_scope:{...scope,selected_phenotype_id:'EFO_0/path'}},
  {...enrichedInput,external_scope:{...scope,unreviewed_scope:'extra'}},
  {...enrichedInput,include_open_targets:false},
  {...enrichedInput,profile_id:input.profile_id},
 ])assert.throws(()=>validateRunRequest(bad));
 const request=new Request('http://localhost:3000/api/runs',{method:'POST',headers:{origin:'http://localhost:3000','content-type':'application/json','idempotency-key':id},body:JSON.stringify(enrichedInput)});
 let sent:unknown;
 const response=await submitRun(request,'',async(_,init)=>{sent=JSON.parse(init!.body as string);return Response.json(envelope,{status:202});});
 assert.equal(response.status,202);
 assert.deepEqual(sent,enrichedInput);
});

test('paper history remains readable while enriched progress and context are pinned',()=>{
 assert.deepEqual(validateRun(finalRun),finalRun);
 assert.deepEqual(validateRunEvidence(evidence,validateRun(finalRun)),evidence);
 assert.deepEqual(validateRun({...finalRun,external_context:null}),{...finalRun,external_context:null});
 assert.equal(validateRunEvent({...event,stage:'query_open_targets'},id).stage,'query_open_targets');
 assert.throws(()=>validateRun({...finalRun,progress:{...finalRun.progress,completed_stages:['query_open_targets']}}));
 assert.throws(()=>validateRun({...enrichedRun(partial),progress:finalRun.progress}));
 assert.throws(()=>validateRun({...finalRun,external_context:partial}));
 const queued=validateRun(enrichedRun(null,run));
 assert.equal(validateRunEvidence({...pending,external_context:null},queued).external_context,null);
});

test('partial, unavailable and ambiguous context preserve the original assessment and paper claims',()=>{
 for(const context of [unavailable,partial,ambiguous,{...partial,records:[],excluded_by_filters:2}]){
  const saved=validateRun(enrichedRun(context));
  const checked=validateRunEvidence({...evidence,external_context:context},saved);
  assert.deepEqual(checked.draft,evidence.draft);
  assert.deepEqual(checked.assessment,evidence.assessment);
  assert.deepEqual(checked.external_context,context);
 }
});

test('context rejects foreign records, unsafe public fields and inconsistent completeness or provenance',()=>{
 for(const bad of [
  {...partial,private_receipt:'raw'},
  {...partial,run_id:other},
  {...partial,payload_sha256:'wrong'},
  {...partial,complete:true},
  {...partial,excluded_by_filters:0},
  {...partial,records:[{...record,target_id:'ENSG00000100002'}]},
  {...partial,records:[{...record,provenance:record.provenance.map(c=>c.field==='score'?{...c,pointer:c.pointer.replace('/0/','/1/')}:c)}]},
  {...partial,status:'complete',complete:true},
  {...partial,retrieved_at:null},
  {...partial,records:[{...record,provenance:record.provenance.map(c=>({...c,raw_sha256:'b'.repeat(64)}))}]},
  {...partial,records:[{...record,publications:[{...record.publications[0],identifier:'999'}]}]},
  {...ambiguous,candidates:{...ambiguous.candidates,targets:[target,target]}},
 ])assert.throws(()=>validateRun(enrichedRun(bad)));
 const saved=validateRun(enrichedRun(partial));
 assert.throws(()=>validateRunEvidence({...evidence,external_context:{...partial,payload_sha256:'b'.repeat(64)}},saved));
 const withdrawn={...evidence,availability:'unavailable',draft:null,assessment:null,unavailable_reason:'SOURCE_UNAVAILABLE'};
 assert.throws(()=>validateRunEvidence({...withdrawn,external_context:partial},saved));
 assert.equal(validateRunEvidence({...withdrawn,external_context:null},saved).external_context,null);
});

test('Brief keeps eight sections and public external context under the enriched run profile',()=>{
 const baseline=fresh().verified;
 assert.equal(validateBrief(baseline.brief).presentation?.sections.length,8);
 const runId=baseline.brief.run_id;
 const externalContext={...partial,run_id:runId};
 const enriched={...baseline.brief,external_context:externalContext,provenance:{...baseline.brief.provenance,configuration:{...baseline.brief.provenance.configuration,profile_id:enrichedInput.profile_id}}};
 const checked=validateBriefMutation({...baseline,brief:enriched}).brief;
 assert.deepEqual(checked.external_context,externalContext);
 assert.deepEqual(checked.presentation,baseline.brief.presentation);
 assert.throws(()=>validateBrief({...baseline.brief,external_context:externalContext}));
 assert.throws(()=>validateBrief({...enriched,external_context:{...externalContext,run_id:other}}));
 assert.throws(()=>validateBrief({...enriched,external_context:null}));
 assert.throws(()=>validateBrief({...fresh().unavailable,external_context:externalContext,provenance:enriched.provenance}));
});

test('editing the displayed scope invalidates an in-flight admission while preserving the accepted key',async()=>{
 const saved=new Map<string,string>(), states:ReturnType<typeof import('../src/lib/run-controller.ts')['emptyAdmission']>[]=[],sent:unknown[]=[];
 let settle!:(value:typeof envelope)=>void,started! :()=>void;
 const begun=new Promise<void>(resolve=>{started=resolve;});
 const controller=createRunAdmission({storage:{getItem:key=>saved.get(key)??null,setItem:(key,value)=>{saved.set(key,value);}},onChange:state=>states.push(state),request:async(_,init)=>{sent.push(JSON.parse(init!.body as string));started();return new Promise(resolve=>{settle=resolve;});}});
 const work=controller.submit(input);
 await begun;
 controller.scopeChanged();
 settle(envelope);
 await work;
 assert.equal(states.at(-1)?.runId,null);
 await controller.submit(input);
 assert.equal(states.at(-1)?.runId,id);
 assert.equal(sent.length,1);
 controller.scopeChanged();
 assert.equal(states.at(-1)?.runId,null);
 controller.dispose();
});

test('an enriched Brief manifest retains context and rejects missing or foreign run context',async()=>{
 const original=fresh().verified_json.export,manifest=JSON.parse(original.content);
 manifest.provenance.configuration.profile_id=enrichedInput.profile_id;
 function sortKeys(value:any):any{
  if(Array.isArray(value))return value.map(sortKeys);
  if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(key=>[key,sortKeys(value[key])]));
  return value;
 }
 const exact=JSON.stringify(sortKeys({content:manifest.content,basis_hash:manifest.brief.basis_hash,provenance:manifest.provenance})).replace(/[\u007f-\uffff]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0'));
 manifest.brief.content_hash=manifest.verification.content_hash=await sha256(exact);
 async function checked(context:unknown){
  const content=JSON.stringify({...manifest,external_context:context}),hash=await sha256(content);
  return assertExportBytes({...original,content,manifest_sha256:hash,content_sha256:hash,content_bytes:new TextEncoder().encode(content).length});
 }
 const externalContext={...largeExternalContext(),run_id:manifest.provenance.run_id};
 await checked(externalContext);
 await assert.rejects(()=>checked(undefined));
 await assert.rejects(()=>checked({...externalContext,run_id:other}));
});

test('status and evidence proxies admit a bounded context larger than the historical status ceiling',async()=>{
 const large=largeExternalContext();
 assert.ok(JSON.stringify(large).length>65536);
 const fetcher:typeof fetch=async url=>Response.json(String(url).endsWith('/evidence')?{...evidence,external_context:large}:enrichedRun(large));
 assert.equal((await proxyRun(id,'GET',undefined,fetcher)).status,200);
 const result=await proxyRun(`${id}/evidence`,'GET',undefined,fetcher);
 assert.equal(result.status,200);
 assert.deepEqual((await result.json()).assessment,evidence.assessment);
});

test('a saved Brief accepts every bounded record while context rejects excess study links',async()=>{
 const brief=fresh().verified.brief;
 const externalContext={...largeExternalContext(),run_id:brief.run_id};
 const provenance={...brief.provenance,configuration:{...brief.provenance.configuration,profile_id:enrichedInput.profile_id}};
 const url=`http://localhost:3000/api/briefs/${brief.id}`;
 const result=await handleBriefRequest(new Request(url),`briefs/${brief.id}`,async()=>Response.json({...brief,provenance,external_context:externalContext}));
 assert.equal(result.status,200);
 assert.deepEqual((await result.json()).presentation,brief.presentation);
 const [matched,...others]=externalContext.records[0].publications;
 const tooMany={...externalContext,records:[{...externalContext.records[0],publications:[{...matched,study_ids:[...matched.study_ids,id]},...others]},...externalContext.records.slice(1)]};
 assert.throws(()=>validateBrief({...brief,provenance,external_context:tooMany}));
});

test('later source withdrawal prevents the evidence proxy from publishing an earlier context',async()=>{
 const fetcher:typeof fetch=async url=>Response.json(String(url).endsWith('/evidence')?{...evidence,external_context:partial}:enrichedRun(null));
 const result=await proxyRun(`${id}/evidence`,'GET',undefined,fetcher);
 assert.equal(result.status,409);
 const error=await result.json();
 assert.equal(error.code,'SOURCE_UNAVAILABLE');
 assert.equal(error.external_context,undefined);
});

test('implicit Open Targets selections match the requested labels under Unicode case folding',()=>{
 const asImplicit=(targetRequest:string,targetLabel:string,phenotypeRequest:string,phenotypeLabel:string)=>{
  const targetCandidate={...partial.candidates.targets[0],label:targetLabel};
  const phenotypeCandidate={...partial.candidates.diseases[0],label:phenotypeLabel};
  return {...partial,request:{target_label:targetRequest,phenotype_label:phenotypeRequest},
   target:{...targetCandidate,selection:'unique_exact_label'},phenotype:{...phenotypeCandidate,selection:'unique_exact_label'},
   candidates:{targets:[targetCandidate],diseases:[phenotypeCandidate]}};
 };
 const match=asImplicit('Straße','STRAẞE','Σίγμα','ΣΊΓΜΑ');
 assert.equal(validateRun(enrichedRun(match)).external_context?.target?.label,'STRAẞE');
 assert.equal(validateRun(enrichedRun(asImplicit('ꭰ','Ꭰ','Οδυσσεύς','ΟΔΥΣΣΕΎΣ'))).external_context?.phenotype?.label,'ΟΔΥΣΣΕΎΣ');
 for(const bad of [
  asImplicit('Unrelated gene','Test gene','Test phenotype','Test phenotype'),
  asImplicit('Test gene','Test gene','Unrelated phenotype','Test phenotype'),
  asImplicit('I gene','ı gene','Test phenotype','Test phenotype'),
 ])assert.throws(()=>validateRun(enrichedRun(bad)));
 assert.equal(validateRun(enrichedRun({...partial,request:{...scope,target_label:'Alias confirmed by identifier'}})).external_context?.target?.id,scope.selected_target_id);
});

test('a rejection for an edited scope is persisted without replacing the current form error',async()=>{
 const saved=new Map<string,string>();
 let started!:()=>void,reject!:(cause:Error)=>void;
 const pending=new Promise<void>(resolve=>{started=resolve;});
 const state={current:{error:'',ambiguous:false,hasUnconfirmed:false}};
 const controller=createRunAdmission({
  storage:{getItem:key=>saved.get(key)??null,setItem:(key,value)=>{saved.set(key,value);}},
  onChange:next=>{state.current=next;},
  request:async()=>{started();return new Promise((_,fail)=>{reject=fail;});},
 });
 const work=controller.submit(enrichedInput);
 await pending;
 controller.scopeChanged();
 reject(Object.assign(new Error('The original snapshot is not ready.'),{status:422,code:'SNAPSHOT_NOT_READY'}));
 await work;
 assert.equal(state.current.error,'');
 assert.equal(state.current.ambiguous,false);
 assert.equal(state.current.hasUnconfirmed,false);
 const [row]=JSON.parse(saved.get('m11:create:index')!);
 assert.equal(row.rejected,true);
 controller.dispose();
});

test('an unconfirmed response for an edited scope retains its exact payload and recovery key',async()=>{
 const saved=new Map<string,string>(),wire:{key:string|null;body:unknown}[]=[];
 let started!:()=>void,reject!:(cause:Error)=>void;
 const pending=new Promise<void>(resolve=>{started=resolve;});
 const state={current:{ambiguous:false,hasUnconfirmed:false}};
 const controller=createRunAdmission({
  storage:{getItem:key=>saved.get(key)??null,setItem:(key,value)=>{saved.set(key,value);}},
  onChange:next=>{state.current=next;},
  request:async(_,init)=>{
   wire.push({key:new Headers(init?.headers).get('idempotency-key'),body:JSON.parse(init!.body as string)});
   if(wire.length===2)return envelope;
   started();
   return new Promise((_,fail)=>{reject=fail;});
  },
 });
 const work=controller.submit(enrichedInput);
 await pending;
 controller.scopeChanged();
 reject(Error('Disconnected after admission'));
 await work;
 assert.equal(state.current.ambiguous,true);
 assert.equal(state.current.hasUnconfirmed,true);
 await controller.retry();
 assert.deepEqual(wire,[wire[0],{key:wire[0].key,body:enrichedInput}]);
 assert.equal(state.current.ambiguous,false);
 controller.dispose();
});
