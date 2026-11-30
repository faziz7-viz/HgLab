import assert from "node:assert/strict";
import test from "node:test";

const path="../src/lib/source-library.ts";
const library=await import(path).catch(()=>({})) as Record<string,any>;

test("Library pagination retains exact filter scope and ignores an old page resolving after a filter change",async()=>{
  assert.equal(typeof library.createSourceLibrary,"function");
  const requests: {path:string;signal:AbortSignal;finish:(value:unknown)=>void}[]=[];
  let state:any;
  const list=library.createSourceLibrary({onChange:(value:unknown)=>{state=value;},delay:0,request:(path:string,init:RequestInit)=>new Promise(finish=>requests.push({path,signal:init.signal!,finish}))});
  const first=list.setFilters({q:" gene ",status:"parsed",publication_year:"2024",source_type:"review",human_status:"unknown"});
  await first;
  assert.equal(requests[0].path,"/api/documents?limit=20&q=gene&status=parsed&publication_year=2024&source_type=review&human_status=unknown");
  requests[0].finish({items:[{id:"first"}],next_cursor:"old-cursor"});
  await new Promise(resolve=>setImmediate(resolve));
  const oldPage=list.more();
  assert.equal(requests[1].path,`${requests[0].path}&cursor=old-cursor`);
  await list.setFilters({human_status:"human"});
  assert.equal(requests[1].signal.aborted,true);
  assert.deepEqual(state.items,[]);
  assert.equal(state.cursor,null);
  requests[2].finish({items:[{id:"current"}],next_cursor:null});
  await new Promise(resolve=>setImmediate(resolve));
  requests[1].finish({items:[{id:"stale"}],next_cursor:"stale-cursor"});
  await oldPage;
  assert.deepEqual(state.items,[{id:"current"}]);
  assert.equal(state.cursor,null);
  assert.equal(state.loading,false);
  list.dispose();
});

test("Library rejects an invalid year before requesting source matches",async()=>{
  assert.equal(typeof library.createSourceLibrary,"function");
  let state:any,calls=0;
  const list=library.createSourceLibrary({onChange:(value:unknown)=>{state=value;},delay:0,request:async()=>{calls++;return {items:[],next_cursor:null};}});
  await list.setFilters({publication_year:"2024.5"});
  assert.equal(calls,0);
  assert.match(state.error,/whole publication year/);
  assert.equal(state.loading,false);
  list.dispose();
});

test("refreshing a still-matching source preserves loaded pages and stable row identities",async()=>{
  assert.equal(typeof library.createSourceLibrary,"function");
  const first={id:"first",state:"parsed",metadata:{publication_year:2024}};
  const selected={id:"next",state:"parsed",metadata:{publication_year:2024}};
  let state:any,calls=0;
  const list=library.createSourceLibrary({onChange:(value:unknown)=>{state=value;},delay:0,request:async()=>++calls===1
    ? {items:[first],next_cursor:"cursor1"}
    : {items:[selected],next_cursor:"cursor2"}});
  await list.setFilters({publication_year:"2024"});
  await list.more();
  list.updateDocument({...selected,indexing_status:"indexed"});
  assert.deepEqual(state.items,[first,{...selected,indexing_status:"indexed"}]);
  assert.equal(state.cursor,"cursor2");
  assert.equal(calls,2);
  list.dispose();
});

test("a list refresh predating a metadata correction cannot overwrite its new index state",async()=>{
  assert.equal(typeof library.createSourceLibrary,"function");
  const original={id:"selected",state:"parsed",indexing_status:"indexed",metadata:{}};
  let state:any;
  const requests:{finish:(value:unknown)=>void;signal:AbortSignal}[]=[];
  const list=library.createSourceLibrary({onChange:(value:unknown)=>{state=value;},delay:0,request:(_path:string,init:RequestInit)=>new Promise(finish=>requests.push({finish,signal:init.signal!}))});
  list.refresh();
  requests[0].finish({items:[original],next_cursor:"current"});
  await new Promise(resolve=>setImmediate(resolve));
  list.refresh();
  const corrected={...original,indexing_status:"sync_pending"};
  list.updateDocument(corrected);
  assert.equal(requests[1].signal.aborted,true);
  requests[1].finish({items:[original],next_cursor:"outdated"});
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(state.items,[corrected]);
  assert.equal(state.cursor,"current");
  assert.equal(state.loading,false);
  list.dispose();
});
