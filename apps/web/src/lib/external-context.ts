import {SECRET,UUID} from './retrieval-validation.ts';

export const PAPER_PROFILE='papers-m11-v1';
export const ENRICHED_PROFILE='papers-opentargets-m15-v1';
export const RUN_PROFILES=[PAPER_PROFILE,ENRICHED_PROFILE] as const;
export type RunProfile=typeof RUN_PROFILES[number];
// Compact public context includes up to 200 frozen study links per record.
const EXTERNAL_CONTEXT_MAX_BYTES=500_000;

export type ExternalScope={
 target_label:string;
 phenotype_label:string;
 selected_target_id?:string|null;
 selected_phenotype_id?:string|null;
};
const fields=['id','label','datasourceId','datatypeId','score','target.id','disease.id','literature','release_if_supplied'] as const;
const recordFields=['id','datasourceId','datatypeId','score','target.id','disease.id','literature'] as const;
export type ExternalFieldCitation={field:typeof fields[number];pointer:string;exchange_index:number;raw_sha256:string;value_sha256:string};
export type ExternalEntity={id:string;label:string|null;provenance:ExternalFieldCitation[]};
export type ExternalSelection=ExternalEntity&{selection:'explicit_operator'|'unique_exact_label'};
const publicationStates=['matched','ambiguous','unmatched','missing','unsupported'] as const;
export type ExternalPublication={identifier:string|null;status:typeof publicationStates[number];document_id:string|null;metadata_revision_id:string|null;study_ids:string[]};
export type ExternalRecord={
 id:string;datasource_id:string;datatype_id:string;score:number;target_id:string;phenotype_id:string;
 literature:string[]|null;provenance:ExternalFieldCitation[];publications:ExternalPublication[];
};
const statuses=['complete','empty','partial','needs_review','schema_changed','auth_required','unavailable'] as const;
const errors=['INVALID_REQUEST','INVALID_STATE','PROTOCOL_ERROR','SCHEMA_CHANGED','AUTH_REQUIRED','HTTP_ERROR','TRANSPORT_ERROR','TIMEOUT','LIMIT_EXCEEDED','TOOL_ERROR','RPC_ERROR','AUDIT_FAILED','INVALID_RESPONSE','REPLAY_INVALID','AMBIGUOUS_MAPPING','SCOPE_MISMATCH','PAGINATION_INVALID','RELEASE_CHANGED','NO_MATCH','ATTEMPT_INTERRUPTED','PAPER_TIME_RESERVED'] as const;
export type ExternalContext={
 schema_version:'m15-external-v1';id:string;run_id:string;workspace_id:string;source:'Open Targets';
 request:ExternalScope;target:ExternalSelection|null;phenotype:ExternalSelection|null;
 candidates:{targets:ExternalEntity[];diseases:ExternalEntity[]};
 status:typeof statuses[number];complete:boolean;error_code:typeof errors[number]|null;retrieved_at:string|null;
 release:{year:string;month:string;iteration:string|null}|null;release_provenance:ExternalFieldCitation|null;
 contract_sha256:string;raw_sha256:string[];payload_sha256:string;
 pages:number;reported_total:number|null;returned:number;excluded_by_filters:number;
 records:ExternalRecord[];cost_status:'unknown';
};

type Check<T>=(value:unknown)=>T;
type Result<F extends Record<string,Check<unknown>>>={[K in keyof F]:ReturnType<F[K]>};
function fail():never{throw Error('The Open Targets scope or saved context does not match its public contract.');}
function object(value:unknown):Record<string,unknown>{
 if(!value||typeof value!=='object'||Array.isArray(value))fail();
 return value as Record<string,unknown>;
}
function shape<F extends Record<string,Check<unknown>>>(fields:F):Check<Result<F>>{
 return value=>{
  const x=object(value);
  if(Object.keys(x).length!==Object.keys(fields).length||Object.keys(fields).some(key=>!Object.hasOwn(x,key)))fail();
  return Object.fromEntries(Object.entries(fields).map(([key,check])=>[key,check(x[key])])) as Result<F>;
 };
}
const one=<T>(choices:readonly T[]):Check<T>=>value=>choices.includes(value as T)?value as T:fail();
const nullable=<T>(check:Check<T>):Check<T|null>=>value=>value===null?null:check(value);
const list=<T>(check:Check<T>,max:number,min=0):Check<T[]>=>value=>Array.isArray(value)&&value.length>=min&&value.length<=max?value.map(check):fail();
const int=(max:number,min=0):Check<number>=>value=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=min&&value<=max?value:fail();
const text=(max:number,pattern:RegExp):Check<string>=>value=>typeof value==='string'&&Array.from(value).length<=max&&pattern.test(value)&&!SECRET.test(value)&&!/[\p{C}\p{Z}]/u.test(value.replaceAll(' ',''))?value:fail();
const label:Check<string>=value=>{
 const result=text(100,/^[\p{L}\p{N} (),.'\/+-]+$/u)(value);
 if(result.trim()!==result||!/[\p{L}\p{N}]/u.test(result))fail();
 return result;
};
const targetId=text(15,/^ENSG[0-9]{11}$/);
const phenotypeId=text(21,/^(?:EFO|MONDO|HP|DOID|Orphanet)_[0-9]{1,12}$/);
const id:Check<string>=value=>typeof value==='string'&&UUID.test(value)&&value===value.toLowerCase()?value:fail();
const hash=text(64,/^[a-f0-9]{64}$/);
const identifier=text(200,/^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}$/);
const timestamp:Check<string>=value=>{
 const result=text(64,/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/)(value);
 if(!Number.isFinite(Date.parse(result)))fail();
 return result;
};

export function validateExternalScope(value:unknown):ExternalScope{
 const x=object(value),allowed=['target_label','phenotype_label','selected_target_id','selected_phenotype_id'];
 if(Object.keys(x).some(key=>!allowed.includes(key))||!Object.hasOwn(x,'target_label')||!Object.hasOwn(x,'phenotype_label'))fail();
 const scope:ExternalScope={target_label:label(x.target_label),phenotype_label:label(x.phenotype_label)};
 if(scope.target_label===scope.phenotype_label)fail();
 if(Object.hasOwn(x,'selected_target_id'))scope.selected_target_id=nullable(targetId)(x.selected_target_id);
 if(Object.hasOwn(x,'selected_phenotype_id'))scope.selected_phenotype_id=nullable(phenotypeId)(x.selected_phenotype_id);
 return scope;
}

const citation=shape({field:one(fields),pointer:text(512,/^\/result\/structuredContent\//),exchange_index:int(9,1),raw_sha256:hash,value_sha256:hash});
const entityFields=(entityId:Check<string>)=>({id:entityId,label:nullable(text(200,/.+/u)),provenance:list(citation,2,1)});
const selected=(entityId:Check<string>)=>shape({...entityFields(entityId),selection:one(['explicit_operator','unique_exact_label'] as const)});
const publication=shape({identifier:nullable(identifier),status:one(publicationStates),document_id:nullable(id),metadata_revision_id:nullable(id),study_ids:list(id,200)});
const score:Check<number>=value=>typeof value==='number'&&Number.isFinite(value)&&value>=0&&value<=1?value:fail();
const record=shape({id:identifier,datasource_id:identifier,datatype_id:identifier,score,target_id:targetId,phenotype_id:phenotypeId,literature:nullable(list(identifier,20)),provenance:list(citation,7,7),publications:list(publication,20,1)});
const release=shape({year:text(4,/^[0-9]{2,4}$/),month:text(2,/^(0?[1-9]|1[0-2])$/),iteration:nullable(text(30,/^[A-Za-z0-9._-]{1,30}$/))});
const context=shape({
 schema_version:one(['m15-external-v1'] as const),id,run_id:id,workspace_id:id,source:one(['Open Targets'] as const),
 request:validateExternalScope,target:nullable(selected(targetId)),phenotype:nullable(selected(phenotypeId)),
 candidates:shape({targets:list(shape(entityFields(targetId)),3),diseases:list(shape(entityFields(phenotypeId)),3)}),
 status:one(statuses),complete:one([true,false]),error_code:nullable(one(errors)),retrieved_at:nullable(timestamp),
 release:nullable(release),release_provenance:nullable(citation),contract_sha256:hash,raw_sha256:list(hash,9),payload_sha256:hash,
 pages:int(2),reported_total:nullable(int(2147483647)),returned:int(20),excluded_by_filters:int(20),records:list(record,20),cost_status:one(['unknown'] as const),
});
function distinct(items:readonly string[]){if(new Set(items).size!==items.length)fail();}

// Match the adapter's Unicode case folding without normalizing accents or punctuation.
function foldLabel(label:string){
 return Array.from(label,point=>{
  if(point==='ı')return point;
  if(point==='ẞ')return 'ss';
  const uppercase=point.toUpperCase();
  return /\p{Script=Cherokee}/u.test(point)?uppercase:uppercase.toLowerCase();
 }).join('');
}


/** Canonical provider digests are checked by the local API before browser projection. */
export function validateExternalContext(value:unknown):ExternalContext{
 const x=context(value);
 if(new TextEncoder().encode(JSON.stringify(x)).length>EXTERNAL_CONTEXT_MAX_BYTES)fail();
 if(x.complete!==(x.status==='complete'||x.status==='empty')||x.returned!==x.excluded_by_filters+x.records.length)fail();
 if(x.complete&&x.reported_total!==x.returned||x.reported_total!==null&&x.reported_total<x.returned||x.status==='empty'&&x.returned!==0)fail();
 if((x.retrieved_at===null)!==(x.raw_sha256.length===0))fail();
 distinct(x.records.map(r=>r.id));

 function assertCitations(citations:ExternalFieldCitation[],expected:readonly ExternalFieldCitation['field'][]){
  if(citations.length!==expected.length||expected.some(field=>!citations.some(c=>c.field===field)))fail();
  if(citations.some(c=>x.raw_sha256[c.exchange_index-1]!==c.raw_sha256))fail();
 }
 function assertEntities(candidates:ExternalEntity[],entity:ExternalSelection|null,requestLabel:string,requestId?:string|null){
  distinct(candidates.map(c=>c.id));
  for(const c of candidates)assertCitations(c.provenance,c.label===null?['id']:['id','label']);
  if(!entity)return;
  assertCitations(entity.provenance,entity.label===null?['id']:['id','label']);
  const candidate=candidates.find(c=>c.id===entity.id);
  if(!candidate||candidate.label!==entity.label||JSON.stringify(candidate.provenance)!==JSON.stringify(entity.provenance)||entity.label===null)fail();
  if(requestId){
   if(entity.id!==requestId||entity.selection!=='explicit_operator')fail();
  }else if(entity.selection!=='unique_exact_label'||candidates.length!==1||foldLabel(entity.label)!==foldLabel(requestLabel))fail();
 }
 assertEntities(x.candidates.targets,x.target,x.request.target_label,x.request.selected_target_id);
 assertEntities(x.candidates.diseases,x.phenotype,x.request.phenotype_label,x.request.selected_phenotype_id);
 if((x.release===null)!==(x.release_provenance===null))fail();
 if(x.release_provenance)assertCitations([x.release_provenance],['release_if_supplied']);
 for(const r of x.records){
  if(r.target_id!==x.target?.id||r.phenotype_id!==x.phenotype?.id)fail();
  assertCitations(r.provenance,recordFields);
  const rows=new Set<string>();
  for(const c of r.provenance){
   const position=/^\/result\/structuredContent\/data\/target\/evidences\/rows\/([0-9])\/(.+)$/.exec(c.pointer);
   if(!position||position[2]!==c.field.replace('.','/'))fail();
   rows.add(`${c.exchange_index}:${position[1]}`);
  }
  if(rows.size!==1)fail();
  if(r.literature)distinct(r.literature);
  const literature=r.literature?.length?r.literature:[null];
  if(r.publications.length!==literature.length||r.publications.reduce((total,p)=>total+p.study_ids.length,0)>200)fail();
  for(const [i,p] of r.publications.entries()){
   const matched=p.status==='matched',numeric=p.identifier!==null&&/^[0-9]{1,12}$/.test(p.identifier);
   if(p.identifier!==literature[i]||matched!==(p.document_id!==null)||matched!==(p.metadata_revision_id!==null)||!matched&&p.study_ids.length)fail();
   if(p.status==='missing'?p.identifier!==null:p.identifier===null||numeric===(p.status==='unsupported'))fail();
   distinct(p.study_ids);
  }
 }
 return x;
}

export function assertExternalBinding(value:ExternalContext|null|undefined,runId:string,profile:RunProfile){
 if(value&&(profile!==ENRICHED_PROFILE||value.run_id!==runId))fail();
}
