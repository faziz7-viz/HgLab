import schema from './brief-schema.json' with {type:'json'};
import {SECRET} from './retrieval-validation.ts';
import {validateFilters} from './hybrid-validation.ts';
import {BRIEF_SECTIONS} from './brief-types.ts';
import {assertExternalBinding,ENRICHED_PROFILE,validateExternalContext} from './external-context.ts';
import type {BriefAction,BriefContent,BriefView,BriefExport,BriefMutation,ExportMutation,ExportFormat,ExportMode,BriefManifest,BriefPresentation,BriefProvenance,BriefResolution,BriefResolutionInput} from './brief-types';
export const BRIEF_UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const BRIEF_MAX_BYTES=3_000_000;
type Schema=Record<string,any>;
const models=schema as Record<string,Schema>;
const encoder=new TextEncoder();
function fail():never{throw Error('The brief or its saved provenance could not be verified.');}
function safeString(value:string){if(SECRET.test(value)||/\p{C}/u.test(value.replace(/[\n\r\t]/g,'')))fail();}
/** Restricted interpreter for this versioned, generated backend contract only. */
function check(value:unknown,s:Schema,root:Schema,depth=0):any{
 if(depth>32)fail();
 if(s.$ref==='#/$defs/ExternalContext')return validateExternalContext(value);
 if(s.$ref){if(typeof s.$ref!=='string'||!/^#\/\$defs\/[A-Za-z0-9_]+$/.test(s.$ref))fail();const target=root.$defs?.[s.$ref.slice(8)];if(!target)fail();return check(value,target,root,depth+1);}
 if(s.anyOf){for(const option of s.anyOf){try{return check(value,option,root,depth+1);}catch{}}fail();}
 if(s.const!==undefined&&value!==s.const)fail();if(s.enum&&!s.enum.includes(value))fail();
 if(s.type==='null'){if(value!==null)fail();return null;}
 if(s.type==='boolean'){if(typeof value!=='boolean')fail();return value;}
 if(s.type==='integer'||s.type==='number'){if(typeof value!=='number'||!Number.isFinite(value)||s.type==='integer'&&!Number.isSafeInteger(value)||s.minimum!==undefined&&value<s.minimum||s.maximum!==undefined&&value>s.maximum)fail();return value;}
 if(s.type==='string'){
  if(typeof value!=='string')fail();safeString(value);const length=Array.from(value).length;
  if(s.minLength!==undefined&&length<s.minLength||s.maxLength!==undefined&&length>s.maxLength||s.pattern&&!new RegExp(s.pattern,'u').test(value))fail();
  if(s.format==='uuid'&&!BRIEF_UUID.test(value))fail();
  if(s.format==='date-time'&&(!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(value)||!Number.isFinite(Date.parse(value))))fail();
  if(s.format&&!['uuid','date-time'].includes(s.format))fail();return value;
 }
 if(s.type==='array'){if(!Array.isArray(value)||s.minItems!==undefined&&value.length<s.minItems||s.maxItems!==undefined&&value.length>s.maxItems)fail();return value.map(v=>check(v,s.items,root,depth+1));}
 if(s.type==='object'){
  if(!value||typeof value!=='object'||Array.isArray(value))fail();const v=value as Record<string,unknown>,properties=s.properties??{};
  if(Object.keys(v).some(k=>!Object.hasOwn(properties,k))||(s.required??[]).some((k:string)=>!Object.hasOwn(v,k)))fail();
  return Object.fromEntries(Object.entries(v).map(([k,x])=>[k,check(x,properties[k],root,depth+1)]));
 }
 fail();
}
/** Native JSON syntax plus duplicate decoded keys and an explicit nesting bound. */
export function parseBriefJson(raw:string):any{
 const parsed=JSON.parse(raw),stack:(Set<string>|null)[]=[];
 const tokens=/"(?:\\.|[^"\\])*"|[{}\[\]:,]|[^\s{}\[\]:,]+/g;
 for(const match of raw.matchAll(tokens)){
  const token=match[0];
  if(token==='{'||token==='['){stack.push(token==='{'?new Set():null);if(stack.length>32)fail();}
  else if(token==='}'||token===']')stack.pop();
  else if(token.startsWith('"')){let next=match.index+token.length;while(/\s/.test(raw[next]??'')&&next<raw.length)next++;if(raw[next]===':'){const keys=stack.at(-1),key=JSON.parse(token);if(!keys||keys.has(key))fail();keys.add(key);}}
 }
 return parsed;
}
export function contractValue<T>(name:string,value:unknown):T{const model=models[name];if(!model)fail();return check(value,model,model) as T;}
const distinct=(items:unknown[])=>{if(new Set(items).size!==items.length)fail();};
const same=(a:unknown,b:unknown)=>JSON.stringify(a)===JSON.stringify(b);
function safeUrl(value:string|null){if(value===null)return;try{const u=new URL(value);if(u.protocol!=='https:'||u.username||u.password||u.port&&u.port!=='443')fail();}catch{fail();}}
function content(value:BriefContent){distinct(value.claims.map(c=>c.claim_id));if(value.claims.some(c=>!c.text.trim()))fail();}
export function validateBriefInput(action:BriefAction|'resolve',value:unknown):any{
 const names={create:'CreateInput',edit:'EditInput',verify:'VerifyInput',review:'ReviewInput',export:'ExportInput',resolve:'ResolveInput'};
 const result=contractValue<any>(names[action],value);
 if(action==='create'||action==='edit')content(result);
 if(action==='resolve')resolutionInput(result);
 if(action==='review'&&(result.attest_human!==true||!result.reason.trim()))fail();
 return result;
}
export function validateBrief(value:unknown,expected:{id?:string;runId?:string;revisionId?:string}={}):BriefView{
 const b=contractValue<BriefView>('BriefView',value),p=b.provenance;
 assertExternalBinding(b.external_context,b.run_id,p.configuration.profile_id);
 if(b.availability==='available'&&p.configuration.profile_id===ENRICHED_PROFILE&&!b.external_context)fail();
 if(expected.id&&b.id!==expected.id||expected.runId&&b.run_id!==expected.runId||expected.revisionId&&b.revision_id!==expected.revisionId||p.run_id!==b.run_id||b.is_current!==(b.revision_id===b.current_revision_id))fail();
 distinct(b.history.map(x=>x.id));distinct(b.history.map(x=>x.revision));
 const history=b.history.find(x=>x.id===b.revision_id),head=b.history.find(x=>x.id===b.current_revision_id);
 if(!history||!head||history.revision!==b.revision||history.content_hash!==b.content_hash||history.created_at!==b.created_at)fail();
 if(head.revision!==Math.max(...b.history.map(x=>x.revision)))fail();
 const ordered=[...b.history].sort((a,b)=>a.revision-b.revision);
 if(ordered.some((r,i)=>r.revision!==i+1||r.parent_revision_id!==(i?ordered[i-1].id:null)))fail();
 for(const list of [p.original_claim_revisions.map(c=>c.claim_id),p.original_citation_ids,p.original_evidence_ids,p.original_count_summary_ids,p.graph_result_ids])distinct(list);
 if((p.source_draft_id===null)!==(p.source_draft_revision===null))fail();
 const v=b.verification,r=b.review;
 if(v&&(v.revision_id!==b.revision_id||v.content_hash!==b.content_hash||v.basis_hash!==b.basis_hash||(v.status==='passed')!==(v.issues.length===0)))fail();
 if(r&&(!v||r.revision_id!==b.revision_id||r.verification_id!==v.id||v.status!=='passed'))fail();
 if(b.status!=='draft'&&(!v||v.status!=='passed'||b.issues.length)||b.status==='reviewed'&&!r)fail();
 if(b.availability==='source_unavailable'){
  if(b.external_context||b.content!==null||b.available_claims!==null||b.presentation!==null||b.status!=='draft'||b.unavailable_reason!=='SOURCE_UNAVAILABLE')fail();return b;
 }
 if(!b.content||!b.available_claims||!b.presentation||b.unavailable_reason!==null)fail();
 content(b.content);distinct(b.available_claims.map(c=>c.claim_id));
 for(const original of p.original_claim_revisions){const choice=b.available_claims.find(c=>c.claim_id===original.claim_id);if(!choice||choice.revision!==original.revision)fail();}
 if(!same([...p.original_claim_revisions.map(c=>c.claim_id)].sort(),b.content.claims.map(c=>c.claim_id).sort()))fail();
 if(b.content.claims.some(c=>!b.available_claims!.some(x=>x.claim_id===c.claim_id)))fail();
 if(b.status!=='draft'&&(b.content.notes!==''||!b.content.claims.length||b.content.claims.some(c=>!b.available_claims!.some(x=>x.claim_id===c.claim_id&&x.text===c.text&&x.verification_status==='supported'))))fail();
 checkPresentation(b.presentation,p,b.content,b.status);
 return b;
}
function checkPresentation(show:BriefPresentation|BriefManifest['presentation'],p:BriefProvenance,body:BriefContent,status:BriefView['status']){
 validateFilters(show.filters);
 if(!same(show.sections.map(s=>s.id),BRIEF_SECTIONS))fail();
 if(!same(show.citations.map(c=>c.id).sort(),[...p.original_citation_ids].sort()))fail();
 distinct(show.references.map(r=>r.number));distinct(show.references.map(r=>`${r.document_id}:${r.version_id}:${r.metadata_revision_id}`));distinct(show.citations.map(c=>c.id));
 if(show.references.some((r,i)=>r.number!==i+1)||show.cited_document_count!==new Set(show.references.map(r=>r.document_id)).size||show.selected_evidence_count!==p.original_evidence_ids.length||show.cited_document_count>p.source_dependency_count)fail();
 const selected=new Set(body.claims.map(c=>c.claim_id));
 for(const ref of show.references){safeUrl(ref.canonical_url);distinct(ref.citation_ids);if(!ref.citation_ids.length)fail();for(const id of ref.citation_ids)if(!show.citations.some(c=>c.id===id&&c.reference_number===ref.number))fail();}
 for(const c of show.citations){
  if('canonical_url' in c)safeUrl(c.canonical_url);const ref=show.references.find(r=>r.number===c.reference_number),claim=p.original_claim_revisions.find(x=>x.claim_id===c.claim_id);
  if(!p.original_citation_ids.includes(c.id)||!selected.has(c.claim_id)||!claim||claim.revision!==c.claim_revision||!ref||!ref.citation_ids.includes(c.id)||['document_id','version_id','metadata_revision_id',...('title' in c?['title','doi','canonical_url','coverage']:[])].some(k=>(ref as any)[k]!== (c as any)[k])||c.source_end<=c.source_start||Array.from(c.quote).length!==c.source_end-c.source_start)fail();
  const generated=c.checker_version==='m08-v5'&&p.configuration.evidence_checker_version==='m08-v5';
  if(status!=='draft'&&(!['m08-v4','m08-v5'].includes(c.checker_version)||c.checker_version!==p.configuration.evidence_checker_version||c.identity_check!=='passed'||c.location_check!=='passed'||c.numeric_check==='failed'||c.support_check!=='supported'||ref.coverage==='identifier_only'||!generated&&!c.quote.includes(body.claims.find(x=>x.claim_id===c.claim_id)!.text)))fail();
 }
 if(status!=='draft'&&body.claims.some(c=>!show.citations.some(x=>x.claim_id===c.claim_id)))fail();
 distinct(show.count_summaries.map(s=>s.id));distinct(show.count_summaries.map(s=>s.unit));
 for(const s of show.count_summaries){
  if(s.assessment_id!==p.assessment_id||s.snapshot_id!==p.corpus_snapshot_id||s.evidence_registry_snapshot_id!==p.evidence_registry_snapshot_id||s.scope!=='included_context_documents'||s.overlap_assessment!=='unassessed'||!p.original_count_summary_ids.includes(s.id))fail();
  distinct(s.document_ids);distinct(s.member_ids);distinct(s.unresolved_record_ids);
  if(s.unit==='documents'&&!same([...s.member_ids].sort(),[...s.document_ids].sort()))fail();
  if(s.unit==='unique_participants'||s.unit==='independent_studies'){if(s.value!==null||s.member_ids.length||s.statement!==null||!s.reason)fail();}
  else if(s.value!==s.member_ids.length||s.statement!==`The included context contains ${s.value} ${{documents:'documents',identified_studies:'identified studies',analysis_records:'analysis records',cohort_records:'cohort records'}[s.unit]}.`)fail();
 }
 if(show.count_summaries.length!==(p.assessment_id?6:0)||!same(show.count_summaries.map(s=>s.id).sort(),[...p.original_count_summary_ids].sort())||!same(show.graph.result_ids,p.graph_result_ids)||show.graph.safe_to_sum!==false||show.graph.independent_studies!==null||show.graph.unique_participants!==null)fail();
}
export function validateBriefMutation(value:unknown,expected:Parameters<typeof validateBrief>[1]={}):BriefMutation{
 const x=contractValue<BriefMutation>('BriefMutation',value);x.brief=validateBrief(x.brief,expected);return x;
}
export function validateExport(value:unknown,expected:{id?:string;briefId?:string;runId?:string;revisionId?:string;format?:ExportFormat;mode?:ExportMode}={}):BriefExport{
 const e=contractValue<BriefExport>('ExportView',value);
 if(expected.id&&e.id!==expected.id||expected.briefId&&e.brief_id!==expected.briefId||expected.runId&&e.run_id!==expected.runId||expected.revisionId&&e.revision_id!==expected.revisionId||expected.format&&e.format!==expected.format||expected.mode&&e.mode!==expected.mode)fail();
 const ext=e.format==='markdown'?'md':'json',mime=e.format==='markdown'?'text/markdown; charset=utf-8':'application/json; charset=utf-8';
 if(e.filename!==`brief-${e.brief_id}-r${e.revision}-${e.id}.${ext}`||e.media_type!==mime)fail();
 if(e.availability==='source_unavailable'){if(e.content!==null||e.unavailable_reason!=='SOURCE_UNAVAILABLE')fail();}
 else if(e.content===null||e.unavailable_reason!==null||encoder.encode(e.content).length!==e.content_bytes||e.content_bytes>BRIEF_MAX_BYTES||e.content_sha256!==(e.format==='markdown'?e.markdown_sha256:e.manifest_sha256))fail();
 return e;
}
export function validateExportMutation(value:unknown,expected:Parameters<typeof validateExport>[1]={}):ExportMutation{const x=contractValue<ExportMutation>('ExportMutation',value);x.export=validateExport(x.export,expected);return x;}
export async function sha256(text:string){return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',encoder.encode(text))),b=>b.toString(16).padStart(2,'0')).join('');}
// Backend digest is sorted, compact JSON with Python's ensure_ascii encoding.
function canonicalDigest(value:unknown):string{
 const raw=Array.isArray(value)?`[${value.map(canonicalDigest).join(',')}]`:value&&typeof value==='object'?`{${Object.entries(value).sort(([a],[b])=>a<b?-1:a>b?1:0).map(([k,v])=>`${JSON.stringify(k)}:${canonicalDigest(v)}`).join(',')}}`:JSON.stringify(value);
 return raw.replace(/[\u007f-\uffff]/g,c=>`\\u${c.charCodeAt(0).toString(16).padStart(4,'0')}`);
}
async function assertManifest(e:BriefExport){
 let parsed:unknown;try{parsed=parseBriefJson(e.content!);}catch{fail();}
 const m=contractValue<BriefManifest>('Manifest',parsed),b=m.brief,p=m.provenance,v=m.verification,r=m.review;
 assertExternalBinding(m.external_context,p.run_id,p.configuration.profile_id);
 if(p.configuration.profile_id===ENRICHED_PROFILE?!m.external_context:Object.hasOwn(m,'external_context'))fail();
 if(m.export.id!==e.id||m.export.created_at!==e.created_at||m.export.format!==e.format||m.export.mode!==e.mode||b.id!==e.brief_id||b.revision_id!==e.revision_id||b.revision!==e.revision||p.run_id!==e.run_id||m.markdown_sha256!==e.markdown_sha256)fail();
 if((p.source_draft_id===null)!==(p.source_draft_revision===null))fail();
 for(const list of [p.original_claim_revisions.map(c=>c.claim_id),p.original_citation_ids,p.original_evidence_ids,p.original_count_summary_ids,p.graph_result_ids])distinct(list);
 content(m.content);
 if(!same(m.content.claims.map(c=>c.claim_id).sort(),p.original_claim_revisions.map(c=>c.claim_id).sort()))fail();
 if(await sha256(canonicalDigest({content:m.content,basis_hash:b.basis_hash,provenance:p}))!==b.content_hash)fail();
 if(v&&(v.revision_id!==b.revision_id||v.content_hash!==b.content_hash||v.basis_hash!==b.basis_hash||(v.status==='passed')!==(v.issues.length===0)))fail();
 if(r&&(!v||r.revision_id!==b.revision_id||r.verification_id!==v.id||v.status!=='passed'))fail();
 if(e.mode==='draft'&&(b.status!=='draft'||r!==null))fail();
 if(e.mode==='verified'&&(b.status==='draft'||!v||v.status!=='passed'||m.issues.length||m.content.notes!==''||!m.content.claims.length))fail();
 if(b.status==='reviewed'&&!r)fail();
 checkPresentation(m.presentation,p,m.content,b.status);
}
export async function assertExportBytes(value:BriefExport){
 const e=validateExport(value);if(e.availability!=='available'||e.content===null||await sha256(e.content)!==e.content_sha256)fail();
 if(e.format==='json')await assertManifest(e);
 else {
  const lines=e.content.split('\n'),labels=e.mode==='draft'?['**DRAFT — NOT VERIFIED**']:['**VERIFIED — MACHINE CHECKS PASSED**','**VERIFIED — LOCAL HUMAN ATTESTATION RECORDED**'];
  if(lines[0]!=='# Human Genetics Evidence Lab'||lines[1]!==''||!labels.includes(lines[2])||lines[3]!==''||lines[4]!==`Brief ${e.brief_id} · revision ${e.revision} · ${e.revision_id}`||lines[5]!==`Run ${e.run_id}`||!/^Content SHA256 [a-f0-9]{64}$/.test(lines[6]))fail();
 }
 return e;
}

export function assertSubmittedContent(view:BriefView,body:BriefContent){
 if(view.availability!=='available')return;
 if(!view.content||view.content.notes!==body.notes||view.content.claims.length!==body.claims.length||view.content.claims.some((claim,i)=>claim.claim_id!==body.claims[i].claim_id||claim.text!==body.claims[i].text))fail();
}

function resolutionInput(value:BriefResolutionInput){
 if(value.action==='create'?(value.brief_id!==null||value.expected_revision_id!==null):(value.brief_id===null||value.expected_revision_id===null))fail();
}
export function validateResolution(value:unknown,expected:BriefResolutionInput&{key:string}):BriefResolution{
 const result=contractValue<BriefResolution>('OperationResolution',value);resolutionInput(result);
 for(const key of ['key','action','run_id','brief_id','expected_revision_id','body_sha256'] as const)if(result[key]!==expected[key])fail();
 const r=result.receipt;
 if(result.status==='retired'){if(r!==null)fail();return result;}
 if(!r)fail();
 if(result.action==='create'&&(r.revision!==1||r.parent_revision_id!==null))fail();
 if(result.action!=='create'&&r.brief_id!==result.brief_id)fail();
 if(result.action==='edit'&&(r.revision<2||r.parent_revision_id!==result.expected_revision_id||r.revision_id===result.expected_revision_id))fail();
 if(['verify','review','export'].includes(result.action)&&r.revision_id!==result.expected_revision_id)fail();
 if((r.verification_id!==null)!==['verify','review'].includes(result.action)||(r.review_id!==null)!==(result.action==='review')||(r.export_id!==null)!==(result.action==='export'))fail();
 return result;
}
