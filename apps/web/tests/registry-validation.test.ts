import assert from "node:assert/strict";
import test from "node:test";
import {view,record,assessment,summary,id,other,fixtureView} from "./registry-fixtures.ts";
const lib=await import("../src/lib/registry-validation.ts").catch(()=>({})) as Record<string,any>;
test("registry contract rejects mixed trust, forged refs, missing fields and count cardinality",()=>{
 assert.equal(typeof lib.validateRegistryView,"function");assert.deepEqual(lib.validateRegistryView(view),view);
 for(const change of [(v:any)=>v.records[0].dataset_id=other,(v:any)=>v.records[0].source_assertion_ids=[other],(v:any)=>v.selected_assessment.dataset_id=other,(v:any)=>v.selected_assessment.summaries[0].value=3,(v:any)=>v.selected_assessment.summaries[0].unit="independent_studies",(v:any)=>v.records[0].extra="private",(v:any)=>v.source_options[0].source_end=500]){const v=structuredClone(view);change(v);assert.throws(()=>lib.validateRegistryView(v));}
 assert.throws(()=>lib.assertRegistryBinding(fixtureView,{draftId:id}));assert.throws(()=>lib.assertRegistryBinding(view,{fixture:"duplicate-reports"}));
});
test("registry write validator rejects actor and dataset spoofing, stale shape and unacknowledged human attestation",()=>{
 assert.equal(typeof lib.validateRegistryWrite,"function");const b={draft_id:id,record_id:null,expected_revision_id:null,type:"study",data:record.data,source_assertion_ids:[id],identity_ambiguity:false};assert.deepEqual(lib.validateRegistryWrite("records",b),b);
 for(const extra of [{dataset_id:other},{status:"fixture_curated"},{reviewer_id:"expert"}])assert.throws(()=>lib.validateRegistryWrite("records",{...b,...extra}));
 assert.throws(()=>lib.validateRegistryWrite("records",{...b,record_id:id}));
 const r={draft_id:id,record_id:id,expected_revision_id:id,decision:"accept",method:"agent_assessment",human_attestation:false,reason:"Identity is plausible"};assert.deepEqual(lib.validateRegistryWrite("reviews",r),r);
 assert.throws(()=>lib.validateRegistryWrite("reviews",{...r,method:"human_attestation"}));assert.throws(()=>lib.validateRegistryWrite("reviews",{...r,human_attestation:true}));assert.throws(()=>lib.validateRegistryWrite("reviews",{...r,method:"fixture_curated"}));
});
test("count validator envelope binds IDs, scope and nullable independence without changing M08 drafts",()=>{
 assert.equal(typeof lib.validateAssessment,"function");assert.deepEqual(lib.validateAssessment(assessment),assessment);
 for(const patch of [{value:3},{scope:"all_literature"},{unit:"unique_participants",value:1},{member_ids:[id,id]}])assert.throws(()=>lib.validateAssessment({...assessment,summaries:[{...summary,...patch}]}));
 assert.throws(()=>lib.validateRegistryWrite("validate-count",{assessment_id:id,text:"x",count_summary_ids:Array(7).fill(id)}));
 assert.throws(()=>lib.validateRegistryWrite("validate-count",{assessment_id:id,text:"x".repeat(2001),count_summary_ids:[]}));
});
test("historical snapshot detail resolves exact pinned revisions and rejects mutable label substitution",()=>{
 assert.equal(typeof lib.validateSnapshotDetail,"function");const snapshot={id,dataset_id:id,revision:1,record_revision_ids:[record.revision_id],study_revision_ids:[record.revision_id],document_study_link_revision_ids:[],analysis_revision_ids:[],cohort_revision_ids:[],cohort_use_revision_ids:[],overlap_assertion_revision_ids:[],meta_membership_revision_ids:[],graph_projection_revision:null,created_at:record.created_at};
 const detail={snapshot,records:[record],assertions:[view.assertions[0]],reviews:[]};assert.deepEqual(lib.validateSnapshotDetail(detail),detail);assert.throws(()=>lib.validateSnapshotDetail({...detail,records:[{...record,revision_id:other}]}));
});
test("a positive count-validation reply must match the exact submitted text and bound summary",()=>{
 assert.equal(typeof lib.assertCountValidationBinding,"function");const good={valid:true,checks:["exact_bound_statement"],expected_statements:[summary.statement]};assert.doesNotThrow(()=>lib.assertCountValidationBinding(good,assessment,summary.statement,[id]));
 for(const [text,ids] of [["three independent studies",[id]],[summary.statement,[other]],[summary.statement,[]]])assert.throws(()=>lib.assertCountValidationBinding(good,assessment,text,ids));
});
test("illustrative sources remain isolated and null abstentions require explicit reasons",()=>{
 const a={...assessment,dataset_id:other,draft_id:null,context_id:null,snapshot_id:null,basis:"illustrative",summaries:assessment.summaries.map(s=>({...s,scope:"illustrative_scenario_documents",snapshot_id:null}))};
 const f={...fixtureView,document_ids:[id],selected_assessment:a};assert.deepEqual(lib.validateRegistryView(f),f);
 assert.throws(()=>lib.validateRegistryView({...f,selected_assessment:{...a,summaries:a.summaries.map(s=>s.unit==="unique_participants"?{...s,reason:null}:s)}}));
 const research=structuredClone(view);research.assertions[0].coverage="illustrative" as any;assert.throws(()=>lib.validateRegistryView(research));
});
test("all six count units and review actor provenance are mandatory response contracts",()=>{
 assert.throws(()=>lib.validateAssessment({...assessment,summaries:assessment.summaries.slice(0,4)}));
 assert.equal(typeof lib.validateRecord,"function");assert.throws(()=>lib.validateRecord({...record,status:"human_attested"}));
 const review={id,record_id:id,from_revision_id:other,result_revision_id:id,decision:"accept",method:"agent_assessment",reviewer_id:"local-agent",reason:"Assessed",created_at:record.created_at};
 assert.throws(()=>lib.validateRecord({...record,status:"human_attested",latest_review:review}));
 assert.throws(()=>lib.validateRecord({...record,status:"proposed",latest_review:review}));assert.doesNotThrow(()=>lib.validateRecord({...record,status:"agent_assessed",latest_review:review}));
});
test("document count membership equals the exact included document scope",()=>{
 assert.throws(()=>lib.validateAssessment({...assessment,summaries:assessment.summaries.map(s=>s.unit==="documents"?{...s,member_ids:[other]}:s)}));
});
test("illustrative counts cannot acquire a real source snapshot binding",()=>{
 const a={...assessment,dataset_id:other,draft_id:null,context_id:null,basis:"illustrative",summaries:assessment.summaries.map(s=>({...s,scope:"illustrative_scenario_documents"}))};
 assert.throws(()=>lib.validateAssessment(a));
});
