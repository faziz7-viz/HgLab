import './ui-loader.ts';
import test from 'node:test';import assert from 'node:assert/strict';
import {createElement} from 'react';import {renderToStaticMarkup} from 'react-dom/server';
import {fresh} from './brief-fixtures.ts';
const ui=await import('../src/components/brief-workspace.tsx').catch(()=>({})) as Record<string,any>;
const render=(component:any,props:any)=>renderToStaticMarkup(createElement(component,props));
test('brief renders all eight server sections and exact references without treating markup as executable',()=>{
 assert.equal(typeof ui.BriefDocument,'function');const b=fresh().verified.brief;
 b.presentation.sections[0].paragraphs.push('<script>unsafe()</script>');
 const html=render(ui.BriefDocument,{view:b,dirty:false,onInspect(){}});
 assert.equal((html.match(/data-brief-section=/g)??[]).length,8);assert.match(html,/Verified · machine checks/);assert.match(html,/cited documents/);assert.match(html,/selected evidence items/);assert.match(html,new RegExp(b.presentation.references[0].version_id));assert.match(html,/Inspect exact citation/);assert.ok(html.includes('&lt;script&gt;unsafe()&lt;/script&gt;'));assert.ok(!html.includes('<script>unsafe()'));
 const dirty=render(ui.BriefDocument,{view:b,dirty:true,onInspect(){}});assert.match(dirty,/Draft · unsaved edits/);assert.ok(!dirty.includes('Verified · machine checks'));
 const gone=render(ui.BriefDocument,{view:fresh().unavailable,dirty:false,onInspect(){}});assert.match(gone,/Source unavailable/);assert.ok(!gone.includes(b.content.claims[0].text));assert.ok(!gone.includes('Inspect exact citation'));
});
test('dirty and historical revisions cannot verify, attest or export as the current saved brief',()=>{
 assert.equal(typeof ui.BriefActionControls,'function');
 const props={view:fresh().verified.brief,dirty:false,busy:false,pending:false,onSave(){},onVerify(){},onExport(){}};
 const ready=render(ui.BriefActionControls,props);assert.match(ready,/Export verified Markdown/);
 for(const changed of [{dirty:true},{view:fresh().historical},{view:fresh().created.brief},{pending:true}]){
  const html=render(ui.BriefActionControls,{...props,...changed});assert.match(html,/<button[^>]*disabled=""[^>]*>Export verified Markdown/);
 }
 const dirty=render(ui.BriefActionControls,{...props,dirty:true});assert.match(dirty,/<button[^>]*disabled=""[^>]*>Reverify saved revision/);assert.match(dirty,/<button[^>]*disabled=""[^>]*>Export draft Markdown/);
});
test('real evidence links create a brief for its exact run including an explicitly insufficient draft',async()=>{
 const module=await import('../src/components/run-workspace.tsx'),fixtures=await import('./run-fixtures.ts');
 const ready=render(module.RunEvidencePublication,{evidence:fixtures.evidence,overlap:fixtures.overlap,onUnavailable(){}});assert.ok(ready.includes(`/brief?run=${fixtures.evidence.run_id}`));assert.match(ready,/Create a brief/);
 const empty={...fixtures.evidence,availability:'empty',draft:null,assessment:null};const html=render(module.RunEvidencePublication,{evidence:empty,overlap:fixtures.overlap,onUnavailable(){}});assert.ok(html.includes(`/brief?run=${empty.run_id}`));assert.match(html,/no-answer draft/);
 const gone=render(module.RunEvidencePublication,{evidence:{...empty,availability:'unavailable'},overlap:fixtures.overlap,onUnavailable(){}});assert.ok(!gone.includes('/brief?run='));
});

test('automatic navigation after create or recovery preserves unsaved edits until their revision is saved',()=>{
 assert.equal(typeof ui.briefNavigationTarget,'function');const f=fresh();
 for(const view of [f.created.brief,f.verified.brief,f.historical])assert.equal(ui.briefNavigationTarget(undefined,view,true),null);
 assert.equal(ui.briefNavigationTarget(undefined,f.created.brief,false),`/brief?brief=${f.created.brief.id}`);
 assert.equal(ui.briefNavigationTarget(undefined,f.historical,false),`/brief?brief=${f.historical.id}&revision=${f.historical.revision_id}`);
 assert.equal(ui.briefNavigationTarget(f.created.brief.id,f.created.brief,false),null);
 assert.equal(ui.briefNavigationTarget(undefined,null,false),null);
});

test('saved brief renders external context independently of its eight sections and paper counts',async()=>{
 const {partial}=await import('./m15-fixtures.ts');
 const b=fresh().verified.brief,context={...partial,run_id:b.run_id};
 const paper=render(ui.BriefDocument,{view:b,dirty:false,onInspect(){}});
 const html=render(ui.BriefDocument,{view:{...b,external_context:context},dirty:false,onInspect(){}});
 assert.equal((html.match(/data-brief-section=/g)??[]).length,8);
 const counts=(text:string)=>text.match(/\d+ cited documents · \d+ selected evidence items/);
 assert.equal(counts(html)?.[0],counts(paper)?.[0]);
 assert.match(html,/Open Targets/);
 assert.match(html,/Partial coverage/);
});
