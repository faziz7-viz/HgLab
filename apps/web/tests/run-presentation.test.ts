import test from 'node:test';import assert from 'node:assert/strict';
import {run,finalRun,id,input} from './run-fixtures.ts';
const p=await import('../src/lib/run-presentation.ts').catch(()=>({})) as Record<string,any>;
test('eight review states have clear distinct labels and research insufficiency differs from operational degradation',()=>{
 assert.equal(typeof p.runPresentation,'function');const labels=new Set();
 for(const status of ['queued','running','interrupted','completed','insufficient','degraded','failed','cancelled']){const model=p.runPresentation({...run,status});assert.ok(model.title);assert.ok(model.description);labels.add(model.title);}assert.equal(labels.size,8);
 assert.match(p.runPresentation({...finalRun,status:'insufficient',answer_status:'insufficient'}).description,/supported claim/i);
 assert.match(p.runPresentation({...finalRun,status:'degraded',answer_status:'partial'}).description,/operational|graph/i);
 assert.match(p.runPresentation({...finalRun,answer_status:'partial'}).description,/partial/i);
 assert.match(p.runPresentation({...run,status:'failed',error:{code:'PROVIDER_OUTCOME_UNKNOWN',retryable:false}}).description,/uncertain/i);
});
test('review action eligibility comes from exact authoritative state and the original deadline',()=>{
 assert.equal(typeof p.canResumeRun,'function');const interrupted={...run,status:'interrupted',resume_allowed:true,deadline_at:finalRun.deadline_at};
 assert.equal(p.canResumeRun(interrupted,Date.parse(run.created_at)),true);
 for(const patch of [{resume_allowed:false},{status:'failed'},{remaining_ms:0},{resume_count:2},{deadline_at:run.created_at},{usage:{...run.usage,uncertain:true}}])assert.equal(p.canResumeRun({...interrupted,...patch},Date.parse(run.created_at)),false);
 assert.equal(p.isStandardReviewParameters({dense_top_k:40,lexical_top_k:40,fused_top_k:80,rrf_k:60}),true);assert.equal(p.isStandardReviewParameters({dense_top_k:20,lexical_top_k:40,fused_top_k:80,rrf_k:60}),false);
 assert.match(p.runScopeText(input.filters),/All eligible/);assert.match(p.runScopeText({...input.filters,year_min:2000,source_types:['review'],full_text_only:true}),/2000/);
});
