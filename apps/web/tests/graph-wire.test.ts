import assert from 'node:assert/strict';import test from 'node:test';import {readFileSync} from 'node:fs';
import {validateRegistryView,validateSnapshotDetail} from '../src/lib/registry-validation.ts';
import {validateGraphStatus,validateGraphResult,assertGraphBinding} from '../src/lib/graph-validation.ts';
import {proxyGraph} from '../src/lib/graph-backend.ts';
// Exact PostgreSQL-backed synthetic service export, with an isolated graph provider double.
// This proves HTTP/record contract parity, not actual Neo4j execution or UI behavior.
const w=JSON.parse(readFileSync(new URL('./fixtures/graph-wire/documented-subset-double.json',import.meta.url),'utf8'));
test('exact service subset status/result satisfy strict web scope, canonical IDs, reviews and immutable provenance',()=>{
 const view=validateRegistryView(w.view),a=view.selected_assessment!,d=validateSnapshotDetail(w.snapshot_detail);const s=validateGraphStatus(w.status),r=validateGraphResult(w.result);assert.deepEqual(s,w.status);assert.deepEqual(r,w.result);assertGraphBinding(s,a,d);assertGraphBinding(r,a,d);assert.equal(r.nodes.length,2);assert.equal(r.edges.length,1);assert.equal(r.edges[0].relation,'subset');assert.ok(!r.records.some(z=>z.status==='proposed'));assert.ok(!r.edges.some(e=>e.relation==='explicitly_disjoint'));assert.equal(r.safe_to_sum,false);
 for(const patch of [{edges:r.edges.map(e=>({...e,id:r.id}))},{edges:r.edges.map(e=>({...e,source:e.target,target:e.source}))},{edges:r.edges.map(e=>({...e,relation:'explicitly_disjoint'}))},{assertions:r.assertions.map(a=>({...a,statement:'Changed pinned source meaning'}))}])assert.throws(()=>assertGraphBinding(validateGraphResult({...r,...patch}),a,d));
});
test('exact service wire crosses the fixed web proxy for query/status/history without changing recorded historical state',async()=>{
 const transport:typeof fetch=async(input)=>{const url=new URL(input instanceof Request?input.url:String(input));return Response.json(url.pathname.includes('/registry/assessments/')?w.view.selected_assessment:url.pathname.includes('/registry/snapshots/')?w.snapshot_detail:url.pathname.includes('/graph/assessments/')?w.status:w.result);};
 const q={assessment_id:w.result.assessment_id,template:w.result.template,root_ids:w.result.root_ids,max_nodes:w.result.max_nodes};
 for(const [path,method,body,key] of [[`assessments/${q.assessment_id}`,'GET',undefined,undefined],[`results/${w.result.id}`,'GET',undefined,undefined],['query','POST',q,w.result.id]] as const){const response=await proxyGraph(path,method,body,transport,key);assert.equal(response.status,200);assert.deepEqual(await response.json(),method==='GET'&&path.startsWith('assessments/')?w.status:w.result);}
});
