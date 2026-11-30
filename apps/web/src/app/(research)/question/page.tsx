"use client";
import { HybridSearch } from "../../../components/hybrid-search";
import { DenseSearch } from "../../../components/dense-search";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useResearch } from "../../../components/research-context";
import { PageHeading, ScreenTools, StateNotice, type PreviewState } from "../../../components/screen-tools";
import { demoSources, reviewBlockReason } from "../../../lib/demo";
export default function QuestionPage() {
  const {state,dispatch}=useResearch();
  const router=useRouter();
  const [preview,setPreview]=useState<PreviewState>("ready");
  const blocked=reviewBlockReason(state);
  return <><PageHeading title="Ask your saved papers" description="Ask in your own words. Your papers stay saved; each new question finds relevant passages from them. You do not need to paste the papers into a chat or upload them again." artwork="dna"/>
    <HybridSearch/>
    <details className="dense-secondary" id="prepare-search"><summary>Advanced: prepare a custom source snapshot</summary><p className="small muted">Choose saved chunk sets and prepare a dense snapshot. When it is ready, choose “Choose a saved snapshot” above and refresh its saved snapshots to use it in your review.</p><DenseSearch/></details>
    <details className="illustrative-workspace"><summary>Example question walkthrough</summary><p className="small muted">Practice defining a question and source scope with teaching examples.</p>
    {preview!=="ready"?<StateNotice state={preview} onReset={()=>setPreview("ready")}/>:<div className="two-column">
      <form className="surface question-form" onSubmit={event=>{event.preventDefault();if (!blocked) {dispatch({type:"review"});router.push("/evidence");}}}>
        <label htmlFor="research-question">Your research question</label><textarea id="research-question" rows={4} maxLength={2000} value={state.question} onChange={event=>dispatch({type:"scope",field:"question",value:event.target.value})} aria-describedby="question-hint"/><p id="question-hint" className="small muted">A useful question names the target, phenotype, and evidence you want to inspect.</p>
        <fieldset><legend>Confirmed scope</legend><div className="field-pair"><div><label htmlFor="gene">Gene / target</label><input id="gene" maxLength={80} value={state.gene} onChange={event=>dispatch({type:"scope",field:"gene",value:event.target.value})}/></div><div><label htmlFor="disease">Disease / phenotype</label><input id="disease" maxLength={180} value={state.disease} onChange={event=>dispatch({type:"scope",field:"disease",value:event.target.value})}/></div></div><p className="small muted">These fields are editable. A broad phenotype can combine different outcomes; a real review must retain that limitation.</p></fieldset>
        <div className="inline-note">This preview opens labeled examples. It does not search papers or call a model. Cost estimate: unavailable; no paid call is made.</div>
        {blocked&&<p className="validation-message" role="status">{blocked} <Link href="/library">Review Library</Link></p>}
        <div className="form-actions"><Link className="text-link" href="/library">← Back to Library</Link><button className="button primary" type="submit" disabled={Boolean(blocked)} aria-describedby={blocked?"review-blocked":undefined}>Preview example evidence →</button></div>{blocked&&<span className="sr-only" id="review-blocked">{blocked}</span>}
      </form>
      <aside className="scope-card surface"><p className="eyebrow">Your source boundary</p><h2>{state.selectedIds.length} selected documents</h2><p className="muted small">Example IDs, not study or participant counts.</p><ul className="selected-sources">{demoSources.filter(source=>state.selectedIds.includes(source.id)).map(source=><li key={source.id}><strong>{source.title}</strong><span>{source.id} · {source.coverage}</span></li>)}</ul>{!state.selectedIds.length&&<p>No example documents selected.</p>}<Link className="text-link" href="/library">Change selection ↗</Link><div className="coverage-note"><h3>Know what is missing</h3><p>Authors, populations, effects, and overlap are not assessed in these examples. No full text has been acquired.</p></div></aside>
    </div>}
    <ScreenTools state={preview} onChange={setPreview}><p>Writing a question and choosing scope use ordinary application state. Retrieval will find passages in the selected sources; generation will use those passages to draft an answer. Neither happens in this example. Editing scope clears the old preview so it cannot look like an answer to a different question.</p></ScreenTools>
    </details>
  </>;
}
