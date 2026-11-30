"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { activeJob, apiJson, canRetry, complexTableExclusionLabel, documentStates, type ImportAccepted, type ImportInput, type Job } from "../lib/ingestion";
import { DocumentDrawer } from "./document-drawer";
import { PaperLinkImport } from "./paper-link-import";
import { RemoveSourceDialog, RemovalJobs, type RemovalTarget } from "./removal";
import { createRemovalController, emptyRemovalState } from "../lib/removal";
import {captureDrawerOpener,type DrawerOpener} from "../lib/citation-drawer-focus";
import {sourceTypes} from "../lib/metadata-correction";
import {createSourceLibrary,emptyLibraryState,filteredLibrary,libraryPopulations,validLibraryYear,type LibraryFilters} from "../lib/source-library";
import {SourceIndexStatus} from "./source-index-status";
const message=(error:unknown)=>error instanceof Error?error.message:"The request could not be completed.";
const label=(value:string)=>value.replaceAll("_"," ");
const coverageLabels={full_text:"Full text",abstract_only:"Abstract only",metadata_only:"Citation only"};
export function RealLibrary(){
  const [list,setList]=useState(emptyLibraryState),library=useRef<ReturnType<typeof createSourceLibrary>|null>(null);
  const {items,cursor,filters,loading,error:listError}=list;
  const [mode,setMode]=useState<"url"|"upload"|"abstract"|"identifier">("url"),[busy,setBusy]=useState(false),[importError,setImportError]=useState("");
  const [jobId,setJobId]=useState<string|null>(null),[job,setJob]=useState<Job|null>(null),[jobError,setJobError]=useState(""),[pollRound,setPollRound]=useState(0);
  const [reusedRequest,setReusedRequest]=useState(false);
  const [document,setDocument]=useState<{id:string;opener:DrawerOpener}|null>(null);
  const searchField=useRef<HTMLInputElement>(null);
  const [confirmation,setConfirmation]=useState<{target:RemovalTarget;opener:HTMLButtonElement}|null>(null);
  const [removals,setRemovals]=useState(emptyRemovalState),[removalFocus,setRemovalFocus]=useState(0);
  const removalController=useRef<ReturnType<typeof createRemovalController>|null>(null);
  const removalPanel=useRef<HTMLElement>(null);
  const importKey=useRef<string|null>(null),lastPayload=useRef<string|null>(null);
  useEffect(()=>{
    const controller=createSourceLibrary({onChange:setList});
    library.current=controller;
    controller.refresh();
    return()=>{controller.dispose();if(library.current===controller)library.current=null;};
  },[]);
  useEffect(()=>{
    const controller=createRemovalController({onChange:setRemovals});
    removalController.current=controller;
    return ()=>{controller.dispose();if(removalController.current===controller)removalController.current=null;};
  },[]);
  useEffect(()=>{
    if(removalFocus===0)return;
    const frame=requestAnimationFrame(()=>removalPanel.current?.focus());
    return ()=>cancelAnimationFrame(frame);
  },[removalFocus]);
  const refreshRemoval=useCallback((id:string)=>void removalController.current?.refresh(id),[]);
  async function runRemoval(action:(controller:ReturnType<typeof createRemovalController>)=>Promise<unknown>){
    const controller=removalController.current;
    if(!controller)return;
    await action(controller);
    if(removalController.current!==controller)return;
    setConfirmation(null);
    setDocument(null);
    library.current?.refresh();
    setRemovalFocus(value=>value+1);
  }
  const withdrawn=new Set(removals.entries.flatMap(entry=>entry.job?.withdrawn?[entry.document_id]:[]));
  const visibleItems=items.filter(item=>!withdrawn.has(item.id));
  const isFiltered=filteredLibrary(filters);
  const invalidYear=filters.publication_year!==""&&!validLibraryYear(filters.publication_year);
  function inspect(id:string,opener:HTMLButtonElement){setDocument({id,opener:captureDrawerOpener(opener,()=>searchField.current)});}
  useEffect(()=>{try{const stored=sessionStorage.getItem("evidence-lab-import-job");if(stored&&/^[a-f0-9-]{36}$/.test(stored))setJobId(stored);}catch{}},[]);
  useEffect(()=>{if(!jobId)return;try{sessionStorage.setItem("evidence-lab-import-job",jobId);}catch{}let disposed=false,count=0;let timer:ReturnType<typeof setTimeout>;const controller=new AbortController();
    async function poll(){setJobError("");try{const next=await apiJson<Job>(`/api/jobs/${jobId}`,{signal:controller.signal});if(disposed)return;setJob(next);if(activeJob(next)){if(++count<60)timer=setTimeout(poll,2000);else setJobError("Automatic checks paused after two minutes. Check the import again to continue monitoring.");}else library.current?.refresh();}catch(error){if(!disposed)setJobError(message(error));}}
    void poll();return()=>{disposed=true;clearTimeout(timer);controller.abort();};
  },[jobId,pollRound]);
  async function start(input:ImportInput,file?:File){setBusy(true);setImportError("");const fingerprint=JSON.stringify(input)+(file?`${file.name}:${file.size}:${file.lastModified}`:"");if(lastPayload.current!==fingerprint){lastPayload.current=fingerprint;importKey.current=crypto.randomUUID();}try{let body:BodyInit;const headers:Record<string,string>={"Idempotency-Key":importKey.current??crypto.randomUUID()};if(file){const form=new FormData();form.set("metadata",JSON.stringify(input));form.set("file",file);body=form;}else{headers["Content-Type"]="application/json";body=JSON.stringify(input);}const result=await apiJson<ImportAccepted>("/api/documents",{method:"POST",headers,body});setReusedRequest(result.reused_request);setJob(null);setJobId(result.job_id);setPollRound(value=>value+1);library.current?.refresh();lastPayload.current=null;importKey.current=null;}catch(error){setImportError(message(error));}finally{setBusy(false);}}
  function submit(event:FormEvent<HTMLFormElement>){event.preventDefault();const data=new FormData(event.currentTarget);const text=(key:string)=>String(data.get(key)??"").trim();const metadata:NonNullable<ImportInput["metadata"]>={authors:[],source_type:"unknown"};for(const key of ["title","doi","pmid","pmcid"] as const)if(text(key))metadata[key]=text(key);const input:ImportInput={kind:mode,metadata};if(mode!=="identifier"){input.source_url=text("source_url");input.rights={license_label:text("license_label"),...(text("license_url")?{license_url:text("license_url")}:{}),evidence_url:text("evidence_url"),statement:text("statement"),reuse_permitted:data.get("rights_confirmed")==="on"};input.public_confirmed=data.get("public_confirmed")==="on";}if(mode==="abstract")input.abstract_text=text("abstract_text");let file:File|undefined;if(mode==="upload"){const value=data.get("file");if(!(value instanceof File)||!value.size){setImportError("Choose a readable public PDF.");return;}if(value.size>25*1024*1024){setImportError("The PDF exceeds the 25 MB limit.");return;}file=value;}if(mode==="identifier"&&!metadata.doi&&!metadata.pmid&&!metadata.pmcid){setImportError("Enter a DOI, PMID or PMCID.");return;}void start(input,file);}
  async function retry(){if(!job||!canRetry(job))return;setBusy(true);setJobError("");try{const next=await apiJson<Job>(`/api/jobs/${job.id}/retry`,{method:"POST"});setJob(next);setPollRound(value=>value+1);}catch(error){setJobError(message(error));}finally{setBusy(false);}}
  const pending=busy||!!job&&activeJob(job)&&!jobError;
  return <section className="real-library" aria-label="Public research library" data-drawer-owner="library">
    <div className="library-grid">
      <section className="library-documents" aria-labelledby="library-documents-heading">
        <div className="library-documents-heading">
          <h2 id="library-documents-heading">Your saved papers</h2>
          <a className="text-link library-add-shortcut" href="#add-source">Add a source <span aria-hidden="true">↗</span></a>
        </div>
        <p className="library-reuse-note">Saved papers stay here for future questions. Citation-only records have no paper text to search; Question shows which sources are ready.</p>
        <div className="list-toolbar">
          <label className="search-field">
            <span className="sr-only">Search saved documents</span>
            <input ref={searchField} type="search" maxLength={200} placeholder="Search saved documents" value={filters.q} onChange={event=>library.current?.setFilters({q:event.target.value})}/>
          </label>
          <label className="status-filter">Import status
            <select value={filters.status} onChange={event=>library.current?.setFilters({status:event.target.value as LibraryFilters["status"]})}>
              <option value="">All statuses</option>
              {documentStates.map(value=><option key={value} value={value}>{label(value)}</option>)}
            </select>
          </label>
          <button className="text-button" disabled={loading||invalidYear} onClick={()=>library.current?.refresh()}>Refresh</button>
        </div>
        <fieldset className="library-source-filters"><legend>Source filters</legend>
          <label>Publication year<input inputMode="numeric" maxLength={4} value={filters.publication_year} aria-invalid={invalidYear||undefined} aria-describedby={invalidYear?"library-list-error":undefined} onChange={event=>library.current?.setFilters({publication_year:event.target.value})}/></label>
          <label>Source type<select value={filters.source_type} onChange={event=>library.current?.setFilters({source_type:event.target.value as LibraryFilters["source_type"]})}>
            <option value="">Any source type</option>{sourceTypes.map(type=><option key={type} value={type}>{label(type)}</option>)}
          </select></label>
          <label>Population status<select value={filters.human_status} onChange={event=>library.current?.setFilters({human_status:event.target.value as LibraryFilters["human_status"]})}>
            <option value="">Any population</option>{libraryPopulations.map(population=><option key={population} value={population}>{population[0].toUpperCase()+population.slice(1)}</option>)}
          </select></label>
        </fieldset>
        {listError&&<div className="source-list-note" role="alert">
          <p id="library-list-error" className="validation-message">{listError}</p>
          {!invalidYear&&<button className="button secondary" onClick={()=>library.current?.refresh()}>Try loading again</button>}
        </div>}
        {loading&&<p className="source-list-note" role="status">Loading saved documents…</p>}
        {!loading&&!listError&&!visibleItems.length&&<div className="empty-state compact">
          <h3>{isFiltered?"No matching documents":"Your library is empty"}</h3>
          <p>{isFiltered?"Change the search or filters.":"Add a permitted paper or save a citation to get started."}</p>
        </div>}
        {visibleItems.length>0&&<ul className="real-document-list">{visibleItems.map(item=>{
          const title=item.metadata.title??item.metadata.doi??item.metadata.pmcid??item.metadata.pmid??"Untitled source record";
          const identifiers=[item.metadata.doi&&`DOI ${item.metadata.doi}`,item.metadata.pmid&&`PMID ${item.metadata.pmid}`,item.metadata.pmcid].filter(Boolean).join(" · ");
          const warningLabels=item.warnings.map(warning=>complexTableExclusionLabel(warning)??warning);
          return <li key={item.id}>
            <div>
              <h3>{title}</h3>
              <p className="small muted">{item.metadata.authors.slice(0,3).join(", ")||"Authors not recorded"}{item.metadata.authors.length>3?" et al.":""} · {item.metadata.publication_year??"Year not recorded"} · {label(item.metadata.source_type)}</p>
              <p className="small source-identifiers">{identifiers||"No citation identifiers recorded"}</p>
              <p className="small muted">{item.latest_version_access_level?coverageLabels[item.latest_version_access_level]:"No acquired version"} · Population {item.metadata.human_status??"unknown"}</p>
              <p className="small muted">Identity {label(item.identity_status)} · Publication status {label(item.metadata.publication_status)}</p>
              <SourceIndexStatus source={item}/>
              {warningLabels.length>0&&<p className="small validation-message">{[...new Set(warningLabels)].join(" · ")}</p>}
              {warningLabels.some((label,index)=>label!==item.warnings[index])&&<details className="small muted">
                <summary>Source warning details</summary>
                <ul>{item.warnings.map((warning,index)=><li key={index}><code>{warning}</code></li>)}</ul>
              </details>}
            </div>
            <div className="document-actions">
              <span className="pill">{label(item.state)}</span>
              <button className="text-button" data-drawer-opener={`library:source:${item.id}`} onClick={event=>inspect(item.id,event.currentTarget)} aria-label={`Inspect ${title}`}>Inspect source <span aria-hidden="true">↗</span></button>
              {item.latest_job_id&&<button className="text-button" onClick={()=>{setReusedRequest(false);setJob(null);setJobError("");setJobId(item.latest_job_id);setPollRound(value=>value+1);}} aria-label={`View import status for ${title}`}>View import status</button>}
            </div>
          </li>;
        })}</ul>}
        {(visibleItems.length>0||cursor)&&<div className="library-pagination">
          {visibleItems.length>0&&<p className="source-list-note">{visibleItems.length} document{visibleItems.length===1?"":"s"} shown. Study and participant counts are unassessed.</p>}
          {cursor&&<button className="button secondary" disabled={loading} onClick={()=>void library.current?.more()}>Load more documents</button>}
        </div>}
        <RemovalJobs state={removals} panelRef={removalPanel} onRefresh={refreshRemoval} onRetry={id=>void removalController.current?.retry(id)}
          onRecover={key=>void runRemoval(controller=>controller.recover(key))}/>
      </section>
      <div className="library-intake">
        <section className="import-panel" id="add-source" tabIndex={-1} aria-labelledby="library-import-heading">
          <h2 id="library-import-heading">Add a paper</h2>
          <p className="small muted">Add each paper once. You can reuse its prepared text for later questions.</p>
          <PaperLinkImport pending={pending} onImport={start} onLinkChange={()=>setImportError("")}/>
          <details className="manual-import"><summary>More ways to import</summary>
            <form onSubmit={submit}><label className="import-mode">Import method<select value={mode} onChange={event=>{setMode(event.target.value as typeof mode);setImportError("");}}><option value="url">Direct public XML / PDF file URL</option><option value="upload">Public PDF upload</option><option value="abstract">Abstract only</option><option value="identifier">Identifiers only</option></select></label>
              <p className="small muted">{mode==="identifier"?"Records citation identifiers only. No abstract or full text is acquired, parsed or indexed.":mode==="abstract"?"Records only the abstract you provide, with explicit coverage and provenance.":mode==="url"?"Advanced intake for a direct XML or PDF file and your own permission record. This field does not look up article pages; use Paper link above for automatic citation and license details.":"Use permitted public research content. Public access alone does not establish reuse rights. PDF uploads must be readable and no larger than 25 MB; OCR is not available."}</p>
              <div className="import-fields"><label>Title <span className="muted">(optional)</span><input name="title" maxLength={1000}/></label><label>DOI<input name="doi" placeholder="10.…" maxLength={200}/></label><label>PMID<input name="pmid" inputMode="numeric" pattern="[0-9]{1,12}" maxLength={12}/></label><label>PMCID<input name="pmcid" placeholder="PMC…" maxLength={100}/></label></div>
              {mode!=="identifier"&&<><label>{mode==="url"?"Direct public XML / PDF file URL":"Public source URL"}<input name="source_url" type="url" placeholder="https://…" required maxLength={2000}/></label>{mode==="upload"&&<label>Readable PDF (25 MB maximum)<input name="file" type="file" accept="application/pdf,.pdf" required/></label>}{mode==="abstract"&&<label>Exact abstract text<textarea name="abstract_text" rows={6} maxLength={100000} required/></label>}
                <fieldset><legend>Rights and public-source record</legend><div className="import-fields"><label>License / permission label<input name="license_label" required maxLength={200} placeholder="CC BY 4.0"/></label><label>License URL <span className="muted">(optional)</span><input name="license_url" type="url" maxLength={2000} placeholder="https://…"/></label></div><label>Reuse evidence URL<input name="evidence_url" type="url" required maxLength={2000} placeholder="https://…"/></label><label>Attribution / permission notes <span className="muted">(optional)</span><textarea name="statement" maxLength={2000} rows={2}/></label><label className="check-row"><input type="checkbox" name="public_confirmed" required/>I confirm this is public research content, with no patient or private data.</label><label className="check-row"><input type="checkbox" name="rights_confirmed" required/>I have checked the recorded license or permission and reuse is permitted.</label></fieldset></>}
              <button className="button secondary" type="submit" disabled={pending}>{busy?"Submitting…":mode==="identifier"?"Record identifiers":"Import source"}</button>
            </form>
          </details>{importError&&<p role="alert" className="validation-message">{importError}</p>}
        </section>
        {jobId&&<section className="import-job" aria-label="Import status" aria-live="polite"><div className="section-title"><h2>Import status{job?`: ${label(job.status)}`:" · checking…"}</h2>{job&&!withdrawn.has(job.document_id)&&<button className="text-button" data-drawer-opener={`library:job:${job.document_id}`} onClick={event=>inspect(job.document_id,event.currentTarget)}>Inspect source</button>}</div>{reusedRequest&&<p className="small duplicate-notice">Existing import request reused. Its source record and content were not added again.</p>}{job&&<><p className="small">Stage: <strong>{label(job.stage)}</strong> · attempt {job.attempt} of {job.max_attempts}{job.duplicate&&<span className="duplicate-notice"> · Duplicate detected: existing content/version reused.</span>}</p>{job.error_message&&<p className="validation-message">{job.error_message}</p>}<p className="small muted">Trace delivery: {job.trace_delivery_status} · <code>{job.trace_id}</code></p><details><summary>Import stages and IDs</summary><p className="small">Job <code>{job.id}</code></p><ul className="job-events">{job.events.map((event,index)=><li key={index}>{label(event.stage)} · {label(event.status)}{event.elapsed_ms!==null?` · ${Math.round(event.elapsed_ms)} ms`:""}{event.error_code?` · ${event.error_code}`:""}</li>)}</ul></details>{canRetry(job)&&<button className="button secondary" disabled={busy} onClick={()=>void retry()}>Retry failed import</button>}</>}{jobError&&<p role="alert" className="validation-message">{jobError}</p>}{(!job||jobError)&&<button className="text-button" onClick={()=>setPollRound(value=>value+1)}>Check import again</button>}</section>}
      </div>
    </div>
    <div className="library-next">
      <p className="small muted">Open a saved source to inspect its exact version and prepare eligible passages for a review.</p>
      <Link href="/question" className="button primary">Start a question <span className="action-arrow" aria-hidden="true">→</span></Link>
    </div>
    <DocumentDrawer documentId={document?.id??null} opener={document?.opener??null} onClose={()=>setDocument(null)}
      onRemove={(target,opener)=>setConfirmation({target,opener})} onMetadataChanged={updated=>library.current?.updateDocument(updated)}/>
    {confirmation&&<RemoveSourceDialog target={confirmation.target} opener={confirmation.opener} busy={removals.busy!==null}
      onCancel={()=>setConfirmation(null)} onConfirm={input=>void runRemoval(controller=>controller.confirm(input))}/>}
  </section>;
}
