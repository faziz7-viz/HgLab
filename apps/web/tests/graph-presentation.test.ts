import assert from 'node:assert/strict';import test from 'node:test';
import {result} from './graph-fixtures.ts';
const lib=await import('../src/lib/graph-presentation.ts').catch(()=>({})) as Record<string,any>;
test('relationship copy never promotes no-edge, stale, truncated, subset or meta membership to independence',()=>{
 assert.equal(typeof lib.graphMeaning,'function');assert.equal(lib.graphMeaning(result),'No documented relationship in this bounded query; overlap is unknown.');for(const state of ['stale','truncated','pending','unavailable','unprepared','failed'])assert.equal(lib.graphMeaning({...result,state}),'Overlap not fully assessed');assert.equal(lib.graphMeaning({...result,edges:[{type:'OVERLAP_ASSERTION',relation:'explicitly_disjoint'}]}),'Documented relationships are shown for this saved basis.');
});
test('fixed documented-subset scenario is allowed without granting arbitrary fixture or research trust',async()=>{
 const {validateFixtures,validateRegistryWrite}=await import('../src/lib/registry-validation.ts');const {FIXTURE_SLUGS}=await import('../src/lib/registry-types.ts');assert.deepEqual(validateRegistryWrite('fixtures/documented-subset',{}),{});assert.throws(()=>validateRegistryWrite('fixtures/arbitrary',{}));assert.equal(validateFixtures({fixtures:FIXTURE_SLUGS.map(slug=>({slug,label:slug,description:'Fixed local example'}))}).fixtures.length,6);assert.throws(()=>validateRegistryWrite('fixtures/documented-subset',{kind:'research'}));
});
test('projection reconciliation allows exhausted processing recovery but blocks exhausted terminal events and local concurrent actions',()=>{
 assert.equal(typeof lib.canReconcileProjection,'function');
 const event={status:'processing',attempt:3,max_attempts:3};
 assert.equal(lib.canReconcileProjection(event,false),true);
 assert.equal(lib.canReconcileProjection(event,true),false);
 for(const status of ['completed','failed','pending'])assert.equal(lib.canReconcileProjection({...event,status},false),false);
 for(const status of ['pending','processing','failed','completed'])assert.equal(lib.canReconcileProjection({...event,status,attempt:2},false),true);
 assert.equal(lib.canReconcileProjection(null,false),true);
 assert.equal(lib.canReconcileProjection(null,true),false);
});
