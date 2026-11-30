"use client";
import { Suspense, useState } from "react";
import {EvidenceWorkspace} from "../../../components/run-workspace";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useResearch } from "../../../components/research-context";
import { SourceDrawer } from "../../../components/source-drawer";
import { PageHeading, ScreenTools, StateNotice, type PreviewState } from "../../../components/screen-tools";
import { DEMO_LABEL, demoEvidence, demoSources, includedEvidence } from "../../../lib/demo";
export default function EvidencePage() {
  const {state,dispatch}=useResearch();
  const router=useRouter();
  const [preview,setPreview]=useState<PreviewState>("ready");
  const [source,setSource]=useState<{id:string;opener:HTMLButtonElement}|null>(null);
  const visible=demoEvidence.filter(item=>state.selectedIds.includes(item.sourceId));
  return <><PageHeading title="Read the answer. Check the source." description="A citation shows the exact part of a paper behind a point. Open it to check the words for yourself. Missing support and uncertain points stay visible."/>
    <Suspense fallback={<p role="status">Loading saved evidence review…</p>}><EvidenceWorkspace/></Suspense>
    <details className="illustrative-workspace"><summary>Example evidence walkthrough</summary>
    {preview!=="ready"?<StateNotice state={preview} onReset={()=>setPreview("ready")}/>:!state.reviewed?<section className="empty-state"><p className="eyebrow">No current preview</p><h2>Start with your question.</h2><p>Choose sources and preview a question first. Changing your question or selection clears earlier evidence and drafts.</p><Link className="button primary" href="/question">Go to Question →</Link></section>:<>
      <section className="scope-strip"><div><span className="eyebrow">Current question</span><h2>{state.question}</h2><div className="scope-chips"><span className="pill">Gene: {state.gene}</span><span className="pill">Phenotype: {state.disease}</span><span className="pill">{state.selectedIds.length} example documents</span></div></div><Link href="/question" className="text-link">Edit scope ↗</Link></section>
      <div className="section-title"><h2>Inspect the examples <span className="muted">/ {visible.length}</span></h2><span className="small muted">{includedEvidence(state).length} included in draft</span></div>
      <div className="evidence-list">{visible.map((item,index)=>{const source=demoSources.find(source=>source.id===item.sourceId)!;return <article className={`surface evidence-card ${state.includedIds.includes(item.id)?"included":""}`} key={item.id}><div className="evidence-number">0{index+1}</div><div className="evidence-copy"><p className="fixture-label">{DEMO_LABEL}</p><h3>{item.title}</h3><p>{item.summary}</p><p className="limitation">{item.limitation}</p><button className="text-button" onClick={event=>setSource({id:item.sourceId,opener:event.currentTarget})}>Open {source.title.split(" · ")[0]} <span aria-hidden="true">↗</span></button><p className="small muted">{source.id} · {source.version} · {source.section}</p></div><label className="include-control"><input type="checkbox" checked={state.includedIds.includes(item.id)} onChange={()=>dispatch({type:"toggle_evidence",id:item.id})}/>Include in draft</label></article>;})}</div>
      <div className="inline-note"><strong>Overlap and independence are not assessed.</strong> Three documents do not establish three independent studies. These examples contain no participant counts or scientific findings.</div>
      <div className="step-footer"><Link className="text-link" href="/question">← Back to Question</Link><div>{includedEvidence(state).length===0&&<p className="small validation-message">Include at least one example to preview a draft.</p>}<button className="button primary" disabled={!includedEvidence(state).length} onClick={()=>{dispatch({type:"create_brief"});router.push("/brief?example=1#brief-walkthrough");}}>Create example brief →</button></div></div>
    </>}
    <ScreenTools state={preview} onChange={setPreview}><p>Opening a drawer and including an item are ordinary interface actions. In the real workflow, retrieval finds candidate passages and verification checks whether they support a claim. A relevant-looking passage is not automatically supporting evidence. These fixtures demonstrate the interaction without running either step.</p></ScreenTools><SourceDrawer sourceId={source?.id??null} opener={source?.opener??null} onClose={()=>setSource(null)}/>
    </details>
  </>;
}
