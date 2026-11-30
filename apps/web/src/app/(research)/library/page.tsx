"use client";
import { RealLibrary } from "../../../components/real-library";
import { SavedPapersGuide } from "../../../components/saved-papers-guide";
import { useState } from "react";
import Link from "next/link";
import { useResearch } from "../../../components/research-context";
import { SourceDrawer } from "../../../components/source-drawer";
import { PageHeading, ScreenTools, StateNotice, type PreviewState } from "../../../components/screen-tools";
import { DEMO_LABEL, demoSources } from "../../../lib/demo";
export default function LibraryPage() {
  const {state,dispatch}=useResearch();
  const [query,setQuery]=useState("");
  const [preview,setPreview]=useState<PreviewState>("ready");
  const [source,setSource]=useState<{id:string;opener:HTMLButtonElement}|null>(null);
  const shown=demoSources.filter(source=>`${source.title} ${source.type}`.toLowerCase().includes(query.toLowerCase()));
  return <>
    <PageHeading title="Save papers. Keep asking" description="A chat has limited room for source material. Keep your papers in a saved library and find relevant passages for each question, without pasting the collection again." artwork="liver"/>
    <SavedPapersGuide/>
    <RealLibrary/>
    <details className="illustrative-workspace"><summary>Example library walkthrough</summary><p className="small muted">Select teaching examples to use in the Question, Evidence and Brief walkthroughs.</p>
    {preview!=="ready"?<StateNotice state={preview} onReset={()=>setPreview("ready")}/>:<>
      <div className="collection-summary"><div><strong>{demoSources.length.toString().padStart(2,"0")}</strong><span>example documents</span></div><div><strong>{state.selectedIds.length.toString().padStart(2,"0")}</strong><span>selected for your question</span></div><p>Documents are not independent studies.<br/><span className="muted">Study and participant counts: not assessed.</span></p></div>
      <section className="surface source-list" aria-label="Example documents"><div className="list-toolbar"><label className="search-field"><span className="sr-only">Search example documents</span><span aria-hidden="true">⌕</span><input type="search" placeholder="Search example documents" value={query} onChange={event=>setQuery(event.target.value)}/></label><button className="text-button" onClick={()=>dispatch({type:"select_sources",ids:state.selectedIds.length===demoSources.length?[]:demoSources.map(source=>source.id)})}>{state.selectedIds.length===demoSources.length?"Clear selection":"Select all examples"}</button></div>
        {shown.length===0?<div className="empty-state compact"><h2>No matching example documents</h2><p>Try a different search or clear it to see the collection.</p><button className="button secondary" onClick={()=>setQuery("")}>Clear search</button></div>:<table className="document-table"><thead><tr><th scope="col"><span className="sr-only">Selection</span></th><th scope="col">Document</th><th scope="col">Coverage</th><th scope="col">Status</th><th scope="col"><span className="sr-only">Details</span></th></tr></thead><tbody>{shown.map((source,index)=><tr key={source.id}><td className="selection-cell"><input type="checkbox" aria-label={`Select ${source.title}`} checked={state.selectedIds.includes(source.id)} onChange={()=>dispatch({type:"toggle_source",id:source.id})}/></td><td className="document-title"><span className="document-index">0{index+1}</span><div><strong>{source.title}</strong><p className="small muted">{source.type} · {source.id} · {source.version}</p><span className="fixture-label">{DEMO_LABEL}</span></div></td><td data-label="Coverage">{source.coverage}</td><td data-label="Status"><span className="pill subtle">Example only</span></td><td><button className="text-button" onClick={event=>setSource({id:source.id,opener:event.currentTarget})} aria-label={`Inspect ${source.title}`}>Inspect source <span aria-hidden="true">↗</span></button></td></tr>)}</tbody></table>}
        <div className="source-list-note"><span aria-hidden="true">＋</span> Illustrative sources are teaching examples; your real imports appear above.</div>
      </section>
      <div className="step-footer"><p><strong>{state.selectedIds.length} example documents selected.</strong><br/><span className="muted">Only your selection carries into the question.</span></p><Link href="/question" className="button primary">Continue to Question <span aria-hidden="true">→</span></Link></div>
    </>}
    <ScreenTools state={preview} onChange={setPreview}><p>Selecting a document is ordinary application state. The real Library preserves source text and provenance. A bounded collection defines which sources a review may use.</p></ScreenTools>
    </details>
    <SourceDrawer sourceId={source?.id??null} opener={source?.opener??null} onClose={()=>setSource(null)}/>
  </>;
}
