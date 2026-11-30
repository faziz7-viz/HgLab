import assert from 'node:assert/strict';
import test from 'node:test';
import {snapshot,options} from './hybrid-fixtures.ts';
const module=await import('../src/lib/library-scope-actions.ts').catch(()=>({})) as Record<string,any>;
test('all-source admission uses the freshly checked complete snapshot',async()=>{
 assert.equal(typeof module.withCurrentCorpus,'function');
 const sent:string[]=[];
 const ok=await module.withCurrentCorpus({token:'original',currentToken:()=> 'original',revalidate:async()=>({snapshot,parent:options.dense_snapshots[0]}),adopt:()=>true,action:async(s:any)=>{sent.push(s.id);}});
 assert.equal(ok,true);assert.deepEqual(sent,[snapshot.id]);
});
test('changed questions, incomplete Library reads and rejected adoption never submit a review',async()=>{
 assert.equal(typeof module.withCurrentCorpus,'function');
 for(const kind of ['changed','incomplete','rejected']){
  const sent:string[]=[];
  await module.withCurrentCorpus({token:'original',currentToken:()=>kind==='changed'?'edited':'original',revalidate:async()=>kind==='incomplete'?null:({snapshot,parent:options.dense_snapshots[0]}),adopt:()=>kind!=='rejected',action:async(s:any)=>{sent.push(s.id);}});
  assert.deepEqual(sent,[]);
 }
});
