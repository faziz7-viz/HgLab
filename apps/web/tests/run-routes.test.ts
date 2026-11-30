import test from 'node:test';import assert from 'node:assert/strict';
import {id,run,envelope,input,event} from './run-fixtures.ts';
const r=await import('../src/app/api/runs/[[...path]]/route.ts').catch(()=>({})) as Record<string,any>;
test('mounted run route dispatches only fixed run reads, admissions, mutations and SSE',async()=>{
 assert.equal(typeof r.POST,'function');assert.equal(typeof r.GET,'function');const before=globalThis.fetch;
 try{
  globalThis.fetch=async(url:any)=>Response.json(String(url).endsWith('/runs')?envelope:run,{status:String(url).endsWith('/runs')?202:200});
  const context=(path?:string[])=>({params:Promise.resolve({path})});
  assert.equal((await r.GET(new Request(`http://localhost:3000/api/runs/${id}`),context([id]))).status,200);
  assert.equal((await r.POST(new Request('http://localhost:3000/api/runs',{method:'POST',headers:{host:'localhost:3000',origin:'http://localhost:3000','Content-Type':'application/json','Idempotency-Key':id},body:JSON.stringify(input)}),context())).status,202);
  assert.equal((await r.GET(new Request(`http://localhost:3000/api/runs/${id}?workspace_id=x`),context([id]))).status,422);
  globalThis.fetch=async()=>new Response(`id: 1\nevent: stage_started\ndata: ${JSON.stringify(event)}\n\n`,{headers:{'Content-Type':'text/event-stream'}});
  const response=await r.GET(new Request(`http://localhost:3000/api/runs/${id}/events?after=0`),context([id,'events']));assert.equal(response.status,200);assert.match(await response.text(),/id: 1/);
 }finally{globalThis.fetch=before;}
});
