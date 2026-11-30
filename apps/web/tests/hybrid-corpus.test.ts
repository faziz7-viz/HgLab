import assert from 'node:assert/strict';
import test from 'node:test';
import {createHybridSearch} from '../src/lib/hybrid.ts';
import {id,other,options,question,result,snapshot} from './hybrid-fixtures.ts';

const parent=options.dense_snapshots[0];
function setup(){
 let state:any,revoked=false;
 const calls:string[]=[];
 const controller=createHybridSearch({onChange:s=>state=s,request:async(path)=>{
  calls.push(path);
  if(path==='/api/hybrid/options')return {...options,dense_snapshots:[]};
  if(path==='/api/hybrid/snapshots')return {items:[],next_cursor:null};
  if(path===`/api/corpus-snapshots/${other}`)return {...parent,status:revoked?'revoked':'dense_ready'};
  if(path===`/api/hybrid/snapshots/${id}`)return snapshot;
  if(path==='/api/hybrid/search')return result;
  throw Error('Unexpected request');
 }}) as ReturnType<typeof createHybridSearch>&{adoptSnapshot:(s:unknown,p:unknown)=>boolean;clearScope:()=>void};
 return {controller,calls,get state(){return state;},revoke:()=>{revoked=true;}};
}

test('a complete directly prepared corpus stays searchable outside capped history lists',async()=>{
 const s=setup();await s.controller.load();
 assert.equal(typeof s.controller.adoptSnapshot,'function');
 assert.equal(s.controller.adoptSnapshot(snapshot,parent),true);
 s.controller.setQuestion(question);await s.controller.search();
 assert.equal(s.state.result.id,result.id);
 await s.controller.load();
 assert.equal(s.state.snapshot.status,'ready');
 assert.equal(s.state.result.id,result.id);
 assert.ok(s.calls.includes(`/api/corpus-snapshots/${other}`));
 assert.ok(s.calls.includes(`/api/hybrid/snapshots/${id}`));
 s.controller.dispose();
});

test('corpus adoption rejects incomplete membership and mismatched parent identities',async()=>{
 for(const changed of [
  {...snapshot,dense_snapshot_id:id},
  {...snapshot,members:[{...snapshot.members[0],version_id:other}]},
  {...snapshot,config:{...snapshot.config,config_hash:'b'.repeat(64)}},
  {...snapshot,status:'indexing'},
 ]){
  const s=setup();await s.controller.load();
  assert.equal(typeof s.controller.adoptSnapshot,'function');
  assert.equal(s.controller.adoptSnapshot(changed,parent),false);
  assert.equal(s.state.snapshot,null);
  assert.ok(s.state.error);
  s.controller.dispose();
 }
});

test('a directly bound parent is rechecked and its revocation clears the answer context',async()=>{
 const s=setup();await s.controller.load();
 assert.equal(typeof s.controller.adoptSnapshot,'function');
 s.controller.adoptSnapshot(snapshot,parent);s.controller.setQuestion(question);
 await s.controller.search();s.revoke();await s.controller.refresh();
 assert.equal(s.state.result,null);
 assert.ok(s.state.snapshot===null||s.state.snapshot.status==='revoked');
 s.controller.dispose();
});

test('leaving all-source mode clears its selection and preserves the typed question',async()=>{
 const s=setup();await s.controller.load();
 assert.equal(typeof s.controller.adoptSnapshot,'function');
 s.controller.adoptSnapshot(snapshot,parent);s.controller.setQuestion(question);
 assert.equal(typeof s.controller.clearScope,'function');
 s.controller.clearScope();
 assert.equal(s.state.snapshot,null);
 assert.equal(s.state.denseSnapshotId,'');
 assert.equal(s.state.question,question);
 s.controller.dispose();
});
