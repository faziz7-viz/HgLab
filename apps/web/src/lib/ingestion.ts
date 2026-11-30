export type SourceMetadata = {
  title: string|null; authors: string[]; publication_year:number|null; doi:string|null; pmid:string|null; pmcid:string|null; canonical_url:string|null;
  source_type:"primary_research"|"review"|"abstract"|"supplement"|"unknown";
  publication_status:"not_checked"|"no_notice_in_checked_record"|"correction_notice"|"retraction_notice"|"expression_of_concern";
  status_checked_at:string|null; status_check_note:string|null;
};
export const reviewedAnnotationFields = [
  ["target_ids", "Target identifiers"],
  ["phenotype_ids", "Phenotype identifiers"],
  ["ancestries", "Ancestry values"],
  ["variant_ids", "Variant identifiers"],
  ["study_types", "Study types"],
] as const;
export type AnnotationList = typeof reviewedAnnotationFields[number][0];
export function annotationLines(text:string){
  return text.split(/\r?\n/).filter(line=>line.trim()!==""||/\p{C}/u.test(line));
}
export type ReviewedMetadata = Record<AnnotationList,string[]> & {human_status:"human"|"nonhuman"|null};
export type CurrentSourceMetadata = SourceMetadata & ReviewedMetadata;
export type Rights = {license_label:string;license_url:string|null;evidence_url:string|null;statement:string;reuse_permitted:boolean};
export type PaperLookup={lookup_id:string;input_url:string;metadata:SourceMetadata;rights:Rights;source_url:string|null;availability:"full_text_candidate"|"citation_only"|"rights_review";checked_at:string;expires_at:string;provider_url:string;warnings:string[]};
export type RightsProvenance={asserted:Rights;observed_license_label:string|null;observed_license_url:string|null;status:"recorded"|"review_required"};
export const documentStates=["received","parsed","needs_review","quarantined","failed"] as const;
export const documentAccessLevels=["full_text","abstract_only","metadata_only"] as const;
export const indexStates=["not_started","sync_pending","indexed","failed"] as const;
export type DocumentState=typeof documentStates[number];
export type DocumentAccessLevel=typeof documentAccessLevels[number];
export type DocumentSummary={id:string;workspace_id:string;metadata:CurrentSourceMetadata;identity_status:"verified"|"unverified"|"needs_review";state:DocumentState;warnings:string[];created_at:string;indexing_status:typeof indexStates[number];last_indexed_version_id:string|null;latest_version_id:string|null;latest_version_access_level:DocumentAccessLevel|null;latest_job_id:string|null;metadata_revision_id:string|null};
export type Version={metadata:SourceMetadata;metadata_provenance:{submitted:SourceMetadata;extracted:SourceMetadata;conflicts:string[];rights:RightsProvenance|null;lookup?:PaperLookup|null};id:string;workspace_id:string;document_id:string;content_hash:string;artifact_uri:string;acquired_at:string;source_url:string|null;access_level:DocumentAccessLevel;rights:Rights;rights_status:"recorded"|"review_required";parser_version:string;parse_status:string;warnings:string[];supplements:{label:string;href:string;acquired:false}[];metadata_revision_id:string|null;parsed_artifact_hash:string|null;raw_text_hash:string|null};
export type DocumentDetail={document:DocumentSummary;versions:Version[]};
export type Span={id:string;workspace_id:string;document_version_id:string;parsed_artifact_hash:string;section_path:string[];kind:"paragraph"|"abstract"|"caption"|"table"|"heading";paragraph_id:string|null;page_label:string|null;table_id:string|null;char_start:number;char_end:number;raw_text:string;normalized_text:string;normalized_text_hash:string;locator_quality:"section_paragraph"|"page"|"abstract"|"metadata_only";table_rows:string[][]|null};
export type Page<T>={items:T[];next_cursor:string|null};
export type Job={id:string;document_id:string;status:"received"|"running"|"succeeded"|"needs_review"|"quarantined"|"failed";stage:string;attempt:number;max_attempts:number;retryable:boolean;error_code:string|null;error_message:string|null;trace_id:string;trace_delivery_status:"disabled"|"pending"|"submitted"|"failed";duplicate:boolean;version_id:string|null;events:{stage:string;status:string;started_at:string;ended_at:string|null;elapsed_ms:number|null;error_code:string|null}[]};
export type ImportAccepted={document_id:string;job_id:string;status:Job["status"];status_url:string;reused_request:boolean};
export type ImportInput={kind:"url"|"upload"|"abstract"|"identifier"|"preset";source_url?:string;metadata?:Partial<SourceMetadata>;rights?:Partial<Rights>;public_confirmed?:boolean;abstract_text?:string;preset_id?:"hsd17b13-first";lookup_id?:string};
export type ApiError={code:string;message:string;request_id:string;retryable:boolean};
export class SourceRequestError extends Error {
  readonly code: string | undefined;
  readonly status: number;
  constructor(error: Partial<ApiError>, status: number) {
    super(`${error.message??"The request could not be completed."}${error.request_id?` Reference: ${error.request_id}`:""}`);
    this.code=error.code;
    this.status=status;
  }
}
export function complexTableExclusionLabel(warning: string): string | undefined {
  if (/^complex_table:.+:quantitative_extraction_excluded$/.test(warning)) {
    return "Complex tables need manual review. Their numbers are excluded from automatic extraction.";
  }
}
export function safeSourceUrl(value:string|null|undefined):string|null {try {const url=new URL(value??"");return url.protocol==="https:"&&!url.username&&!url.password?url.href:null;}catch{return null;}}
export function canRetry(job:Job):boolean {return job.status==="failed"&&job.retryable&&job.attempt<job.max_attempts;}
export function activeJob(job:Job):boolean {return job.status==="received"||job.status==="running";}
export async function apiJson<T>(url:string,init?:RequestInit):Promise<T>{
  const response=await fetch(url,{...init,cache:"no-store",signal:init?.signal??AbortSignal.timeout(15000)});
  const data=await response.json();
  if(!response.ok)throw new SourceRequestError(data as ApiError,response.status);
  return data as T;
}
