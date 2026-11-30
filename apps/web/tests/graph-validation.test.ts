import assert from 'node:assert/strict';import test from 'node:test';
import {status,result,assessment,detail,key,other} from './graph-fixtures.ts';
const lib=await import('../src/lib/graph-validation.ts').catch(()=>({})) as Record<string,any>;
test('graph request closes template, strict integer bounds, root count and extra fields',()=>{
 assert.equal(typeof lib.validateGraphWrite,'function');const body={assessment_id:assessment.id,template:'overlap',root_ids:[key,other],max_nodes:100};assert.deepEqual(lib.validateGraphWrite('query',body),body);
 for(const bad of [{...body,template:'MATCH (n)'},{...body,root_ids:[key,key]},{...body,max_nodes:true},{...body,max_nodes:101},{...body,max_nodes:1.5},{...body,cypher:'RETURN 1'},{...body,template:'shared_resource'},{...body,max_nodes:0}])assert.throws(()=>lib.validateGraphWrite('query',bad));
});
test('graph response closes fields and counts, forbids independence and unknown state promotion',()=>{
 assert.equal(typeof lib.validateGraphResult,'function');assert.deepEqual(lib.validateGraphStatus(status),status);assert.deepEqual(lib.validateGraphResult(result),result);
 for(const patch of [{safe_to_sum:true},{independent_studies:1},{unique_participants:1},{overlap_assessment:'disjoint'},{returned_node_count:0},{truncated:true},{max_hops:3},{password:'secret'},{projection_revision:assessment.registry_revision+1}])assert.throws(()=>lib.validateGraphResult({...result,...patch}));
 assert.throws(()=>lib.validateGraphStatus({...status,extra:1}));
});
test('graph binding enforces pinned scope, typed eligible roots and fixture/research trust',()=>{
 assert.equal(typeof lib.assertGraphBinding,'function');assert.throws(()=>lib.assertGraphBinding({...result,root_ids:[detail.records.find((r:any)=>r.type==='study').id]},assessment,detail));
 const analysis=detail.records.find((r:any)=>r.type==='analysis');const valid={...result,root_ids:[analysis.id]};lib.assertGraphBinding(valid,assessment,detail);
 assert.throws(()=>lib.assertGraphBinding({...valid,dataset_id:other},assessment,detail));
 assert.throws(()=>lib.assertGraphBinding(valid,{...assessment,basis:'original_draft'},detail));
 assert.throws(()=>lib.assertGraphBinding(valid,{...assessment,document_ids:[]},detail));
});
test('graph provenance rejects forged node labels, unpinned assertions, direction and proposed records',()=>{
 assert.equal(typeof lib.assertGraphBinding,'function');const r=detail.records.find((r:any)=>r.type==='analysis');const base={...result,root_ids:[r.id],returned_node_count:1,nodes:[{id:r.id,type:'Analysis',label:r.data.label,record_revision_id:r.revision_id,review_status:r.status,missingness:[]}],records:[r],assertions:detail.assertions.filter((a:any)=>r.source_assertion_ids.includes(a.id)),reviews:[r.latest_review]};
 lib.assertGraphBinding(lib.validateGraphResult(base),assessment,detail);
 for(const bad of [{...base,nodes:[{...base.nodes[0],label:'Forged'}]},{...base,nodes:[{...base.nodes[0],record_revision_id:other}]},{...base,assertions:base.assertions.map((a:any)=>({...a,quote:'Forged quotation',source_end:16}))},{...base,records:[{...r,status:'proposed',latest_review:null}]}])assert.throws(()=>lib.assertGraphBinding(lib.validateGraphResult(bad),assessment,detail));
 assert.throws(()=>lib.validateGraphResult({...base,state:'unavailable'}));
});
test('relationship responses reject unrelated eligible nodes, forged edge IDs and altered missingness',()=>{
 const r=detail.records.find((r:any)=>r.type==='analysis'),study=detail.records.find((r:any)=>r.type==='study');
 const base={...result,root_ids:[r.id],returned_node_count:1,nodes:[{id:r.id,type:'Analysis',label:r.data.label,record_revision_id:r.revision_id,review_status:r.status,missingness:[]}],records:[r],assertions:detail.assertions.filter((a:any)=>r.source_assertion_ids.includes(a.id)),reviews:[r.latest_review]};
 assert.throws(()=>lib.assertGraphBinding(lib.validateGraphResult({...base,nodes:[{...base.nodes[0],missingness:['invented flag']}]}),assessment,detail));
 assert.throws(()=>lib.assertGraphBinding(lib.validateGraphResult({...base,returned_node_count:2,nodes:[...base.nodes,{id:study.id,type:'Study',label:study.data.label,record_revision_id:study.revision_id,review_status:study.status,missingness:[]}],records:[r,study],assertions:detail.assertions.filter((a:any)=>[...r.source_assertion_ids,...study.source_assertion_ids].includes(a.id)),reviews:[r.latest_review,study.latest_review]}),assessment,detail));
});
test('graph edge identity uses the supporting record namespace and relationship type',()=>{
 assert.equal(typeof lib.graphEdgeId,'function');assert.equal(lib.graphEdgeId(key,'USES'),'1062c1e3-3848-5dc0-8dfe-541f3ba085e6');
});
