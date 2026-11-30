import './ui-loader.ts';
import test from 'node:test';import assert from 'node:assert/strict';
import {createElement} from 'react';import {renderToStaticMarkup} from 'react-dom/server';
import {run,finalRun,event,evidence,overlap} from './run-fixtures.ts';
import {ambiguous,enrichedRun,partial,scope,unavailable} from './m15-fixtures.ts';
const ui=await import('../src/components/run-progress.tsx').catch(()=>({})) as Record<string,any>;
const admission=await import('../src/components/run-admission.tsx').catch(()=>({})) as Record<string,any>;
const render=(component:any,props:any)=>renderToStaticMarkup(createElement(component,props));
test('run progress renders eight distinct labeled states and keyboard controls without unverified claims',()=>{
 assert.equal(typeof ui.RunProgressView,'function');
 for(const status of ['queued','running','interrupted','completed','insufficient','degraded','failed','cancelled']){
  const html=render(ui.RunProgressView,{run:{...run,status},events:[event],busy:null,onCancel(){},onResume(){},now:Date.parse(run.created_at)});
  assert.match(html,/role="status"/);assert.match(html,new RegExp(`data-run-status="${status}"`));assert.match(html,/Partial cost/i);assert.ok(!html.includes('Illustrative quotation claim'));
  assert.equal(html.includes('Cancel review'),['queued','running','interrupted'].includes(status));
 }
 const interrupted={...run,status:'interrupted',resume_allowed:true,deadline_at:finalRun.deadline_at};
 const eligible=render(ui.RunProgressView,{run:interrupted,events:[],busy:null,onCancel(){},onResume(){},now:Date.parse(run.created_at)});assert.match(eligible,/Resume review/);assert.match(eligible,/120/);
 const pending=render(ui.RunProgressView,{run:{...run,cancel_requested_at:run.created_at},events:[],busy:'cancel',onCancel(){},onResume(){}});assert.match(pending,/<button[^>]*disabled=""[^>]*>Cancellation requested/);
 const expired=render(ui.RunProgressView,{run:interrupted,events:[],busy:null,onCancel(){},onResume(){},now:Date.parse(finalRun.deadline_at!)});assert.ok(!expired.includes('Resume review'));
});
test('primary review action explains fixed profile changes and preserves explicit ambiguous retry',()=>{
 assert.equal(typeof admission.ReviewAdmissionControls,'function');
 const props={ready:true,hasQuestion:true,standard:true,state:{busy:false,ambiguous:false,hasUnconfirmed:false,runId:null,error:''},onReset(){},onRetry(){},externalScope:null,onExternalScope(){}};
 const normal=render(admission.ReviewAdmissionControls,props);assert.match(normal,/>Find an answer</);assert.match(normal,/\$0.25/);assert.match(normal,/Open Targets/);assert.match(normal,/<input[^>]*type="checkbox"/);assert.doesNotMatch(normal,/<input[^>]*(?:checked|disabled)=""/);assert.doesNotMatch(normal,/External target label/);
 const unset=render(admission.ReviewAdmissionControls,{...props,externalScope:{target_label:'',phenotype_label:''}});assert.match(unset,/External target label/);assert.match(unset,/non-alcoholic fatty liver/);assert.match(unset,/<button[^>]*disabled=""[^>]*>Find an answer/);
 const enriched=render(admission.ReviewAdmissionControls,{...props,externalScope:scope});assert.doesNotMatch(enriched,/<button[^>]*disabled=""[^>]*>Find an answer/);assert.match(enriched,/ENSG00000100001/);
 const changed=render(admission.ReviewAdmissionControls,{...props,standard:false});assert.match(changed,/Evidence review uses the standard retrieval settings/);assert.match(changed,/<button[^>]*disabled=""[^>]*>Find an answer</);assert.match(changed,/Reset to standard settings/);
 const retry=render(admission.ReviewAdmissionControls,{...props,state:{...props.state,ambiguous:true,hasUnconfirmed:true,error:'The admission response was not confirmed.'}});assert.match(retry,/Retry saved request/);assert.match(retry,/role="alert"/);assert.match(retry,/<button[^>]*disabled=""[^>]*>Find an answer</);
});

test('final publication shows only the verified draft and exact original count basis; pending, empty and withdrawn hide claims',async()=>{
 const module=await import('../src/components/run-workspace.tsx');const fixtures=await import('./run-fixtures.ts');
 const props={evidence:fixtures.evidence,overlap:fixtures.overlap,onUnavailable(){}};
 const available=render(module.RunEvidencePublication,props);assert.match(available,/Machine checked; expert review required/);assert.match(available,/Run-start original count basis/);assert.match(available,/Original relationship and overlap basis/);assert.match(available,/Inspect exact citation/);assert.equal((available.match(/registry-count-value/g)??[]).length,6);
 for(const e of [fixtures.pending,{...fixtures.evidence,availability:'empty',draft:null,assessment:null},{...fixtures.evidence,availability:'unavailable',draft:null,assessment:null,unavailable_reason:'SOURCE_UNAVAILABLE'}]){const html=render(module.RunEvidencePublication,{...props,evidence:e});assert.ok(!html.includes('Inspect exact citation'));assert.ok(!html.includes('registry-count-value'));}
});


test('run usage labels graph_queries as saved results rather than attempted graph requests',()=>{
 const html=render(ui.RunProgressView,{run:{...run,usage:{...run.usage,graph_queries:2}},events:[],busy:null,onCancel(){},onResume(){}});
 assert.match(html,/<dt>Saved graph results<\/dt><dd>2<\/dd>/);assert.ok(!html.includes('graph requests'));
});

test('separate Open Targets context preserves paper counts and explains partial coverage and identity review',async()=>{
 const {RunEvidencePublication}=await import('../src/components/run-workspace.tsx');
 const publication=(external_context:unknown)=>render(RunEvidencePublication,{evidence:{...evidence,external_context},overlap,onUnavailable(){}});
 const paper=publication(null),opened=publication(partial);
 assert.doesNotMatch(paper,/Open Targets/);
 assert.ok(opened.indexOf('Inspect exact citation')<opened.indexOf('Open Targets'));
 assert.match(opened,/Partial coverage/);
 assert.match(opened,/Excluded by filters<\/dt><dd>1/);
 assert.match(opened,/https:\/\/pubmed\.ncbi\.nlm\.nih\.gov\/123\//);
 assert.match(opened,/Matched to a saved paper/);
 assert.match(opened,/\/result\/structuredContent\/data\/target\/evidences\/rows\/0\/score/);
 const counts=(html:string)=>html.match(/registry-count-value[^<]*>[^<]*/g);
 assert.deepEqual(counts(opened),counts(paper));
 assert.match(publication(unavailable),/Context unavailable/);
 assert.match(publication(ambiguous),/Scope needs review/);
 assert.match(publication(ambiguous),/ENSG00000100002/);
 const withdrawn=render(RunEvidencePublication,{evidence:{...evidence,availability:'unavailable',unavailable_reason:'SOURCE_UNAVAILABLE',draft:null,assessment:null,external_context:partial},overlap:null,onUnavailable(){}});
 assert.doesNotMatch(withdrawn,/Open Targets/);
});

test('external progress stage is only listed for an enriched profile',()=>{
 const renderRun=(run:unknown)=>render(ui.RunProgressView,{run,events:[],busy:null,onCancel(){},onResume(){}});
 assert.doesNotMatch(renderRun(finalRun),/query open targets/);
 assert.match(renderRun(enrichedRun(partial)),/query open targets/);
});

test('graph proof lists identify every appearance of the same assertion as a distinct drawer opener',async()=>{
 const {SavedGraph}=await import('../src/components/graph-overlap.tsx');
 const {result}=await import('./graph-fixtures.ts');
 const assertion=result.assertions[0],record=result.records[0],node=result.nodes[0];
 assert.ok(assertion);
 const edges=['synthetic-edge-one','synthetic-edge-two'].map(id=>({id,source:node.id,target:node.id,type:'PART_OF',relation:null,record_id:record.id,record_revision_id:record.revision_id,source_assertion_ids:[assertion.id]}));
 const html=render(SavedGraph,{result:{...result,edges},historical:true,onInspect(){}});
 const slots=Array.from(html.matchAll(/data-drawer-opener="([^"]+)"/g),match=>match[1]);
 assert.equal(slots.length,3);
 assert.equal(new Set(slots).size,3);
 assert.ok(slots.every(slot=>slot.includes(assertion.id)));
});
