import assert from "node:assert/strict";
import test from "node:test";
import { demoReducer, initialDemoState, reviewBlockReason, includedEvidence, demoSources, demoEvidence } from "../src/lib/demo.ts";

test("selection accepts only example documents and can be cleared", () => {
  assert.deepEqual(demoReducer(initialDemoState,{type:"toggle_source",id:"real-paper"}),initialDemoState);
  const empty=demoReducer(initialDemoState,{type:"select_sources",ids:[]});
  assert.equal(empty.selectedIds.length,0);
  assert.ok(reviewBlockReason(empty));
  assert.equal(demoReducer(empty,{type:"review"}).reviewed,false);
  const selected=demoReducer(empty,{type:"select_sources",ids:[demoSources[0].id,demoSources[0].id,"unknown"]});
  assert.deepEqual(selected.selectedIds,[demoSources[0].id]);
});

test("missing question, gene or disease blocks an example review", () => {
  for (const field of ["question","gene","disease"] as const) {
    const state=demoReducer(initialDemoState,{type:"scope",field,value:"  "});
    assert.ok(reviewBlockReason(state));
    assert.equal(demoReducer(state,{type:"review"}).reviewed,false);
  }
});

test("review includes only evidence from selected example documents", () => {
  const selected=demoReducer(initialDemoState,{type:"select_sources",ids:[demoSources[1].id]});
  const reviewed=demoReducer(selected,{type:"review"});
  assert.equal(reviewed.reviewed,true);
  assert.equal(includedEvidence(reviewed).length,1);
  assert.equal(includedEvidence(reviewed)[0].sourceId,demoSources[1].id);
  assert.deepEqual(demoReducer(reviewed,{type:"toggle_evidence",id:demoEvidence[0].id}),reviewed);
});

test("changing scope or sources invalidates the previous review and draft", () => {
  const draft=demoReducer(demoReducer(initialDemoState,{type:"review"}),{type:"create_brief"});
  assert.ok(draft.brief);
  for (const action of [{type:"scope",field:"gene",value:"PCSK9"},{type:"scope",field:"question",value:"A different question?"},{type:"toggle_source",id:demoSources[0].id}] as const) {
    const changed=demoReducer(draft,action);
    assert.equal(changed.reviewed,false);
    assert.equal(changed.brief,null);
    assert.deepEqual(changed.includedIds,[]);
  }
});

test("a brief requires a review and at least one included example", () => {
  assert.equal(demoReducer(initialDemoState,{type:"create_brief"}).brief,null);
  let reviewed=demoReducer(initialDemoState,{type:"review"});
  for (const item of demoEvidence) reviewed=demoReducer(reviewed,{type:"toggle_evidence",id:item.id});
  assert.equal(demoReducer(reviewed,{type:"create_brief"}).brief,null);
});

test("example brief preserves scope, IDs, draft status and blocked export after editing", () => {
  const state=demoReducer(demoReducer(initialDemoState,{type:"review"}),{type:"create_brief"});
  const edited=demoReducer(state,{type:"edit_brief",value:"An edited illustrative narrative."});
  assert.equal(edited.brief?.kind,"illustrative");
  assert.equal(edited.brief?.status,"draft");
  assert.equal(edited.brief?.exportAllowed,false);
  assert.deepEqual(edited.brief?.sourceIds,initialDemoState.selectedIds);
  assert.equal(edited.brief?.gene,"HSD17B13");
  assert.equal(edited.brief?.disease,"metabolic liver disease");
  assert.equal(edited.brief?.narrative,"An edited illustrative narrative.");
});

test("changing evidence inclusion invalidates the existing draft", () => {
  const draft=demoReducer(demoReducer(initialDemoState,{type:"review"}),{type:"create_brief"});
  const changed=demoReducer(draft,{type:"toggle_evidence",id:demoEvidence[0].id});
  assert.equal(changed.brief,null);
  assert.equal(includedEvidence(changed).length,2);
});

test("reset restores configurable teaching defaults without retaining draft text", () => {
  const changed=demoReducer(initialDemoState,{type:"scope",field:"disease",value:"another phenotype"});
  assert.deepEqual(demoReducer(changed,{type:"reset"}),initialDemoState);
});
