import test from 'node:test';import assert from 'node:assert/strict';
const m=await import('../src/lib/brief-backend.ts').catch(()=>({})) as Record<string,any>;
const id='00000000-0000-4000-8000-000000000001';
const body={run_id:id,claims:[],notes:'',acknowledge_partial:true};
function req(path='briefs',data:unknown=body,headers:Record<string,string>={}){return new Request(`http://localhost:3000/api/${path}`,{method:'POST',headers:{Host:'localhost:3000',Origin:'http://localhost:3000','Content-Type':'application/json','Idempotency-Key':id,...headers},body:JSON.stringify(data)});}
test('brief proxy rejects arbitrary routes, queries, origin and oversized bodies before backend access',async()=>{
 assert.equal(typeof m.handleBriefRequest,'function');let sent=0;const fetcher=async()=>{sent++;throw Error('must not reach backend');};
 for(const path of ['briefs/../secrets',`briefs/${id}/review`,`briefs/${id}?workspace_id=${id}`,`exports/${id}/more`,`briefs/${id}?revision=${id}&revision=${id}`])assert.equal((await m.handleBriefRequest(req(path),path,fetcher)).status,422);
 assert.equal((await m.handleBriefRequest(req('briefs',body,{Origin:'https://evil.test'}),'briefs',fetcher)).status,403);
 assert.equal((await m.handleBriefRequest(req('briefs',body,{'Content-Length':'40000'}),'briefs',fetcher)).status,413);
 assert.equal((await m.handleBriefRequest(req('briefs',{...body,notes:'x'.repeat(33000)}),'briefs',fetcher)).status,413);
 assert.equal((await m.handleBriefRequest(req('briefs',body,{'Idempotency-Key':''}),'briefs',fetcher)).status,422);
 assert.equal(sent,0);
});
test('brief proxy bounds streamed backend bytes and never echoes database text or secret error messages',async()=>{
 assert.equal(typeof m.handleBriefRequest,'function');
 const upstream=async(url:any,init:any)=>{assert.equal(String(url),'http://127.0.0.1:8000/api/v1/briefs');assert.equal(init.redirect,'error');assert.equal(init.headers['Idempotency-Key'],id);return Response.json({code:'DATABASE_UNAVAILABLE',message:'private DSN sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789',request_id:id,retryable:false},{status:503});};
 const e=await m.handleBriefRequest(req(),'briefs',upstream);assert.equal(e.status,503);const raw=await e.text();assert.ok(!raw.includes('private DSN'));assert.ok(!raw.includes('sk-proj-'));
 let cancelled=false;
 const tooLarge=()=>new Response(new ReadableStream({pull(c){c.enqueue(new Uint8Array(1000000));},cancel(){cancelled=true;}}),{status:200,headers:{'Content-Type':'application/json'}});
 assert.equal((await m.handleBriefRequest(new Request(`http://localhost:3000/api/briefs/${id}`),`briefs/${id}`,tooLarge)).status,502);assert.equal(cancelled,true);
 const redirect=async()=>new Response(null,{status:302,headers:{Location:'https://evil.test'}});assert.equal((await m.handleBriefRequest(req(),'briefs',redirect)).status,502);
});

import {fresh} from './brief-fixtures.ts';
test('actual service responses survive mounted-contract status parity and exact request bindings',async()=>{
 const f=fresh(),b=f.created.brief;
 const creation=new Request('http://localhost:3000/api/briefs',{method:'POST',headers:{Origin:'http://localhost:3000','Content-Type':'application/json','Idempotency-Key':id},body:JSON.stringify(f.requests.create)});
 assert.equal((await m.handleBriefRequest(creation,'briefs',async()=>Response.json(f.created,{status:201}))).status,201);
 const read=new Request(`http://localhost:3000/api/briefs/${b.id}?revision=${b.revision_id}`);
 assert.equal((await m.handleBriefRequest(read,`briefs/${b.id}?revision=${b.revision_id}`,async()=>Response.json(f.historical))).status,200);
 const replay={brief:f.historical,reused:true};
 const replayRequest=()=>new Request('http://localhost:3000/api/briefs',{method:'POST',headers:{Origin:'http://localhost:3000','Content-Type':'application/json','Idempotency-Key':id},body:JSON.stringify(f.requests.create)});
 assert.equal((await m.handleBriefRequest(replayRequest(),'briefs',async()=>Response.json(replay,{status:200}))).status,200);
 assert.equal((await m.handleBriefRequest(replayRequest(),'briefs',async()=>Response.json(replay,{status:201}))).status,502);
 const wrong=fresh().created;wrong.brief.content.claims[0].text='A different unverified response substituted for submitted content.';
 assert.equal((await m.handleBriefRequest(replayRequest(),'briefs',async()=>Response.json(wrong,{status:201}))).status,502);
 const exp=f.verified_json.export,path=`briefs/${b.id}/exports`,exportReq=()=>new Request(`http://localhost:3000/api/${path}`,{method:'POST',headers:{Origin:'http://localhost:3000','Content-Type':'application/json','Idempotency-Key':id},body:JSON.stringify({expected_revision_id:b.revision_id,format:'json',mode:'verified'})});
 assert.equal((await m.handleBriefRequest(exportReq(),path,async()=>Response.json(f.verified_json,{status:201}))).status,201);
 const wrongExport={...f.verified_json,export:{...exp,content:exp.content+' '}};assert.equal((await m.handleBriefRequest(exportReq(),path,async()=>Response.json(wrongExport,{status:201}))).status,502);
});

test('brief proxy enforces exact backend error status and rejects ambiguous duplicate JSON fields',async()=>{
 let sent=0;const duplicate=new Request('http://localhost:3000/api/briefs',{method:'POST',headers:{Origin:'http://localhost:3000','Content-Type':'application/json','Idempotency-Key':id},body:`{"run_id":"${id}","claims":[],"notes":"first","\\u006eotes":"second","acknowledge_partial":true}`});
 assert.equal((await m.handleBriefRequest(duplicate,'briefs',async()=>{sent++;return Response.json({});})).status,422);assert.equal(sent,0);
 for(const [code,status] of [['INVALID_REQUEST',422],['SOURCE_UNAVAILABLE',409],['INTERNAL_ERROR',503],['NOT_FOUND',404]] as const){
  const value={code,message:'Untrusted detail',request_id:id,retryable:false};
  assert.equal((await m.handleBriefRequest(req(),'briefs',async()=>Response.json(value,{status}))).status,status);
  assert.equal((await m.handleBriefRequest(req(),'briefs',async()=>Response.json(value,{status:status===422?409:422}))).status,502);
 }
});

test('saved-operation resolution is a fixed original-key route with no prose and exact Origin/header bindings',async()=>{
 let sent=0;const fetcher=async()=>{sent++;return Response.json({});},path=`brief-operations/${id}/resolve`,input={action:'create',run_id:id,brief_id:null,expected_revision_id:null,body_sha256:'a'.repeat(64)};
 assert.equal(m.briefRoute(path,'POST')?.kind,'resolution');
 for(const altered of [`${path}?other=1`,path.replace('/resolve','/retry'),path.replace(id,'not-a-key')])assert.equal(m.briefRoute(altered,'POST'),null);
 for(const value of [{...input,notes:'Research text must never enter this endpoint'},{...input,body_sha256:'bad'}])assert.equal((await m.handleBriefRequest(req(path,value),path,fetcher)).status,422);
 assert.equal((await m.handleBriefRequest(req(path,input,{'Idempotency-Key':'00000000-0000-4000-8000-000000000099'}),path,fetcher)).status,422);assert.equal(sent,0);
});

test('actual service operation receipts pass only their exact saved key/body and HTTP200 boundary',async()=>{
 const f=fresh();assert.ok(f.resolution_requests);
 for(const name of ['committed_create','committed_edit','retired_create','retired_edit']){
  const {key,body}=f.resolution_requests[name],value=f.resolutions[name],path=`brief-operations/${key}/resolve`,request=()=>req(path,body,{'Idempotency-Key':key});
  assert.equal((await m.handleBriefRequest(request(),path,async()=>Response.json(value))).status,200);
  assert.equal((await m.handleBriefRequest(request(),path,async()=>Response.json(value,{status:201}))).status,502);
  assert.equal((await m.handleBriefRequest(request(),path,async()=>Response.json({...value,body_sha256:'f'.repeat(64)}))).status,502);
 }
});
