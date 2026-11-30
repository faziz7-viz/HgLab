import assert from "node:assert/strict";
import test from "node:test";
import {draft,context,detail,other} from "./draft-fixtures.ts";
const module = await import("../src/lib/evidence-draft-validation.ts").catch(()=>({})) as Record<string,any>;
test("draft validation rejects foreign IDs, unknown support, false supported status and invented fields",()=>{
 assert.equal(typeof module.validateDraft,"function"); assert.deepEqual(module.validateDraft(draft),draft);
 for(const mutate of [(d:any)=>d.claims[0].evidence_ids=[other],(d:any)=>d.citations[0].support_check="unknown",(d:any)=>d.citations[0].numeric_check="failed",(d:any)=>d.claims[0].count_summary_ids=[other],(d:any)=>d.approved=true,(d:any)=>d.evidence[0].gene_variant={status:"known",value:null}]) {const copy=structuredClone(draft);mutate(copy);assert.throws(()=>module.validateDraft(copy));}
});
test("citation exactness requires source identity, Unicode offsets and an allowed mapped span, even with a valid DOI",()=>{
 assert.equal(typeof module.assertCitationSource,"function"); assert.doesNotThrow(()=>module.assertCitationSource(draft.citations[0],detail,context));
 for(const patch of [{quote:"False scientific assertion",doi:"10.1234/valid"},{source_end:13},{source_span_id:draft.id},{document_id:other},{chunk_id:other}]) assert.throws(()=>module.assertCitationSource({...draft.citations[0],...patch},detail,context));
 const removed=structuredClone(detail);removed.chunk.text="Removed"; assert.throws(()=>module.assertCitationSource(draft.citations[0],removed,context));
 const foreign=structuredClone(draft);foreign.context_id=other;assert.throws(()=>module.assertDraftBinding(foreign,context));
});
test("pinned missing titles and canonical URLs remain null rather than inventing bibliography metadata",()=>{const d=structuredClone(draft) as any;d.citations[0].title=null;d.citations[0].canonical_url=null;assert.equal(module.validateDraft(d).citations[0].canonical_url,null);assert.doesNotThrow(()=>module.assertDraftBinding(d,context));});
test("only explicit source-wording codes are accepted and failed source wording cannot remain supported",()=>{
 const exact=structuredClone(draft);exact.claims[0].checks.push("source_wording_passed");assert.doesNotThrow(()=>module.validateDraft(exact));
 const paraphrase=structuredClone(draft);paraphrase.claims[0].checks.push("source_wording_failed");paraphrase.claims[0].verification_status="unresolved";paraphrase.answer_status="insufficient";assert.doesNotThrow(()=>module.validateDraft(paraphrase));
 const invalid=structuredClone(exact);invalid.claims[0].checks.push("source_wording_unknown");assert.throws(()=>module.validateDraft(invalid));
 const failed=structuredClone(draft);failed.claims[0].checks.push("source_wording_failed");assert.throws(()=>module.validateDraft(failed));
});
test("supported source wording requires its passed check and verbatim wording in every cited quotation",()=>{
 const missing=structuredClone(draft);missing.claims[0].checks=missing.claims[0].checks.filter(c=>c!=="source_wording_passed");assert.throws(()=>module.validateDraft(missing));
 const invented=structuredClone(draft);invented.claims[0].claim_text="Illustrative rs72613567";invented.claims[0].checks.push("source_wording_passed");assert.throws(()=>module.validateDraft(invented));
});
test("source-wording comparison preserves outer whitespace exactly as the backend does",()=>{const changed=structuredClone(draft);changed.claims[0].claim_text=" Illustrative";assert.throws(()=>module.validateDraft(changed));});
test("supported answer status excludes unanswered questions and proposed conflicts while partial can retain all-supported claims",()=>{
 for(const notes of [{unanswered_questions:["Does the source establish the requested phenotype?"]},{conflicts:[{claim_ids:[draft.claims[0].id],summary:"A proposed source conflict remains unresolved."}]}]){
  const supported={...structuredClone(draft),...notes};assert.throws(()=>module.validateDraft(supported));
  const partial={...supported,answer_status:"partial"};assert.doesNotThrow(()=>module.validateDraft(partial));
 }
 const limited=structuredClone(draft);limited.limitations=["Methods require expert review."];assert.doesNotThrow(()=>module.validateDraft(limited));
});
