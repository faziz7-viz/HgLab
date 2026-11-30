import assert from 'node:assert/strict';
import test from 'node:test';
import {snapshot as denseBase,hash} from './retrieval-fixtures.ts';
import {snapshot as hybridBase} from './hybrid-fixtures.ts';
import type {DocumentDetail} from '../src/lib/ingestion.ts';
const module=await import('../src/lib/library-corpus.ts').catch(()=>({})) as Record<string,any>;
const identity=(n:number)=>`${n.toString(16).padStart(8,'0')}-4e4a-4e88-b979-a5213d03b583`;
function document(n:number,state:DocumentDetail['document']['state']='parsed'):DocumentDetail {
 const id=identity(n),version=identity(n+100),revision=identity(n+200);
 const metadata={title:`Source ${n}`,authors:[],publication_year:2024,doi:null,pmid:null,pmcid:null,canonical_url:null,source_type:'primary_research' as const,publication_status:'not_checked' as const,status_checked_at:null,status_check_note:null};
 const rights={license_label:'CC BY',license_url:null,evidence_url:'https://example.org/rights',statement:'Fixture',reuse_permitted:true};
 return {document:{id,workspace_id:identity(999),metadata:{...metadata,human_status:null,target_ids:[],phenotype_ids:[],ancestries:[],variant_ids:[],study_types:[]},identity_status:'verified',state,warnings:[],created_at:denseBase.created_at,indexing_status:'not_started',last_indexed_version_id:null,latest_version_id:state==='parsed'?version:null,latest_version_access_level:state==='parsed'?'full_text':null,latest_job_id:null,metadata_revision_id:revision},versions:state==='parsed'?[{id:version,workspace_id:identity(999),document_id:id,metadata,metadata_provenance:{submitted:metadata,extracted:metadata,conflicts:[],rights:null},content_hash:hash,artifact_uri:`sha256:${hash}`,acquired_at:denseBase.created_at,source_url:'https://example.org/paper',access_level:'full_text',rights,rights_status:'recorded',parser_version:'m04-parser-v1',parse_status:'parsed',warnings:[],supplements:[],metadata_revision_id:revision,parsed_artifact_hash:hash,raw_text_hash:hash}]:[]};
}
function setFor(d:DocumentDetail){return {id:identity(Number.parseInt(d.document.id.slice(0,8),16)+300),workspace_id:d.document.workspace_id,document_id:d.document.id,document_version_id:d.document.latest_version_id,parsed_artifact_hash:hash,config:{max_tokens:500,overlap_tokens:75,tokenizer:'cl100k_base',tokenizer_version:'0.14.0',splitter_version:'m04-recursive-v1',boundary_policy:'paragraph-sentence-word-character-v1',context_policy:'title-section-v1',table_policy:'header-row-groups-v1'},config_hash:hash,parser_version:'m04-parser-v1',created_at:denseBase.created_at,chunk_count:2,total_text_tokens:12,total_embedding_input_tokens:20,total_overlap_tokens:2,exclusions:[],warnings:[],coverage:'full_text',indexing_status:'not_started'};}
function memberFor(d:DocumentDetail){return {document_id:d.document.id,version_id:d.document.latest_version_id,metadata_revision_id:d.document.metadata_revision_id,title:d.document.metadata.title,coverage:'full_text',chunk_set_id:setFor(d).id,chunk_count:2};}
function fixture(){
 assert.equal(typeof module.createLibraryCorpus,'function');
 const f={documents:[document(1),document(2),document(3,'received'),document(4,'received')],history:true,denseReady:true,hybridReady:true,missingDetail:'',buildFailure:'',tamperDense:false,tamperHybrid:false,pageSize:2,chunkCount:2,tokens:20};
 let state:any;const calls:{path:string;init?:RequestInit}[]=[];
 const dense=()=>({...denseBase,id:identity(900),status:f.denseReady?'dense_ready':'indexing',members:f.documents.filter(d=>d.document.state==='parsed').map(memberFor),chunk_count:2*f.documents.filter(d=>d.document.state==='parsed').length});
 const hybrid=()=>({...hybridBase,id:identity(901),dense_snapshot_id:identity(900),status:f.hybridReady?'ready':'indexing',members:dense().members,chunk_count:dense().chunk_count});
 const request=async(path:string,init?:RequestInit):Promise<any>=>{
  calls.push({path,init});const url=new URL(path,'http://localhost');
  if(url.pathname==='/api/documents'){
   const cursor=url.searchParams.get('cursor'),start=cursor?f.documents.findIndex(d=>d.document.id===cursor)+1:0,items=f.documents.slice(start,start+f.pageSize).map(d=>d.document);
   return {items,next_cursor:start+items.length<f.documents.length?items.at(-1)!.id:null};
  }
  const match=/^\/api\/documents\/([^/]+)(\/chunk-sets)?$/.exec(url.pathname);
  if(match){const d=f.documents.find(d=>d.document.id===match[1]);if(!d||f.missingDetail===match[1])throw Error('Document detail unavailable');if(!match[2])return d;
   if(init?.method==='POST'){if(f.buildFailure===match[1])throw Error('Chunk build unavailable');assert.deepEqual(JSON.parse(String(init.body)),{version_id:d.document.latest_version_id,config:{max_tokens:500,overlap_tokens:75}});return {chunk_set:{...setFor(d),chunk_count:f.chunkCount,total_embedding_input_tokens:f.tokens},reused:true};}
   return {items:[setFor(d)],next_cursor:null};
  }
  if(path==='/api/corpus-snapshots')return init?.method==='POST'?{snapshot:f.tamperDense?{...dense(),members:dense().members.slice(0,1),chunk_count:2}:dense(),reused:true,status_url:`/api/v1/corpus-snapshots/${identity(900)}`}:{items:f.history?[dense()]:[],next_cursor:null};
  if(path===`/api/corpus-snapshots/${identity(900)}`)return dense();
  if(path==='/api/hybrid/snapshots')return init?.method==='POST'?{snapshot:f.tamperHybrid?{...hybrid(),members:hybrid().members.slice(0,1),chunk_count:2}:hybrid(),reused:true,status_url:`/api/v1/hybrid/snapshots/${identity(901)}`}:{items:f.history?[hybrid()]:[],next_cursor:null};
  if(path===`/api/hybrid/snapshots/${identity(901)}`)return hybrid();
  throw Error(`Unexpected request ${path}`);
 };
 const controller=module.createLibraryCorpus({request,onChange:(value:any)=>state=value});
 return {f,calls,controller,request,dense,hybrid,get state(){return state;}};
}
test('all source inventory reads every page and includes both current parsed versions with visible received exclusions',async()=>{
 const t=fixture();await t.controller.load();assert.equal(t.state.error,'');assert.deepEqual(t.state.sources.map((s:any)=>s.document_id),[identity(1),identity(2)]);assert.deepEqual(t.state.excluded.map((s:any)=>s.id),[identity(3),identity(4)]);assert.equal(t.state.snapshot?.members.length,2);assert.ok(t.calls.every(c=>c.init?.method!=='POST'));t.controller.dispose();
});
test('one failed parsed detail blocks the complete corpus instead of making a one-document ready scope',async()=>{
 const t=fixture();t.f.missingDetail=identity(2);await t.controller.load();assert.equal(t.state.snapshot,null);assert.match(t.state.error,/detail|source/i);await t.controller.prepare();assert.ok(!t.calls.some(c=>c.init?.method==='POST'));t.controller.dispose();
});
test('preparation builds every current source then advances exact dense and hybrid snapshots without paid retries',async()=>{
 const t=fixture();t.f.history=false;t.f.denseReady=false;t.f.hybridReady=false;await t.controller.load();await t.controller.prepare();assert.equal(t.state.denseSnapshot?.status,'indexing');assert.equal(t.state.snapshot,null);
 const posts=t.calls.filter(c=>c.init?.method==='POST');assert.deepEqual(posts.map(c=>c.path),[`/api/documents/${identity(1)}/chunk-sets`,`/api/documents/${identity(2)}/chunk-sets`,'/api/corpus-snapshots']);assert.deepEqual(JSON.parse(String(posts[2].init?.body)),{chunk_set_ids:[identity(301),identity(302)]});
 t.f.denseReady=true;await t.controller.refresh();assert.equal(t.state.snapshot?.status,'indexing');t.f.hybridReady=true;await t.controller.refresh();assert.equal(t.state.snapshot?.status,'ready');assert.equal((await t.controller.revalidate())?.members.length,2);assert.ok(!t.calls.some(c=>c.path.endsWith('/retry')));t.controller.dispose();
});
test('a failed source build never submits a partial dense snapshot',async()=>{
 const t=fixture();t.f.history=false;t.f.buildFailure=identity(2);await t.controller.load();await t.controller.prepare();assert.equal(t.state.snapshot,null);assert.match(t.state.error,/build/i);assert.ok(!t.calls.some(c=>c.path==='/api/corpus-snapshots'&&c.init?.method==='POST'));t.controller.dispose();
});
test('omitted dense or hybrid members cannot enable an all-sources review',async()=>{
 for(const field of ['tamperDense','tamperHybrid'] as const){const t=fixture();t.f.history=false;t.f[field]=true;await t.controller.load();await t.controller.prepare();await t.controller.refresh();assert.equal(t.state.snapshot,null);assert.ok(t.state.error);t.controller.dispose();}
});
test('new parsed documents and changed current versions or metadata invalidate a ready frozen scope',async()=>{
 for(const edit of [(t:ReturnType<typeof fixture>)=>t.f.documents.push(document(5)),(t:ReturnType<typeof fixture>)=>{t.f.documents[0].document.latest_version_id=identity(500);t.f.documents[0].versions[0].id=identity(500);},(t:ReturnType<typeof fixture>)=>{t.f.documents[0].document.metadata_revision_id=identity(501); }]){
  const t=fixture();await t.controller.load();assert.equal(t.state.snapshot?.status,'ready');edit(t);assert.equal(await t.controller.revalidate(),null);assert.equal(t.state.snapshot,null);assert.match(t.state.notice+t.state.error,/chang|prepar|refresh/i);t.controller.dispose();
 }
});
test('directly verified frozen selections remain usable outside the latest twenty history records',async()=>{
 const t=fixture();await t.controller.load();t.f.history=false;await t.controller.load();assert.equal(t.state.snapshot?.status,'ready');assert.equal((await t.controller.revalidate())?.id,identity(901));t.controller.dispose();
});
test('rights exclusions are visible and a metadata-only current version cannot enter the corpus',async()=>{
 const t=fixture();t.f.documents[0].versions[0].rights.reuse_permitted=false;t.f.documents[1].versions[0].access_level='metadata_only';t.f.documents[1].document.latest_version_access_level='metadata_only';await t.controller.load();assert.deepEqual(t.state.sources,[]);assert.equal(t.state.excluded.length,4);assert.match(t.state.excluded.map((e:any)=>e.reason).join(' '),/rights/i);assert.equal(t.state.snapshot,null);t.controller.dispose();
});
test('complete corpus limits block rather than truncate documents chunks or tokens',async()=>{
 for(const mode of ['documents','chunks','tokens']){const t=fixture();t.f.history=false;if(mode==='documents')t.f.documents=Array.from({length:21},(_,i)=>document(i+1));if(mode==='chunks')t.f.chunkCount=3000;if(mode==='tokens')t.f.tokens=300000;await t.controller.load();await t.controller.prepare();assert.equal(t.state.snapshot,null);assert.match(t.state.error,/20|5,000|500,000|limit/i);assert.ok(!t.calls.some(c=>c.path==='/api/corpus-snapshots'&&c.init?.method==='POST'));t.controller.dispose();}
});
test('disposal ignores a late inventory response even if the transport ignores abort',async()=>{
 assert.equal(typeof module.createLibraryCorpus,'function');let release!:(value:unknown)=>void;const response=new Promise(resolve=>release=resolve),states:any[]=[],signals:AbortSignal[]=[];
 const c=module.createLibraryCorpus({request:async(_p:string,init:RequestInit)=>{signals.push(init.signal!);return response;},onChange:(state:any)=>states.push(state)});const loading=c.load();c.dispose();const length=states.length;release({items:[],next_cursor:null});await loading;assert.equal(states.length,length);assert.ok(signals[0].aborted);
});
test('a timed out inventory response cannot publish a ready source scope when transport ignores its deadline',async()=>{
 const t=fixture(),timeout=AbortSignal.timeout;
 AbortSignal.timeout=()=>AbortSignal.abort(new DOMException('Fixture timeout','TimeoutError'));
 try{await t.controller.load();assert.equal(t.state.snapshot,null);assert.ok(t.state.error);assert.equal(t.calls.length,0);}finally{AbortSignal.timeout=timeout;t.controller.dispose();}
});
test('empty or duplicate source identities never satisfy the full frozen member boundary',()=>{
 const t=fixture(),sources=t.f.documents.slice(0,2).map(d=>{const {chunk_set_id,chunk_count,...s}=memberFor(d);return s;});
 assert.equal(module.corpusMatches(t.hybrid(),sources),true);
 assert.equal(module.corpusMatches(t.hybrid(),sources.slice(0,1)),false);
 assert.equal(module.corpusMatches(t.hybrid(),[sources[0],sources[0]]),false);
 assert.equal(module.corpusMatches({...t.hybrid(),members:[t.hybrid().members[0],t.hybrid().members[0]]},sources),false);
 assert.equal(module.corpusMatches({...t.hybrid(),members:[]},[]),false);t.controller.dispose();
});
test('a newer read cancels unfinished preparation and a late build cannot publish or submit a snapshot',async()=>{
 const t=fixture();t.f.history=false;let release!:(value:any)=>void,started!:(value?:unknown)=>void;
 const waiting=new Promise(resolve=>started=resolve),late=new Promise(resolve=>release=resolve);let state:any;
 const c=module.createLibraryCorpus({onChange:(s:any)=>state=s,request:async(path:string,init?:RequestInit)=>{if(path.endsWith('/chunk-sets')&&init?.method==='POST'){started();return late;}return t.request(path,init);}});
 await c.load();const preparing=c.prepare();await waiting;await c.load();release({chunk_set:setFor(t.f.documents[0]),reused:true});await preparing;assert.equal(state.preparing,false);assert.equal(state.snapshot,null);assert.ok(!t.calls.some(call=>call.path==='/api/corpus-snapshots'&&call.init?.method==='POST'));c.dispose();t.controller.dispose();
});
