import test from 'node:test';
import assert from 'node:assert/strict';
import {input,run,finalRun,envelope,evidence,pending,event,overlap,id,other} from './run-fixtures.ts';
const v=await import('../src/lib/run-validation.ts').catch(()=>({})) as Record<string,any>;
test('run admission rejects forged configuration, enrichment and invalid filter scope',()=>{
 assert.equal(typeof v.validateRunRequest,'function');assert.deepEqual(v.validateRunRequest(input),input);
 for(const bad of [{...input,workspace_id:other},{...input,registry_revision:2},{...input,include_open_targets:true},{...input,question:' '},{...input,question:'x'.repeat(2001)},{...input,filters:{...input.filters,year_min:2001,year_max:2000}},{...input,filters:{...input.filters,human_status:true}},{...input,profile_id:'custom'}])assert.throws(()=>v.validateRunRequest(bad));
});
test('all eight run states are closed, bounded and have consistent deadlines and identities',()=>{
 assert.equal(typeof v.validateRun,'function');
 for(const status of ['queued','running','interrupted','completed','insufficient','degraded','failed','cancelled']){
  const terminal=['completed','insufficient','degraded','failed','cancelled'].includes(status),started=status!=='queued';
  const value={...run,status,execution_started_at:started?run.created_at:null,deadline_at:started?finalRun.deadline_at:null,
   finished_at:terminal?finalRun.finished_at:null,answer_status:['completed','degraded'].includes(status)?'supported':status==='insufficient'?'insufficient':'pending',
   error:status==='failed'?{code:'INTERNAL_ERROR',retryable:false}:null};
  assert.equal(v.validateRun(value,id).status,status);
 }
 for(const bad of [{...run,unknown:1},{...run,run_id:other},{...run,status:'reviewed'},{...run,execution_ms:true},{...run,remaining_ms:120001},{...run,configuration_hash:'A'.repeat(64)},{...run,progress:{...run.progress,current_stages:['fuse','fuse']}},{...run,progress:{...run.progress,current_stages:['fuse'],completed_stages:['fuse']}},{...run,usage:{...run.usage,generation_calls:6}},{...run,usage:{...run.usage,new_estimated_usd:Infinity}},{...finalRun,resume_allowed:true},{...run,resume_allowed:true},{...run,draft_url:`/api/v1/evidence-drafts/${other}`}])assert.throws(()=>v.validateRun(bad,id));
 assert.deepEqual(v.validateRunEnvelope(envelope,202),envelope);for(const bad of [{...envelope,status_url:`/api/v1/runs/${other}`},{...envelope,events_url:'https://evil.test'},{...envelope,reused:false,status:'completed'}])assert.throws(()=>v.validateRunEnvelope(bad,202));assert.throws(()=>v.validateRunEnvelope(envelope,200));
});
test('status validates deadline continuity, terminal meaning and uncertainty accounting',()=>{
 for(const bad of [
  {...finalRun,deadline_at:'2026-11-03T12:04:00Z'},
  {...finalRun,execution_started_at:null},
  {...finalRun,finished_at:'2026-11-03T11:59:00Z'},
  {...finalRun,status:'failed'},
  {...finalRun,status:'insufficient'},
  {...finalRun,error:{code:'INTERNAL_ERROR',retryable:false}},
  {...run,usage:{...run.usage,uncertain_usd:.02}},
  {...run,usage:{...run.usage,new_estimated_usd:.1}},
 ])assert.throws(()=>v.validateRun(bad,id));
});
test('run evidence preserves exact draft and original assessment and rejects cross-pin or incomplete claims',()=>{
 assert.equal(typeof v.validateRunEvidence,'function');assert.deepEqual(v.validateRunEvidence(evidence,finalRun),evidence);assert.deepEqual(v.validateRunEvidence(pending,run),pending);
 for(const bad of [{...evidence,run_id:other},{...evidence,draft:{...evidence.draft,query_hash:'c'.repeat(64)}},{...evidence,draft:{...evidence.draft,status:'running',answer_status:'draft'}},{...evidence,draft:{...evidence.draft,revision:3}},{...evidence,assessment:{...evidence.assessment,basis:'explicit_reassessment'}},{...evidence,assessment:{...evidence.assessment,registry_revision:999}},{...evidence,availability:'pending'},{...evidence,assessment:null}])assert.throws(()=>v.validateRunEvidence(bad,finalRun));
 const withdrawn={...evidence,availability:'unavailable',draft:null,assessment:null,unavailable_reason:'SOURCE_UNAVAILABLE'};assert.equal(v.validateRunEvidence(withdrawn,finalRun).draft,null);
 assert.equal(v.validateRunOverlap(overlap,finalRun).status,'not_assessed');assert.throws(()=>v.validateRunOverlap({...overlap,assessment_id:other},finalRun));assert.throws(()=>v.validateRunOverlap({...overlap,results:[{}]},finalRun));
});
test('safe progress rejects unknown events, overlong content, mismatched sequence and terminal lies',()=>{
 assert.equal(typeof v.validateRunEvent,'function');assert.deepEqual(v.validateRunEvent(event,id,'1'),event);
 for(const bad of [{...event,seq:0},{...event,run_id:other},{...event,summary:'x'.repeat(301)},{...event,type:'claim'},{...event,code:'raw_provider_error'},{...event,stage:'invented'},{...event,type:'completed'},{...event,secret:'private'}])assert.throws(()=>v.validateRunEvent(bad,id,String(bad.seq)));assert.throws(()=>v.validateRunEvent(event,id,'2'));
});

test('run overlap cannot promote stale/truncated rows or drop saved result IDs',async()=>{
 const g=await import('./graph-fixtures.ts');
 // Recast an entirely synthetic proof fixture to exercise the research trust rules.
 const convert=(value:any):any=>Array.isArray(value)?value.map(convert):value&&typeof value==='object'?Object.fromEntries(Object.entries(value).map(([k,v])=>[k,k==='basis'&&v==='illustrative'?'original_draft':k==='coverage'&&v==='illustrative'?'full_text':k==='status'&&v==='fixture_curated'?'human_attested':k==='review_status'&&v==='fixture_curated'?'human_attested':k==='method'&&v==='fixture_curated'?'human_attestation':k==='reviewer_id'&&v==='illustrative-fixture'?'local-human-attested':convert(v)])):value;
 const a=convert({...g.assessment,basis:'original_draft',draft_id:id,context_id:id,snapshot_id:id,summaries:g.assessment.summaries.map((s:any)=>({...s,scope:'included_context_documents',snapshot_id:id}))});
 const d=convert(g.detail),row=convert(g.result),r={...finalRun,evidence_registry_snapshot_id:a.evidence_registry_snapshot_id,registry_revision:a.registry_revision,assessment_id:a.id,graph_result_ids:[row.id]};
 const wrapper={...overlap,assessment_id:a.id,evidence_registry_snapshot_id:a.evidence_registry_snapshot_id,coverage:'available',status:'ready',results:[row]};
 assert.equal(v.validateRunOverlap(wrapper,r,a,d).results.length,1);
 const bounded={...wrapper,coverage:'bounded_subset',warnings:[{code:'GRAPH_BOUNDED_SUBSET',message:'Selected roots cover a bounded subset.',stage:'check_overlap'}]};
 assert.equal(v.validateRunOverlap(bounded,r,a,d).coverage,'bounded_subset');
 for(const bad of [{...bounded,results:[]},{...bounded,results:[{...row,state:'stale',current_registry_revision:row.registry_revision+1}]},{...bounded,results:[{...row,state:'truncated',truncated:true}]}])assert.throws(()=>v.validateRunOverlap(bad,r,a,d));
 const stale={...row,state:'stale',current_registry_revision:row.registry_revision+1},truncated={...row,state:'truncated',truncated:true};
 for(const bad of [{...wrapper,results:[]},{...wrapper,results:[stale]},{...wrapper,results:[truncated]},{...wrapper,results:[{...row,state:'stale',truncated:true,current_registry_revision:row.registry_revision+1}]}])assert.throws(()=>v.validateRunOverlap(bad,r,a,d));
 assert.equal(v.validateRunOverlap({...wrapper,status:'stale',coverage:'bounded_subset',results:[stale]},r,a,d).status,'stale');
 assert.equal(v.validateRunOverlap({...wrapper,status:'truncated',coverage:'bounded_subset',results:[truncated]},r,a,d).status,'truncated');
 // Mixed saved query outcomes aggregate conservatively: truncation outranks stale history.
 const cohort=d.records.find((record:any)=>record.type==='cohort');
 const sharedTruncated={...row,id:other,template:'shared_resource',root_ids:[cohort.id],max_nodes:1,state:'truncated',truncated:true,nodes:[{id:cohort.id,type:'Cohort',label:cohort.data.canonical_name,record_revision_id:cohort.revision_id,review_status:cohort.status,missingness:[]}],edges:[],records:[cohort],assertions:d.assertions.filter((assertion:any)=>cohort.source_assertion_ids.includes(assertion.id)),reviews:[cohort.latest_review]};
 const mixedRun={...r,graph_result_ids:[stale.id,sharedTruncated.id]},mixed={...wrapper,status:'truncated',coverage:'bounded_subset',results:[stale,sharedTruncated],warnings:[{code:'GRAPH_STALE',message:'One saved result is historical.',stage:'check_overlap'},{code:'GRAPH_TRUNCATED',message:'One saved result is truncated.',stage:'check_overlap'}]};
 const mixedResult=v.validateRunOverlap(mixed,mixedRun,a,d);assert.equal(mixedResult.status,'truncated');assert.deepEqual(mixedResult.warnings,mixed.warnings);
 for(const bad of [{...mixed,status:'ready'},{...mixed,status:'stale'},{...mixed,results:[stale]},{...mixed,results:[sharedTruncated]}])assert.throws(()=>v.validateRunOverlap(bad,mixedRun,a,d));
 const partial={...wrapper,status:'unavailable',coverage:'unavailable',warnings:[{code:'GRAPH_UNAVAILABLE',message:'A later template was unavailable; saved results remain historical.',stage:'check_overlap'}]};
 assert.equal(v.validateRunOverlap(partial,r,a,d).results.length,1);
 assert.equal(v.validateRunOverlap({...partial,results:[stale]},r,a,d).results[0].state,'stale');
 assert.throws(()=>v.validateRunOverlap({...partial,results:[]},r,a,d));
 assert.throws(()=>v.validateRunOverlap({...partial,warnings:[]},r,a,d));
 const withdrawn={...wrapper,status:'unavailable',coverage:'unavailable',results:[],warnings:[{code:'SOURCE_VERIFICATION_UNAVAILABLE',message:'Source unavailable.',stage:'check_overlap'}]};assert.equal(v.validateRunOverlap(withdrawn,r).results.length,0);
 assert.throws(()=>v.validateRunOverlap({...withdrawn,warnings:[]},r));
});

test('authoritative input text and filter values must hash to exact admitted run pins',async()=>{
 assert.equal(typeof v.assertRunInputHashes,'function');await v.assertRunInputHashes(evidence,finalRun);
 await assert.rejects(()=>v.assertRunInputHashes({...evidence,input:{...evidence.input,question:'Changed question',normalized_question:'Changed question'}},finalRun));
 await assert.rejects(()=>v.assertRunInputHashes({...evidence,input:{...evidence.input,filters:{...evidence.input.filters,include_unknown:true}}},finalRun));
});

test('filter pin hashing matches Python ensure_ascii for Unicode metadata',async()=>{
 const filters={...evidence.input.filters,ancestries:['é😀']};
 await v.assertRunInputHashes({...evidence,input:{...evidence.input,filters}},{...finalRun,filter_hash:'6033d42a5e8356c8c717b59d18ffa120167660dede40948dac3decf470c38f96'});
});
test('a saved run pins its confirmed variant and study type values',async()=>{
 const filters={...evidence.input.filters,variant_ids:['rs72613567'],study_types:['cohort']};
 const run={...finalRun,filter_hash:'c3e420086f6e813f6944c5a961c9376095da8a39497fa622fc655168270c7e2e'};
 const scoped={...evidence,input:{...evidence.input,filters}};
 const checked=v.validateRunEvidence(scoped,run);
 await v.assertRunInputHashes(checked,run);
 const changed=v.validateRunEvidence({...scoped,input:{...scoped.input,filters:{...filters,study_types:['review']}}},run);
 await assert.rejects(()=>v.assertRunInputHashes(changed,run));
});


test('W3 graph wrapper status and coverage use an explicit consistent matrix',()=>{
 const pairs=[['pending','available'],['pending','bounded_subset'],['pending','unavailable'],['not_assessed','available'],['not_assessed','pending'],['not_assessed','unavailable'],['unavailable','available'],['unavailable','not_assessable'],['unavailable','pending'],['ready','not_assessable'],['ready','available'],['stale','bounded_subset'],['truncated','bounded_subset']];
 for(const [status,coverage] of pairs)assert.throws(()=>v.validateRunOverlap({...overlap,status,coverage},finalRun),`${status}/${coverage} with no proven result`);
 assert.equal(v.validateRunOverlap({...overlap,status:'not_assessed',coverage:'not_assessable'},finalRun).status,'not_assessed');
 assert.equal(v.validateRunOverlap({...overlap,status:'unavailable',coverage:'unavailable',warnings:[{code:'GRAPH_UNAVAILABLE',message:'Projection unavailable.',stage:'check_overlap'}]},finalRun).status,'unavailable');
});
