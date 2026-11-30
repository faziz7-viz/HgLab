import {SECRET,UUID} from "./retrieval-validation.ts";
import {FIXTURE_SLUGS} from "./registry-types.ts";
import type {RegistryView,RegistryRecord,Assertion,Assessment,CountValidation,RegistryScope,RecordType,AssertionWrite,RecordWrite,ReviewWrite} from "./registry-types.ts";
type Check=(value:unknown)=>any;
const fail=():never=>{throw Error("The registry response does not match its immutable scope or source contract.");};
const shape=(fields:Record<string,Check>):Check=>v=>{if(!v||typeof v!=="object"||Array.isArray(v))fail();const x=v as Record<string,unknown>;if(Object.keys(x).length!==Object.keys(fields).length||Object.keys(x).some(k=>!(k in fields)))fail();return Object.fromEntries(Object.entries(fields).map(([k,c])=>[k,c(x[k])]));};
const str=(max=2000):Check=>v=>typeof v==="string"&&Array.from(v).length<=max&&!/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(v)&&!SECRET.test(v)?v:fail();
const nonempty=(max=2000):Check=>v=>{const x=str(max)(v);return x.trim()?x:fail();};
const one=(xs:unknown[]):Check=>v=>xs.includes(v)?v:fail();
const num=(max=1e9,min=0):Check=>v=>typeof v==="number"&&Number.isSafeInteger(v)&&v>=min&&v<=max?v:fail();
const arr=(c:Check,max=200):Check=>v=>Array.isArray(v)&&v.length<=max?v.map(c):fail();
const nil=(c:Check):Check=>v=>v===null?null:c(v);
const id:Check=v=>typeof v==="string"&&UUID.test(v)?v:fail();
const ids=arr(id),bool=one([true,false]);
const date:Check=v=>typeof v==="string"&&/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(v)&&Number.isFinite(Date.parse(v))?v:fail();
const url:Check=v=>{str()(v);const u=new URL(String(v));if(u.protocol!=="https:"||u.username||u.password||u.port&&u.port!=="443")fail();return v;};
const distinct=(xs:string[])=>{if(new Set(xs).size!==xs.length)fail();};
const sample=shape({cases:nil(nonempty(500)),controls:nil(nonempty(500)),total:nil(nonempty(500)),analyzed_subset:nil(nonempty(500)),stage:nil(nonempty(500)),source_assertion_id:id});
const effect=shape({measure:nil(nonempty(500)),value:nil(nonempty(500)),interval_low:nil(nonempty(500)),interval_high:nil(nonempty(500)),interval_level:nil(nonempty(500)),unit:nil(nonempty(500)),effect_allele:nil(nonempty(500)),reference_allele:nil(nonempty(500)),p_value:nil(nonempty(500)),model_context:nil(nonempty(500)),source_assertion_id:id});
const dataChecks:Record<RecordType,Check>={
 study:shape({label:nonempty(500),design:nil(nonempty(500)),identity_basis:nil(nonempty()),potential_duplicate_ids:ids}),
 document_study:shape({document_id:id,study_id:id}),
 analysis:shape({study_id:id,label:nonempty(500),phenotype_original:nil(nonempty(500)),phenotype_normalized_id:nil(nonempty(500)),mapping_status:one(["unmapped","reviewed"]),gene_ids:arr(nonempty(500),100),variant_ids:arr(nonempty(500),100),method:nil(nonempty(500)),stage:nil(nonempty(500)),reported_sample:nil(sample),effect:nil(effect)}),
 cohort:shape({canonical_name:nonempty(500),aliases:arr(nonempty(500),100),resource_identifiers:arr(nonempty(500),100)}),
 cohort_use:shape({analysis_id:id,cohort_id:id,release:nil(nonempty(500)),subset_label:nil(nonempty(500)),recruitment_period:nil(nonempty(500)),ancestry_reported:nil(nonempty(500)),inclusion_criteria:nil(nonempty()),reported_sample:nil(sample),missingness:arr(nonempty(500),100)}),
 overlap_assertion:shape({left_cohort_use_id:id,right_cohort_use_id:id,relation:one(["same_sample","subset","known_overlap","possible_overlap","explicitly_disjoint","unknown"]),rationale:nil(nonempty()),overlap_n:nil(num()),denominator_definition:nil(nonempty(500))}),
 meta_membership:shape({parent_analysis_id:id,member_analysis_id:id,rationale:nil(nonempty())}),
};
const type=one(Object.keys(dataChecks)),decision=one(["accept","uncertain","reject"]),basis=one(["original_draft","explicit_reassessment","illustrative"]);
const review:Check=v=>{const x=shape({id,record_id:id,from_revision_id:id,result_revision_id:id,decision,method:one(["agent_assessment","human_attestation","fixture_curated"]),reviewer_id:one(["local-agent","local-human-attested","illustrative-fixture"]),reason:nonempty(),created_at:date})(v);if(x.reviewer_id!==({agent_assessment:"local-agent",human_attestation:"local-human-attested",fixture_curated:"illustrative-fixture"} as any)[x.method]||x.from_revision_id===x.result_revision_id)fail();return x;};
export function validateRecord(v:unknown):RegistryRecord{const t=type((v as any)?.type);const x=shape({id,dataset_id:id,type,revision_id:id,revision:num(1e9,1),status:one(["proposed","agent_assessed","human_attested","uncertain","rejected","fixture_curated"]),data:dataChecks[t as RecordType],source_assertion_ids:arr(id,8),identity_ambiguity:bool,created_at:date,latest_review:nil(review)})(v);distinct(x.source_assertion_ids);if(x.latest_review&&(x.latest_review.record_id!==x.id||x.latest_review.result_revision_id!==x.revision_id))fail();if(x.status==="proposed"?x.latest_review!==null:x.latest_review===null)fail();if(x.latest_review){const expected=x.latest_review.decision==="accept"?({agent_assessment:"agent_assessed",human_attestation:"human_attested",fixture_curated:"fixture_curated"} as any)[x.latest_review.method]:x.latest_review.decision==="reject"?"rejected":"uncertain";if(x.status!==expected)fail();}if(x.identity_ambiguity&&["human_attested","fixture_curated"].includes(x.status))fail();return x;}
export function validateAssertion(v:unknown):Assertion{const x=shape({id,dataset_id:id,document_id:id,version_id:id,metadata_revision_id:id,chunk_id:id,source_span_id:id,source_start:num(2e6),source_end:num(2e6,1),quote:nonempty(200000),statement:nonempty(),title:nil(str()),doi:nil(str()),canonical_url:nil(url),coverage:one(["full_text","abstract_only","identifier_only","illustrative"]),created_at:date})(v);if(x.source_end-x.source_start!==Array.from(x.quote).length)fail();return x;}
const summary:Check=v=>{const x=shape({id,assessment_id:id,unit:one(["documents","identified_studies","analysis_records","cohort_records","unique_participants","independent_studies"]),scope:one(["included_context_documents","illustrative_scenario_documents"]),document_ids:ids,member_ids:ids,value:nil(num()),unresolved_record_ids:ids,overlap_assessment:str(),reason:nil(nonempty()),method_version:nonempty(200),snapshot_id:nil(id),evidence_registry_snapshot_id:id,statement:nil(nonempty())})(v);for(const a of [x.document_ids,x.member_ids,x.unresolved_record_ids])distinct(a);if(x.unit==="documents"&&(!same(x.member_ids,x.document_ids)||x.value!==x.document_ids.length)||x.value!==null&&x.value!==x.member_ids.length||x.value===null&&(!x.reason||x.statement!==null)||x.value!==null&&!x.statement||["unique_participants","independent_studies"].includes(x.unit)&&x.value!==null)fail();return x;};
const same=(a:string[],b:string[])=>a.length===b.length&&a.every(x=>b.includes(x));
export function validateAssessment(v:unknown):Assessment{const x:Assessment=shape({id,dataset_id:id,draft_id:nil(id),context_id:nil(id),snapshot_id:nil(id),evidence_registry_snapshot_id:id,registry_revision:num(),basis,document_ids:ids,summaries:arr(summary,6),created_at:date})(v);distinct(x.document_ids);distinct(x.summaries.map(s=>s.id));distinct(x.summaries.map(s=>s.unit));if(x.summaries.length!==6)fail();if(x.basis==="illustrative"?(x.draft_id!==null||x.context_id!==null||x.snapshot_id!==null):(x.draft_id===null||x.context_id===null||x.snapshot_id===null))fail();for(const s of x.summaries)if(s.assessment_id!==x.id||s.evidence_registry_snapshot_id!==x.evidence_registry_snapshot_id||s.snapshot_id!==x.snapshot_id||s.scope!==(x.basis==="illustrative"?"illustrative_scenario_documents":"included_context_documents")||!same(s.document_ids,x.document_ids))fail();return x;}
export function validateRegistryView(v:unknown):RegistryView{
 const x:RegistryView=shape({dataset:shape({id,kind:one(["research","illustrative"]),label:str()}),draft_id:nil(id),context_id:nil(id),snapshot_id:nil(id),document_ids:ids,registry_revision:num(),records:arr(validateRecord),assertions:arr(validateAssertion,1600),reviews:arr(review,2000),original_assessment:nil(validateAssessment),selected_assessment:nil(validateAssessment),assessments:arr(shape({id,basis,registry_revision:num(),created_at:date}),20),legacy_unassessed:bool,source_options:arr(shape({chunk_id:id,source_span_id:id,source_start:num(2e6),source_end:num(2e6,1),text:str(200000),document_id:id,title:nil(str())}),200),warnings:arr(nonempty(500),100)})(v);
 distinct(x.document_ids);for(const a of [x.records,x.assertions,x.assessments,x.reviews])distinct(a.map(z=>z.id));
 const illustrative=x.dataset.kind==="illustrative";
 if(illustrative?(x.draft_id!==null||x.context_id!==null||x.snapshot_id!==null||x.source_options.length>0||x.legacy_unassessed):(x.draft_id===null||x.context_id===null||x.snapshot_id===null))fail();
 if(x.legacy_unassessed&&x.original_assessment!==null)fail();
 for(const a of x.assertions)if(a.dataset_id!==x.dataset.id||(a.coverage==="illustrative")!==illustrative)fail();
 for(const r of x.records){if(r.dataset_id!==x.dataset.id||r.source_assertion_ids.some(a=>!x.assertions.some(s=>s.id===a))||!illustrative&&(r.status==="fixture_curated"||r.latest_review?.method==="fixture_curated"))fail();
  const d=r.data as any;const refs:Record<string,RecordType>={study_id:"study",analysis_id:"analysis",cohort_id:"cohort",left_cohort_use_id:"cohort_use",right_cohort_use_id:"cohort_use",parent_analysis_id:"analysis",member_analysis_id:"analysis"};
  for(const [key,t] of Object.entries(refs))if(key in d&&!x.records.some(z=>z.id===d[key]&&z.type===t))fail();
  if(r.type==="document_study"&&!r.source_assertion_ids.some(a=>x.assertions.find(s=>s.id===a)?.document_id===r.data.document_id))fail();
 }
 for(const s of x.source_options)if(!x.document_ids.includes(s.document_id)||s.source_end-s.source_start!==Array.from(s.text).length)fail();
 for(const a of [x.original_assessment,x.selected_assessment])if(a&&(a.dataset_id!==x.dataset.id||a.draft_id!==x.draft_id||a.context_id!==x.context_id||a.snapshot_id!==x.snapshot_id||!same(a.document_ids,x.document_ids)||(a.basis==="illustrative")!==illustrative))fail();
 if(x.original_assessment?.basis!==undefined&&x.original_assessment.basis!=="original_draft")fail();
 if(x.reviews.some(r=>!x.records.some(z=>z.id===r.record_id)||!illustrative&&r.method==="fixture_curated"))fail();
 return x;
}
export function assertRegistryBinding(v:RegistryView,scope:RegistryScope,assessmentId?:string){if(scope.draftId?(v.dataset.kind!=="research"||v.draft_id!==scope.draftId):(v.dataset.kind!=="illustrative"||!FIXTURE_SLUGS.includes(scope.fixture!)))fail();if(assessmentId&&v.selected_assessment?.id!==assessmentId)fail();}
export function validateCountValidation(v:unknown):CountValidation{return shape({valid:bool,checks:arr(nonempty(500),100),expected_statements:arr(str(),6)})(v);}
export function validateFixtures(v:unknown):{fixtures:{slug:typeof FIXTURE_SLUGS[number];label:string;description:string}[]}{const x=shape({fixtures:arr(shape({slug:one([...FIXTURE_SLUGS]),label:nonempty(500),description:str()}),6)})(v);distinct(x.fixtures.map((f:any)=>f.slug));if(x.fixtures.length!==6)fail();return x;}
export function validateRegistryWrite(path:string,v:unknown):AssertionWrite|RecordWrite|ReviewWrite|{draft_id:string}|{assessment_id:string;text:string;count_summary_ids:string[]}|Record<string,never>{
 if(path==="assertions")return shape({draft_id:id,chunk_id:id,source_span_id:id,quote:nonempty(),statement:nonempty()})(v);
 if(path==="records"){const t=type((v as any)?.type);const x=shape({draft_id:id,record_id:nil(id),expected_revision_id:nil(id),type,data:dataChecks[t as RecordType],source_assertion_ids:arr(id,8),identity_ambiguity:bool})(v);if((x.record_id===null)!==(x.expected_revision_id===null))fail();distinct(x.source_assertion_ids);return x;}
 if(path==="reviews"){const x=shape({draft_id:id,record_id:id,expected_revision_id:id,decision,method:one(["agent_assessment","human_attestation"]),human_attestation:bool,reason:nonempty()})(v);if((x.method==="human_attestation")!==x.human_attestation)fail();return x;}
 if(path==="assessments")return shape({draft_id:id})(v);
 if(path==="validate-count"){const x=shape({assessment_id:id,text:nonempty(),count_summary_ids:arr(id,6)})(v);distinct(x.count_summary_ids);return x;}
 if(/^fixtures\//.test(path)&&FIXTURE_SLUGS.includes(path.split("/")[1] as any))return shape({})(v);
 return fail();
}
export function validateSnapshotDetail(v:unknown):import("./registry-types").SnapshotDetail{
 const x=shape({snapshot:shape({id,dataset_id:id,revision:num(),record_revision_ids:ids,study_revision_ids:ids,document_study_link_revision_ids:ids,analysis_revision_ids:ids,cohort_revision_ids:ids,cohort_use_revision_ids:ids,overlap_assertion_revision_ids:ids,meta_membership_revision_ids:ids,graph_projection_revision:one([null]),created_at:date}),records:arr(validateRecord),assertions:arr(validateAssertion,1600),reviews:arr(review,2000)})(v);
 for(const k of ["record_revision_ids","study_revision_ids","document_study_link_revision_ids","analysis_revision_ids","cohort_revision_ids","cohort_use_revision_ids","overlap_assertion_revision_ids","meta_membership_revision_ids"])distinct(x.snapshot[k]);
 if(!same(x.snapshot.record_revision_ids,x.records.map((r:RegistryRecord)=>r.revision_id)))fail();
 const keys:Record<RecordType,string>={study:"study_revision_ids",document_study:"document_study_link_revision_ids",analysis:"analysis_revision_ids",cohort:"cohort_revision_ids",cohort_use:"cohort_use_revision_ids",overlap_assertion:"overlap_assertion_revision_ids",meta_membership:"meta_membership_revision_ids"};
 for(const [t,k] of Object.entries(keys))if(!same(x.snapshot[k],x.records.filter((r:RegistryRecord)=>r.type===t).map((r:RegistryRecord)=>r.revision_id)))fail();
 for(const r of x.records as RegistryRecord[])if(r.dataset_id!==x.snapshot.dataset_id||r.source_assertion_ids.some(a=>!x.assertions.some((s:Assertion)=>s.id===a)))fail();
 const latest=x.records.map((r:RegistryRecord)=>r.latest_review).filter(Boolean);if(!same(latest.map((r:any)=>r.id),x.reviews.map((r:any)=>r.id))||latest.some((r:any)=>JSON.stringify(r)!==JSON.stringify(x.reviews.find((a:any)=>a.id===r.id))))fail();
 if(x.assertions.some((s:Assertion)=>s.dataset_id!==x.snapshot.dataset_id))fail();return x;
}
export function assertCountValidationBinding(result:CountValidation,assessment:Assessment,text:string,ids:string[]){
 if(!result.valid)return;
 const summary=ids.length===1?assessment.summaries.find(s=>s.id===ids[0]):null;
 if(!summary||summary.value===null||summary.value!==summary.member_ids.length||summary.statement!==text||!result.expected_statements.includes(text))fail();
}

export function validateRegistryReview(v:unknown):import("./registry-types").Review{return review(v);}
