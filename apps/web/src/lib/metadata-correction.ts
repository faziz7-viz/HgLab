import {apiJson,reviewedAnnotationFields,SourceRequestError,type CurrentSourceMetadata,type ReviewedMetadata,type SourceMetadata} from "./ingestion.ts";
import {SECRET,UUID,object} from "./retrieval-validation.ts";
import {casefoldFilterValue} from "./hybrid-validation.ts";

export const sourceTypes = ["primary_research","review","abstract","supplement","unknown"] as const;
export const publicationStatuses = ["not_checked","no_notice_in_checked_record","correction_notice","retraction_notice","expression_of_concern"] as const;
export const MAX_ANNOTATIONS=20,MAX_ANNOTATION_LENGTH=100,MAX_REASON_LENGTH=1000;
const annotationKeys=reviewedAnnotationFields.map(([key])=>key);
const reviewedKeys=["human_status",...annotationKeys];
const citationKeys=["title","authors","publication_year","doi","pmid","pmcid","canonical_url","source_type","publication_status","status_checked_at","status_check_note"];

export type MetadataCorrection = {expected_metadata_revision_id:string;reason:string;metadata:CurrentSourceMetadata};
export type MetadataReceipt = {document_id:string;previous_metadata_revision_id:string;metadata_revision_id:string};
export type CorrectionState = {status:"idle"|"saving"|"saved"|"stale"|"error"|"uncertain";message:string};
export const emptyCorrection:CorrectionState={status:"idle",message:""};
export const uncertainCorrection:CorrectionState={status:"uncertain",message:"The save could not be confirmed. Retry the same correction to check its outcome or load the latest metadata."};
type PendingCorrection = {body:string;key:string;expectedRevision:string};
export type PendingCorrections = Map<string,PendingCorrection>;

function exact(value:unknown,keys:string[]):Record<string,unknown>{
  const input=object(value);
  if(Object.keys(input).length!==keys.length||keys.some(key=>!Object.hasOwn(input,key)))throw Error("The source metadata fields are incomplete or contain unexpected data.");
  return input;
}
function text(value:unknown,max:number,message:string,allowBlank=false):string{
  if(typeof value!=="string"||!allowBlank&&!value.trim()||Array.from(value).length>max||SECRET.test(value)||value.includes("\0"))throw Error(message);
  return value;
}
function optionalText(value:unknown,max:number,label:string,allowBlank=false){
  return value===null?null:text(value,max,`${label} accepts up to ${max.toLocaleString()} characters.`,allowBlank);
}
function choice<T>(value:unknown,choices:readonly T[],message:string):T{
  if(!choices.includes(value as T))throw Error(message);
  return value as T;
}
function identifier(value:unknown):string{
  if(typeof value!=="string"||!UUID.test(value))throw Error("Choose a saved source metadata revision.");
  return value;
}

export function validateReviewedMetadata(value:unknown,allowLegacy=false):ReviewedMetadata{
  const input=object(value);
  const absent=allowLegacy&&reviewedKeys.every(key=>!Object.hasOwn(input,key));
  const humanStatus=absent?null:choice(input.human_status,["human","nonhuman",null] as const,"Choose a population status.");
  const lists=Object.fromEntries(reviewedAnnotationFields.map(([key,label])=>{
    const items:unknown=absent?[]:input[key];
    const message=`${label} accepts up to ${MAX_ANNOTATIONS} values of ${MAX_ANNOTATION_LENGTH} characters each.`;
    if(!Array.isArray(items)||items.length>MAX_ANNOTATIONS)throw Error(message);
    return [key,items.map(item=>{
      const original=text(item,MAX_ANNOTATION_LENGTH,message);
      const trimmed=original.trim();
      if(/\p{C}/u.test(original)||Array.from(casefoldFilterValue(trimmed)).length>MAX_ANNOTATION_LENGTH)throw Error(message);
      return trimmed;
    })];
  })) as Record<typeof annotationKeys[number],string[]>;
  return {human_status:humanStatus,...lists};
}

export function validateMetadataCorrection(value:unknown):MetadataCorrection{
  const input=exact(value,["expected_metadata_revision_id","reason","metadata"]);
  const m=exact(input.metadata,[...citationKeys,...reviewedKeys]);
  const year=m.publication_year;
  if(year!==null&&(typeof year!=="number"||!Number.isInteger(year)||year<1600||year>2200))throw Error("Enter a whole publication year from 1600 through 2200.");
  if(!Array.isArray(m.authors)||m.authors.length>150)throw Error("Enter up to 150 authors, one per line.");
  const canonical=optionalText(m.canonical_url,2000,"Canonical URL");
  if(canonical!==null){
    const message="Enter a public HTTPS citation URL.";
    let url:URL;
    try{url=new URL(canonical);}catch{throw Error(message);}
    if(url.protocol!=="https:"||url.username||url.password||url.port&&url.port!=="443")throw Error(message);
  }
  const checkedAt=m.status_checked_at;
  // The API checks the timezone for changed publication checks against the current revision.
  if(checkedAt!==null&&(typeof checkedAt!=="string"||!/^\d{4}-\d\d-\d\dT/.test(checkedAt)||!Number.isFinite(Date.parse(checkedAt))))throw Error("Enter the time when you checked the publication status.");
  const citation:SourceMetadata={
    title:optionalText(m.title,1000,"Title"),authors:m.authors.map(author=>text(author,1000,"Each author name accepts up to 1,000 characters.",true)),
    publication_year:year,doi:optionalText(m.doi,200,"DOI"),pmid:optionalText(m.pmid,12,"PMID"),pmcid:optionalText(m.pmcid,200,"PMCID"),canonical_url:canonical,
    source_type:choice(m.source_type,sourceTypes,"Choose a source type."),publication_status:choice(m.publication_status,publicationStatuses,"Choose a publication status."),
    status_checked_at:checkedAt,status_check_note:optionalText(m.status_check_note,1500,"Publication status check note",true),
  };
  return {
    expected_metadata_revision_id:identifier(input.expected_metadata_revision_id),
    reason:text(typeof input.reason==="string"?input.reason.trim():input.reason,MAX_REASON_LENGTH,"Enter a correction reason of up to 1,000 characters."),
    metadata:{...citation,...validateReviewedMetadata(m)},
  };
}

/** Native form controls can normalize whitespace even when their values were never edited. */
export function applyCitationFields(metadata:CurrentSourceMetadata,data:FormData,edited:ReadonlySet<string>):CurrentSourceMetadata{
  const next={...metadata};
  const value=(key:string)=>String(data.get(key)??"").trim();
  for(const key of ["title","doi","pmid","pmcid","canonical_url"] as const){
    if(edited.has(key))next[key]=value(key)||null;
  }
  if(edited.has("authors"))next.authors=value("authors").split(/\r?\n/).map(author=>author.trim()).filter(Boolean);
  if(edited.has("publication_year"))next.publication_year=value("publication_year")?Number(value("publication_year")):null;
  if(edited.has("source_type"))next.source_type=choice(value("source_type"),sourceTypes,"Choose a source type.");
  return next;
}

export function validateMetadataReceipt(value:unknown,documentId:string,previousRevision:string):MetadataReceipt{
  const input=exact(value,["document_id","previous_metadata_revision_id","metadata_revision_id"]);
  const revision=identifier(input.metadata_revision_id);
  if(input.document_id!==documentId||input.previous_metadata_revision_id!==previousRevision||revision===previousRevision)throw Error("The correction receipt does not match the source metadata revision.");
  return {document_id:documentId,previous_metadata_revision_id:previousRevision,metadata_revision_id:revision};
}

export function createMetadataCorrection({documentId,pending=new Map(),onChange,request=apiJson}: {
  documentId:string;pending?:PendingCorrections;onChange:(state:CorrectionState)=>void;request?:(path:string,init:RequestInit)=>Promise<unknown>;
}){
  const controller=new AbortController();
  let state=pending.has(documentId)?uncertainCorrection:emptyCorrection;
  let observedUnchanged=false;
  function publish(status:CorrectionState["status"],message=""){
    if(!controller.signal.aborted){state={status,message};onChange(state);}
  }
  async function submit(input:MetadataCorrection,sourceChecked:boolean):Promise<MetadataReceipt|null>{
    if(controller.signal.aborted||pending.has(documentId)||["saving","saved","stale"].includes(state.status))return null;
    if(!sourceChecked){publish("error","Confirm that you checked the changed fields against the source record.");return null;}
    let correction:MetadataCorrection;
    try{correction=validateMetadataCorrection(input);}catch(cause){publish("error",(cause as Error).message);return null;}
    const operation={body:JSON.stringify(correction),key:crypto.randomUUID(),expectedRevision:correction.expected_metadata_revision_id};
    pending.set(documentId,operation);
    return send(operation);
  }
  async function send({body,key,expectedRevision}:PendingCorrection):Promise<MetadataReceipt|null>{
    if(controller.signal.aborted)return null;
    observedUnchanged=false;
    publish("saving");
    try{
      const response=await request(`/api/documents/${documentId}`,{method:"PATCH",body,headers:{"Content-Type":"application/json","Idempotency-Key":key},signal:AbortSignal.any([controller.signal,AbortSignal.timeout(15000)])});
      if(controller.signal.aborted)return null;
      const receipt=validateMetadataReceipt(response,documentId,expectedRevision);
      pending.delete(documentId);
      publish("saved");return receipt;
    }catch(cause){
      if(controller.signal.aborted)return null;
      if(cause instanceof SourceRequestError&&cause.status<500&&cause.code!=="IDEMPOTENCY_CONFLICT"){
        pending.delete(documentId);
        if(cause.status===409&&cause.code==="METADATA_REVISION_CONFLICT")publish("stale","The current metadata changed after you opened the editor. Load the latest revision before making a new correction.");
        else publish("error",cause.message);
      }else{
        publish("uncertain",uncertainCorrection.message);
      }
      return null;
    }
  }
  return {
    submit,
    async retry(){
      const operation=pending.get(documentId);
      return state.status==="uncertain"&&operation?send(operation):null;
    },
    observe(revision:string){
      const operation=pending.get(documentId);
      if(state.status!=="uncertain"||!operation)return true;
      if(operation.expectedRevision===revision){observedUnchanged=true;return false;}
      pending.delete(documentId);return true;
    },
    discard(){
      if(controller.signal.aborted||state.status!=="uncertain"||!observedUnchanged)return false;
      pending.delete(documentId);publish("idle");return true;
    },
    dispose:()=>controller.abort(),
  };
}
