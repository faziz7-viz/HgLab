"use client";

import {useEffect,useId,useRef,useState,type FormEvent} from "react";
import {annotationLines,reviewedAnnotationFields,type CurrentSourceMetadata,type DocumentSummary} from "../lib/ingestion";
import {applyCitationFields,createMetadataCorrection,emptyCorrection,MAX_ANNOTATIONS,MAX_ANNOTATION_LENGTH,MAX_REASON_LENGTH,publicationStatuses,sourceTypes,uncertainCorrection,type PendingCorrections} from "../lib/metadata-correction";

const sourceTypeLabels={primary_research:"Primary research",review:"Review",abstract:"Abstract",supplement:"Supplement",unknown:"Unknown"};
const statusLabels={not_checked:"Not checked",no_notice_in_checked_record:"No notice in checked record",correction_notice:"Correction notice",retraction_notice:"Retraction notice",expression_of_concern:"Expression of concern"};

function localTime(iso:string|null){
  if(!iso)return "";
  const date=new Date(iso);
  return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,19);
}

type EditorProps={documentId:string;revision:string;metadata:CurrentSourceMetadata;pending:PendingCorrections;onCancel:()=>void;onReload:(signal:AbortSignal)=>Promise<string>;onFinish:(saved:boolean)=>void};
function MetadataEditor({documentId,revision,metadata,pending,onCancel,onReload,onFinish}:EditorProps){
  const titleId=useId();
  const heading=useRef<HTMLHeadingElement>(null),alert=useRef<HTMLParagraphElement>(null),refreshButton=useRef<HTMLButtonElement>(null);
  const controller=useRef<ReturnType<typeof createMetadataCorrection>|null>(null);
  const reloadRequest=useRef<AbortController|null>(null);
  const editedCitation=useRef(new Set<string>());
  const [action,setAction]=useState(()=>pending.has(documentId)?uncertainCorrection:emptyCorrection),[formError,setFormError]=useState(""),[refreshError,setRefreshError]=useState("");
  const [reloading,setReloading]=useState(false),[canDiscard,setCanDiscard]=useState(false);
  const [publicationStatus,setPublicationStatus]=useState(metadata.publication_status);
  const initialCheckedTime=localTime(metadata.status_checked_at);
  const [checkedTime,setCheckedTime]=useState(initialCheckedTime),[checkNote,setCheckNote]=useState(metadata.status_check_note??"");

  useEffect(()=>{
    const editor=createMetadataCorrection({documentId,pending,onChange:setAction});
    controller.current=editor;
    heading.current?.focus();
    return()=>{editor.dispose();reloadRequest.current?.abort();};
  },[documentId,pending]);
  useEffect(()=>{
    if(action.status==="error"||action.status==="uncertain"||formError||refreshError)alert.current?.focus();
    else if(action.status==="stale"&&!reloading)refreshButton.current?.focus();
  },[action,formError,refreshError,reloading]);

  async function loadCurrent(saved:boolean){
    if(reloadRequest.current)return;
    const operation=new AbortController();
    reloadRequest.current=operation;
    setReloading(true);setRefreshError("");setCanDiscard(false);
    try{
      const latest=await onReload(AbortSignal.any([operation.signal,AbortSignal.timeout(15000)]));
      if(operation.signal.aborted)return;
      if(controller.current?.observe(latest))onFinish(saved);
      else{
        setCanDiscard(true);
        setRefreshError("The current revision is unchanged. Retry to check the save or discard the local draft. An earlier save may still finish.");
      }
    }catch(cause){
      if(!operation.signal.aborted)setRefreshError(cause instanceof Error?cause.message:"The current metadata could not be loaded.");
    }finally{
      reloadRequest.current=null;
      if(!operation.signal.aborted)setReloading(false);
    }
  }

  async function retry(){
    setRefreshError("");setCanDiscard(false);
    const receipt=await controller.current?.retry();
    if(receipt)await loadCurrent(true);
  }

  function changePublicationStatus(status:CurrentSourceMetadata["publication_status"]){
    setPublicationStatus(status);
    setCheckedTime(status===metadata.publication_status?initialCheckedTime:"");
    setCheckNote(status===metadata.publication_status?metadata.status_check_note??"":"");
  }

  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(!controller.current)return;
    setFormError("");
    const data=new FormData(event.currentTarget);
    const value=(key:string)=>String(data.get(key)??"").trim();
    const next:CurrentSourceMetadata={
      ...applyCitationFields(metadata,data,editedCitation.current),publication_status:publicationStatus,
      human_status:(value("human_status")||null) as CurrentSourceMetadata["human_status"],
    };
    for(const [key] of reviewedAnnotationFields)next[key]=annotationLines(String(data.get(key)??""));
    const statusChanged=publicationStatus!==metadata.publication_status;
    const checkChanged=statusChanged||checkedTime!==initialCheckedTime||checkNote!==(metadata.status_check_note??"");
    if(publicationStatus==="not_checked"&&statusChanged){
      next.status_checked_at=null;next.status_check_note=null;
    }else if(publicationStatus!=="not_checked"&&checkChanged){
      if(!checkedTime||!Number.isFinite(Date.parse(checkedTime))){
        setFormError("Enter the local time when you checked the publication status.");return;
      }
      if(!checkNote.trim()){
        setFormError("Describe where you checked the publication status.");return;
      }
      const originalTime=metadata.status_checked_at;
      next.status_checked_at=checkedTime===initialCheckedTime&&originalTime&&/(?:Z|[+-]\d\d:\d\d)$/.test(originalTime)?originalTime:new Date(checkedTime).toISOString();
      next.status_check_note=checkNote.trim();
    }
    if(JSON.stringify(next)===JSON.stringify(metadata)){
      setFormError("Change at least one current metadata field.");return;
    }
    const receipt=await controller.current.submit({expected_metadata_revision_id:revision,reason:value("reason"),metadata:next},data.get("source_checked")==="on");
    if(receipt)await loadCurrent(true);
  }

  const unsettled=action.status==="saved"||action.status==="stale"||action.status==="uncertain";
  const saving=action.status==="saving",statusChanged=publicationStatus!==metadata.publication_status;
  const error=refreshError||formError||action.message;
  return <form className="metadata-edit" aria-labelledby={titleId} onSubmit={event=>void submit(event)}>
    <h4 id={titleId} ref={heading} tabIndex={-1}>Correct current metadata</h4>
    <div hidden={unsettled}>
      <p className="small muted">Check each change against the source record. Leave missing annotations blank.</p>
      <fieldset disabled={saving||unsettled} onChange={event=>{
        const field:EventTarget=event.target;
        if(field instanceof HTMLInputElement||field instanceof HTMLTextAreaElement||field instanceof HTMLSelectElement)editedCitation.current.add(field.name);
      }}>
        <legend>Citation</legend>
        <label>Title<textarea name="title" rows={2} maxLength={2000} defaultValue={metadata.title??""}/></label>
        <label>Authors, one per line<textarea name="authors" rows={2} maxLength={300150} defaultValue={metadata.authors.join("\n")}/></label>
        <div className="metadata-field-pair">
          <label>Publication year<input type="number" name="publication_year" min={1600} max={2200} step={1} defaultValue={metadata.publication_year??""}/></label>
          <label>Source type<select name="source_type" defaultValue={metadata.source_type}>{sourceTypes.map(type=><option key={type} value={type}>{sourceTypeLabels[type]}</option>)}</select></label>
          <label>DOI<input name="doi" maxLength={400} defaultValue={metadata.doi??""}/></label>
          <label>PMID<input name="pmid" inputMode="numeric" pattern="[0-9]{1,12}" maxLength={12} defaultValue={metadata.pmid??""}/></label>
          <label>PMCID<input name="pmcid" maxLength={200} defaultValue={metadata.pmcid??""}/></label>
          <label>Canonical URL<input name="canonical_url" inputMode="url" maxLength={4000} defaultValue={metadata.canonical_url??""}/></label>
        </div>
      </fieldset>
      <fieldset disabled={saving||unsettled}>
        <legend>Publication status</legend>
        <label>Checked status<select value={publicationStatus} onChange={event=>changePublicationStatus(event.target.value as CurrentSourceMetadata["publication_status"])}>{publicationStatuses.map(status=><option key={status} value={status}>{statusLabels[status]}</option>)}</select></label>
        {publicationStatus!=="not_checked"&&<>
          <label>Checked at (local time)<input type="datetime-local" step={1} required={statusChanged} value={checkedTime} onChange={event=>setCheckedTime(event.target.value)}/></label>
          <label>Publication status check note<textarea rows={2} maxLength={3000} required={statusChanged} value={checkNote} onChange={event=>setCheckNote(event.target.value)}/></label>
        </>}
      </fieldset>
      <fieldset disabled={saving||unsettled}>
        <legend>Reviewed annotations</legend>
        <p className="small muted">Enter one value per line, up to {MAX_ANNOTATIONS} values of {MAX_ANNOTATION_LENGTH} characters per field.</p>
        <label>Population status<select name="human_status" defaultValue={metadata.human_status??""}><option value="">Unknown</option><option value="human">Human</option><option value="nonhuman">Nonhuman</option></select></label>
        <div className="metadata-field-pair">{reviewedAnnotationFields.map(([key,label])=><label key={key}>{label}<textarea name={key} rows={2} maxLength={MAX_ANNOTATIONS*(2*MAX_ANNOTATION_LENGTH+1)} defaultValue={metadata[key].join("\n")}/></label>)}</div>
      </fieldset>
      <fieldset disabled={saving||unsettled}>
        <legend>Record this correction</legend>
        <label>Correction reason<textarea name="reason" rows={3} maxLength={2*MAX_REASON_LENGTH} required/></label>
        <label className="metadata-check"><input type="checkbox" name="source_checked" required/>I checked the changes against the source record.</label>
      </fieldset>
    </div>
    {error&&<p ref={alert} role="alert" tabIndex={-1} className="validation-message">{error}</p>}
    {saving&&<p role="status" className="small">Saving metadata correction…</p>}
    {reloading&&<p role="status" className="small">Loading the current revision…</p>}
    {action.status==="saved"&&!reloading&&<p role="status" className="small">The correction was saved. Load the current revision to see it.</p>}
    <div className="metadata-actions">
      <button type="button" className="quiet" disabled={saving||reloading} onClick={onCancel}>{unsettled?"Close correction":"Cancel correction"}</button>
      {action.status==="uncertain"&&<button type="button" className="button secondary" disabled={reloading} onClick={()=>void retry()}>Retry same correction</button>}
      {unsettled?<button type="button" ref={refreshButton} className="button secondary" disabled={reloading} onClick={()=>void loadCurrent(action.status==="saved")}>Load latest metadata</button>:<button type="submit" className="button secondary" disabled={saving}>Save metadata correction</button>}
      {action.status==="uncertain"&&canDiscard&&<button type="button" className="quiet" onClick={()=>{if(controller.current?.discard())onFinish(false);}}>Discard local correction</button>}
    </div>
  </form>;
}

export function MetadataCorrection({source,pending,onReload}: {source:DocumentSummary;pending:PendingCorrections;onReload:(signal:AbortSignal)=>Promise<string>}){
  const [editing,setEditing]=useState(false),[notice,setNotice]=useState("");
  const opener=useRef<HTMLButtonElement>(null);
  const revision=source.metadata_revision_id;
  if(!revision)return null;
  function close(message=""){
    setEditing(false);setNotice(message);
    requestAnimationFrame(()=>opener.current?.focus());
  }
  return <>
    {notice&&<p role="status" className="inline-note small">{notice}</p>}
    {editing?<MetadataEditor documentId={source.id} revision={revision} metadata={source.metadata} pending={pending} onCancel={()=>close()} onReload={onReload} onFinish={saved=>close(saved?"Metadata correction saved. Prepare a new snapshot in Question to use the current metadata.":"Latest metadata loaded. Check the current values before starting another correction.")}/>:<button ref={opener} type="button" className="text-button" onClick={()=>{setEditing(true);setNotice("");}}>{pending.has(source.id)?"Resolve metadata correction…":"Correct current metadata…"}</button>}
  </>;
}
