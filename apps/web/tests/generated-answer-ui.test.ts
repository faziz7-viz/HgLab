import './ui-loader.ts';
import test from 'node:test';
import assert from 'node:assert/strict';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {draft,other} from './draft-fixtures.ts';
const {DraftResultView}=await import('../src/components/evidence-draft.tsx');

const render=(value:typeof draft)=>renderToStaticMarkup(createElement(DraftResultView,{result:value,onInspect(){}}));
test('the answer presents supported prose and clickable citations before collapsed evidence details, excluding unresolved statements',()=>{
 const value=structuredClone(draft);
 value.claims[0].claim_text='The paper links this variant to lower liver disease risk.';
 value.claims[0].checks=value.claims[0].checks.filter(check=>!check.startsWith('source_wording_')).concat('source_grounding_passed');
 value.claims[0].limitations=['A possible population limitation still needs source review.'];
 value.citations[0].checker_version='m08-v5';
 value.answer_status='partial';
 value.claims.push({...value.claims[0],id:other,claim_text:'This proves the treatment cures liver disease.',verification_status:'unresolved',citation_ids:[],checks:['support_unknown']});
 const html=render(value),answer=html.match(/<section[^>]*aria-label="Answer from your papers"[^>]*>([\s\S]*?)<\/section>/)?.[1];
 assert.ok(answer);
 assert.match(answer,/<p[^>]*>The paper links this variant to lower liver disease risk\./);
 assert.match(answer,/<button[^>]*aria-label="Inspect exact citation 1:[^"]*"[^>]*>\[1\]<\/button>/);
 assert.doesNotMatch(answer,/proves the treatment|Claim 1|Claim ID/);
 assert.doesNotMatch(answer,/possible population limitation/);
 assert.match(html,/>Notes to check<\/h3>/);
 assert.match(html,/A possible population limitation still needs source review/);
 assert.match(html,/<details[^>]*class="[^"]*answer-evidence-details[^"]*"[^>]*><summary>Evidence details<\/summary>/);
 assert.doesNotMatch(html,/<details[^>]*class="[^"]*answer-evidence-details[^"]*"[^>]*\bopen/);
 assert.ok(html.indexOf('aria-label="Answer from your papers"')<html.indexOf('>Evidence details</summary>'));
 assert.match(html,/aria-label="Unresolved answer statements"/);
 assert.match(html,/This proves the treatment cures liver disease\./);
 assert.match(html,/Generated wording is checked for support in its cited passages/);
 assert.doesNotMatch(html,/Supported wording must appear verbatim/);
});

test('a numbered citation opens its exact source and preserves the clicked button for focus restoration',()=>{
 let inspected:unknown[]=[];
 const view=DraftResultView({result:draft,onInspect:(...args)=>{inspected=args;}});
 const findButton=(node:any):any=>{
  if(!node||typeof node!=='object')return undefined;
  if(node.type==='button'&&node.props.className==='answer-citation')return node;
  for(const child of [node.props?.children].flat(Infinity)){const button=findButton(child);if(button)return button;}
 };
 const button=findButton(view),opener={tagName:'BUTTON'};
 assert.ok(button);button.props.onClick({currentTarget:opener});
 assert.deepEqual(inspected,[draft.citations[0].id,opener]);assert.equal(inspected[1],opener);
});

test('insufficient, failed and unfinished results do not promote retained statements into an answer',()=>{
 for(const status of ['completed','failed','running'] as const){
  const value=structuredClone(draft);value.status=status;value.answer_status=status==='running'?'draft':'insufficient';
  value.unanswered_questions=['The saved papers do not establish a treatment benefit.'];
  const html=render(value);
  assert.doesNotMatch(html,/aria-label="Answer from your papers"/);
  assert.match(html,/The saved papers do not establish a treatment benefit\./);
 }
});

test('legacy saved results keep their original wording and exact citation entry points',()=>{
 const html=render(draft),answer=html.match(/<section[^>]*aria-label="Answer from your papers"[^>]*>([\s\S]*?)<\/section>/)?.[1];
 assert.ok(answer);assert.match(answer,/Illustrative/);
 assert.match(html,/Extractive saved answer/);
 assert.match(html,/Inspect exact citation/);
});
