import test from 'node:test';
import assert from 'node:assert/strict';
const m=await import('../src/lib/brief-validation.ts').catch(()=>({})) as Record<string,any>;
const id='00000000-0000-4000-8000-000000000001',claim='00000000-0000-4000-8000-000000000002';
const create=()=>({run_id:id,claims:[{claim_id:claim,text:'An explicitly synthetic contract test statement.'}],notes:'',acknowledge_partial:false});

test('brief mutation inputs reject changed scope, invalid identity, duplicate claims and unbounded prose',()=>{
 assert.equal(typeof m.validateBriefInput,'function');
 assert.deepEqual(m.validateBriefInput('create',create()),create());
 const bad=[{...create(),workspace_id:id},{...create(),run_id:id.replace('000000000001','ABCDEFABCDEF')},{...create(),acknowledge_partial:1},{...create(),claims:[...create().claims,...create().claims]},{...create(),claims:[{claim_id:claim,text:'   '}]},{...create(),claims:[{claim_id:claim,text:'x'.repeat(2001)}]},{...create(),notes:'x'.repeat(4001)},{...create(),notes:'\u202ehidden'},{...create(),notes:'sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'}];
 for(const v of bad)assert.throws(()=>m.validateBriefInput('create',v));
 assert.deepEqual(m.validateBriefInput('edit',{expected_revision_id:id,claims:[],notes:'Draft without selected claims'}),{expected_revision_id:id,claims:[],notes:'Draft without selected claims'});
 assert.throws(()=>m.validateBriefInput('verify',{expected_revision_id:id,passed:true}));
 assert.throws(()=>m.validateBriefInput('review',{expected_revision_id:id,verification_id:claim,attest_human:1,reason:'A reason'}));
 assert.throws(()=>m.validateBriefInput('review',{expected_revision_id:id,verification_id:claim,attest_human:true,reason:' '}));
 assert.throws(()=>m.validateBriefInput('export',{expected_revision_id:id,format:'pdf',mode:'verified'}));
});

test('export download checks exact bytes, generated filename, requested format and the saved revision',async()=>{
 assert.equal(typeof m.validateExport,'function');assert.equal(typeof m.assertExportBytes,'function');
 const text=`# Human Genetics Evidence Lab\n\n**DRAFT — NOT VERIFIED**\n\nBrief ${claim} · revision 1 · 00000000-0000-4000-8000-000000000003\nRun 00000000-0000-4000-8000-000000000004\nContent SHA256 ${'a'.repeat(64)}\n\nSynthetic unit artifact only.\n`,bytes=new TextEncoder().encode(text);
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
 const value={schema_version:'m12-export-v1',id,brief_id:claim,revision_id:'00000000-0000-4000-8000-000000000003',revision:1,run_id:'00000000-0000-4000-8000-000000000004',created_at:'2026-11-04T12:00:00Z',format:'markdown',mode:'draft',availability:'available',unavailable_reason:null,filename:`brief-${claim}-r1-${id}.md`,media_type:'text/markdown; charset=utf-8',content_sha256:hash,markdown_sha256:hash,manifest_sha256:'a'.repeat(64),content_bytes:bytes.length,content:text};
 const checked=m.validateExport(value,{briefId:claim,revisionId:value.revision_id,runId:value.run_id,format:'markdown',mode:'draft'});await m.assertExportBytes(checked);
 for(const bad of [{...value,filename:'../../secret.md'},{...value,filename:`brief-${id}-r1-${id}.md`},{...value,media_type:'text/html'},{...value,availability:'source_unavailable'},{...value,content_bytes:1},{...value,content:text+'altered'}])await assert.rejects(async()=>{await m.assertExportBytes(m.validateExport(bad));});
 assert.throws(()=>m.validateExport(value,{revisionId:id}));
 const unavailable={...value,availability:'source_unavailable',unavailable_reason:'SOURCE_UNAVAILABLE',content:null};
 assert.equal(m.validateExport(unavailable).content,null);await assert.rejects(()=>m.assertExportBytes(unavailable));
});

import {fresh} from './brief-fixtures.ts';
test('actual backend service fixtures pass brief and artifact boundaries without inventing public fields',async()=>{
 const f=fresh();assert.equal(f.fixture_metadata.synthetic,true);assert.equal(f.fixture_metadata.live_evidence,false);
 for(const key of ['created','verified','edited','failed_verification'])m.validateBriefMutation(f[key]);
 for(const key of ['historical','unavailable'])m.validateBrief(f[key]);
 for(const key of ['verified_markdown','verified_json','draft_markdown','draft_json'])await m.assertExportBytes(m.validateExportMutation(f[key]).export);
 m.validateExport(f.unavailable_export);
 assert.equal(f.verified_markdown.export.markdown_sha256,f.verified_json.export.markdown_sha256);
});
test('saved brief presentation retains confirmed variant and study type filters',()=>{
 const brief=fresh().verified.brief;
 brief.presentation.filters.variant_ids=['rs72613567'];
 brief.presentation.filters.study_types=['cohort'];
 const checked=m.validateBrief(brief);
 assert.deepEqual(checked.presentation.filters.variant_ids,['rs72613567']);
 assert.deepEqual(checked.presentation.filters.study_types,['cohort']);
 brief.presentation.filters.study_types=['hidden\u200b'];
 assert.throws(()=>m.validateBrief(brief));
});
test('verified briefs retain semantically checked answer wording while legacy, mismatched and unknown policies reject paraphrases',()=>{
 const brief=fresh().verified.brief,wording='The paper describes an illustrative finding.';
 brief.content.claims[0].text=wording;brief.available_claims[0].text=wording;
 brief.provenance.configuration.evidence_checker_version='m08-v5';
 brief.presentation.citations[0].checker_version='m08-v5';
 assert.doesNotThrow(()=>m.validateBrief(brief));
 for(const [configured,cited] of [['m08-v4','m08-v4'],['m08-v4','m08-v5'],['m08-v5','m08-v4'],['m08-v99','m08-v99']]){
  const changed=structuredClone(brief);changed.provenance.configuration.evidence_checker_version=configured;changed.presentation.citations[0].checker_version=cited;assert.throws(()=>m.validateBrief(changed));
 }
 const unsupported=structuredClone(brief);unsupported.presentation.citations[0].support_check='unknown';assert.throws(()=>m.validateBrief(unsupported));
 const unknownExact=fresh().verified.brief;unknownExact.provenance.configuration.evidence_checker_version='m08-v99';unknownExact.presentation.citations[0].checker_version='m08-v99';assert.throws(()=>m.validateBrief(unknownExact));
});
test('claim selection cannot detach verification, references, counts or revision history from its saved basis',()=>{
 const mutate=[
  (b:any)=>{b.verification.revision_id=b.id;},(b:any)=>{b.verification.content_hash='f'.repeat(64);},
  (b:any)=>{b.content.claims[0].text='Three independent studies established a treatment effect.';},
  (b:any)=>{b.content.notes='Unverified extra conclusion';},(b:any)=>{b.presentation.citations[0].metadata_revision_id=b.id;},
  (b:any)=>{b.presentation.citations[0].source_end++;},(b:any)=>{b.presentation.references[0].canonical_url='javascript:alert(1)';},
  (b:any)=>{b.presentation.count_summaries[0].value++;},(b:any)=>{b.presentation.count_summaries[0].document_ids=[b.id];},
  (b:any)=>{b.presentation.count_summaries.find((s:any)=>s.unit==='independent_studies').value=1;},
  (b:any)=>{b.history[0].parent_revision_id=b.id;},(b:any)=>{b.presentation.sections.reverse();},
 ];
 for(const tamper of mutate){const b=fresh().verified.brief;tamper(b);assert.throws(()=>m.validateBrief(b));}
 const removed=fresh().unavailable;removed.presentation=fresh().verified.brief.presentation;assert.throws(()=>m.validateBrief(removed));
});

test('unselected original claims remain available without entering selected provenance or evidence counts',()=>{
 const b=fresh().verified.brief,other={...b.available_claims[0],claim_id:'00000000-0000-4000-8000-000000000777',text:'Another synthetic service-contract choice.'};
 b.available_claims.push(other);assert.equal(m.validateBrief(b).available_claims.length,2);
 const bad=fresh().verified.brief;bad.presentation.selected_evidence_count=0;assert.throws(()=>m.validateBrief(bad));
});

test('a checksum-valid JSON file cannot swap its internal brief, mode, source bindings or verification',async()=>{
 const mutations=[(m:any)=>{m.brief.id=m.export.id;},(m:any)=>{m.provenance.run_id=m.export.id;},(m:any)=>{m.export.mode='draft';},(m:any)=>{m.verification.revision_id=m.export.id;},(m:any)=>{m.presentation.citations[0].metadata_revision_id=m.export.id;},(m:any)=>{m.presentation.count_summaries[0].document_ids=[m.export.id];},(m:any)=>{m.presentation.citations[0].rationale='Unchecked model text';},(m:any)=>{m.content.notes='Unchecked added conclusion';},(m:any)=>{m.presentation.graph.independent_studies=3;},(m:any)=>{m.markdown_sha256='f'.repeat(64);}];
 for(const tamper of mutations){const e=fresh().verified_json.export,manifest=JSON.parse(e.content);tamper(manifest);e.content=JSON.stringify(manifest);e.content_bytes=new TextEncoder().encode(e.content).length;e.content_sha256=e.manifest_sha256=await m.sha256(e.content);await assert.rejects(()=>m.assertExportBytes(m.validateExport(e)));}
});

test('checksum-valid Markdown must retain the requested mode and exact saved brief/run header',async()=>{
 for(const tamper of [(s:string)=>s.replace('**VERIFIED — MACHINE CHECKS PASSED**','**DRAFT — NOT VERIFIED**'),(s:string)=>s.replace(/^Brief .*$/m,'Brief substituted'),(s:string)=>s.replace(/^Run .*$/m,'Run substituted')]){
  const e=fresh().verified_markdown.export;e.content=tamper(e.content);e.content_bytes=new TextEncoder().encode(e.content).length;e.content_sha256=e.markdown_sha256=await m.sha256(e.content);await assert.rejects(()=>m.assertExportBytes(m.validateExport(e)));
 }
});

test('service resolution receipts bind the current Unicode browser body hash and exclude scientific content',async()=>{
 const f=fresh();assert.ok(f.resolution_requests);const canonical=(v:any):string=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
 for(const name of ['committed_create','committed_edit','retired_create','retired_edit']){const {key,body}=f.resolution_requests[name];m.validateResolution(f.resolutions[name],{...body,key});}
 assert.equal(await m.sha256(canonical(f.requests.create)),f.resolution_requests.committed_create.body.body_sha256);assert.equal(await m.sha256(canonical(f.requests.edit)),f.resolution_requests.committed_edit.body.body_sha256);
 for(const tamper of [(r:any)=>{r.receipt.revision=2;},(r:any)=>{r.receipt.verification_id=r.key;},(r:any)=>{r.notes='Withdrawn scientific text';},(r:any)=>{r.status='retired';}]){const value=structuredClone(f.resolutions.committed_create),request=f.resolution_requests.committed_create;tamper(value);assert.throws(()=>m.validateResolution(value,{...request.body,key:request.key}));}
});
