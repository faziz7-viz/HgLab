"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { apiJson, safeSourceUrl, type ImportInput, type PaperLookup } from "../lib/ingestion";
import { createPaperLinkLookup, emptyPaperLookup, paperLinkImportInput } from "../lib/paper-link-import";

const exampleUrl="https://doi.org/10.1007/s12072-021-10200-y";
type Props={pending:boolean;onImport:(input:ImportInput)=>Promise<void>;onLinkChange:()=>void};

export function PaperLinkImport({pending,onImport,onLinkChange}:Props){
  const [lookup,setLookup]=useState(emptyPaperLookup);
  const controller=useRef<ReturnType<typeof createPaperLinkLookup>|null>(null);
  const input=useRef<HTMLInputElement>(null);
  useEffect(()=>{
    const current=createPaperLinkLookup((url,signal)=>apiJson<PaperLookup>("/api/sources/lookup",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({url}),signal}),setLookup);
    controller.current=current;
    return()=>{current.dispose();controller.current=null;};
  },[]);
  function changeLink(value:string){controller.current?.updateUrl(value);onLinkChange();}
  function refresh(){controller.current?.retry();onLinkChange();}
  const checking=lookup.status==="waiting"||lookup.status==="loading";
  return <div className="paper-link-import">
    <p className="small muted">Paste a DOI, PubMed, PMC or Europe PMC article link. Citation details and any available license evidence fill in automatically for your review.</p>
    <label className="paper-link-label">Paper link
      <input ref={input} name="paper_link" type="url" value={lookup.url} onChange={event=>changeLink(event.target.value)} maxLength={2000} placeholder={exampleUrl} aria-describedby="paper-link-help paper-lookup-status" autoComplete="off" spellCheck={false}/>
    </label>
    <div className="paper-link-tools"><p id="paper-link-help" className="small muted">Use a complete https:// link. Publisher pages can be entered using their DOI link.</p><button type="button" className="text-button" onClick={()=>{changeLink(exampleUrl);input.current?.focus();}}>Use HSD17B13 example</button></div>
    <div id="paper-lookup-status" role="status" aria-live="polite" className="paper-lookup-status small">
      {lookup.status==="idle"&&"Paste a link to start. Looking up a paper does not add it to your Library."}
      {lookup.status==="invalid"&&"Enter a complete HTTPS paper link without a username or password."}
      {lookup.status==="waiting"&&"Preparing to look up this paper…"}
      {lookup.status==="loading"&&"Finding citation details and checking available license evidence…"}
      {lookup.status==="ready"&&"Paper details found. Review the filled fields below before importing."}
    </div>
    {lookup.status==="error"&&<p role="alert" className="validation-message">{lookup.error}</p>}
    {(lookup.status==="error"||lookup.status==="ready")&&<button className="text-button lookup-retry" type="button" disabled={checking} onClick={refresh}>{lookup.status==="error"?"Retry paper lookup":"Refresh paper details"}</button>}
    {lookup.preview&&<PaperReview key={lookup.preview.lookup_id} preview={lookup.preview} pending={pending} onImport={onImport} onRefresh={refresh}/>}
  </div>;
}

function SourceLink({url,label}:{url:string|null;label?:string}){
  const safe=safeSourceUrl(url);
  return safe?<a href={safe} target="_blank" rel="noreferrer">{label??url} <span aria-hidden="true">↗</span></a>:<span className="muted">Not found</span>;
}

function PaperReview({preview,pending,onImport,onRefresh}:{preview:PaperLookup;pending:boolean;onImport:Props["onImport"];onRefresh:()=>void}){
  const [title,setTitle]=useState(preview.metadata.title??"");
  const [authors,setAuthors]=useState(preview.metadata.authors.join("\n"));
  const [year,setYear]=useState(String(preview.metadata.publication_year??""));
  const [publicConfirmed,setPublicConfirmed]=useState(false),[rightsConfirmed,setRightsConfirmed]=useState(false),[error,setError]=useState("");
  const fullText=preview.availability==="full_text_candidate"&&!!preview.source_url;
  const changed=title!==(preview.metadata.title??"")||authors!==preview.metadata.authors.join("\n")||year!==String(preview.metadata.publication_year??"");
  const expired=Date.parse(preview.expires_at)<=Date.now();
  async function submit(event:FormEvent<HTMLFormElement>){
    event.preventDefault();setError("");
    const submitter=(event.nativeEvent as SubmitEvent).submitter;
    const mode=submitter instanceof HTMLButtonElement&&submitter.value==="full_text"?"full_text":"citation_only";
    try{
      const editedAuthors=authors.split("\n").map(author=>author.trim()).filter(Boolean);
      if(editedAuthors.length>150)throw new Error("Keep the author list to 150 names or fewer.");
      const payload=paperLinkImportInput(preview,mode,{title:title.trim()||null,authors:editedAuthors,publication_year:year?Number(year):null},publicConfirmed,rightsConfirmed);
      await onImport(payload);
    }catch(caught){setError(caught instanceof Error?caught.message:"This paper could not be submitted.");}
  }
  return <form className="paper-review" onSubmit={submit}>
    <div className="paper-review-heading"><h3>Review paper details</h3><span className="pill">{fullText?"Full text candidate":preview.availability==="rights_review"?"Reuse rights need review":"Citation only"}</span></div>
    <p className="small muted">Fields below come from the source record. You can correct the title, authors and year; corrections are saved as your submitted citation.</p>
    <label>Title<input name="lookup_title" value={title} onChange={event=>setTitle(event.target.value)} placeholder="Not found" maxLength={1000}/></label>
    <div className="import-fields paper-citation-fields">
      <label>Authors <span className="muted">(one per line)</span><textarea name="lookup_authors" value={authors} onChange={event=>setAuthors(event.target.value)} rows={3} maxLength={30000} placeholder="Not found"/></label>
      <label>Publication year<input name="lookup_year" type="number" min={1600} max={2200} value={year} onChange={event=>setYear(event.target.value)} placeholder="Not found"/></label>
    </div>
    <div className="import-fields paper-identifiers"><label>DOI<input readOnly value={preview.metadata.doi??""} placeholder="Not found" aria-describedby="paper-identifier-help"/></label><label>PMID<input readOnly value={preview.metadata.pmid??""} placeholder="Not found"/></label><label>PMCID<input readOnly value={preview.metadata.pmcid??""} placeholder="Not found"/></label></div>
    <p id="paper-identifier-help" className="small muted">DOI identifies the publication; PMID identifies its PubMed record; PMCID identifies its PMC article. These identifiers stay tied to this lookup. Use manual intake for another citation.</p>
    {changed&&<p className="small paper-citation-edited">Citation edits will be recorded as user supplied and checked against the acquired source.</p>}
    <p className="small paper-lookup-provenance">Metadata source: <SourceLink url={preview.provider_url} label="Europe PMC record"/> · Checked <time dateTime={preview.checked_at}>{new Date(preview.checked_at).toLocaleString()}</time></p>
    {preview.warnings.length>0&&<ul className="small paper-lookup-warnings">{preview.warnings.map((warning,index)=><li key={index}>{warning}</li>)}</ul>}
    <fieldset className="paper-rights"><legend>Detected license and permission evidence</legend>
      <p className="small muted">Detected evidence is not approval. Review the linked terms before confirming permission. For custom permission evidence, use manual intake below.</p>
      <div className="import-fields"><label>License / permission label<input readOnly value={preview.rights.license_label} placeholder="Not found"/></label><label>License URL<input readOnly value={preview.rights.license_url??""} placeholder="Not found"/></label></div>
      <p className="small">License terms: <SourceLink url={preview.rights.license_url}/></p>
      <label>Reuse evidence URL<input readOnly value={preview.rights.evidence_url??""} placeholder="Not found"/></label>
      <p className="small">Article evidence: <SourceLink url={preview.rights.evidence_url}/></p>
      <label>Attribution / permission notes<textarea readOnly value={preview.rights.statement} rows={3} placeholder="Not found"/></label>
    </fieldset>
    {fullText?<div className="paper-import-choice"><h4>Import available full text</h4><p className="small">This source is a full text candidate. The import will check the file, identifiers and license, then report the text coverage actually acquired.</p><p className="small">Candidate source: <SourceLink url={preview.source_url} label="Public article XML"/></p><label className="check-row"><input type="checkbox" checked={publicConfirmed} onChange={event=>setPublicConfirmed(event.target.checked)}/>I confirm this is public research content, with no patient or private data.</label><label className="check-row"><input type="checkbox" checked={rightsConfirmed} onChange={event=>setRightsConfirmed(event.target.checked)}/>I have checked the recorded license or permission and reuse is permitted.</label><button className="button primary" name="coverage" value="full_text" type="submit" disabled={pending||!publicConfirmed||!rightsConfirmed||expired}>{pending?"Import in progress…":"Import available full text"}</button></div>:<div className="paper-availability-note"><h4>{preview.availability==="rights_review"?"Full-text permission is unresolved":"No eligible full text was identified"}</h4><p className="small">{preview.availability==="rights_review"?"The lookup did not establish permission for full-text reuse. Review the evidence or use manual intake if you have separate permission.":"You can save the citation now. This does not acquire an abstract or full text."}</p></div>}
    <div className="paper-citation-action"><button className="button secondary" name="coverage" value="citation_only" type="submit" disabled={pending||expired}>Save citation only</button><p className="small muted">Stores citation details only. No abstract or full text is acquired, parsed or indexed.</p></div>
    {expired&&<p role="alert" className="validation-message">This preview has expired. <button type="button" className="text-button" onClick={onRefresh}>Refresh paper details</button> before importing.</p>}
    {error&&<p role="alert" className="validation-message">{error}</p>}
  </form>;
}
