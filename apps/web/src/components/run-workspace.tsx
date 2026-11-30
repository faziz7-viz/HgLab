'use client';
import Link from 'next/link';
import {useCallback,useEffect,useRef,useState} from 'react';
import {useSearchParams} from 'next/navigation';
import {UUID} from '../lib/retrieval-validation';
import {createRunController,emptyRunState,runJson} from '../lib/run-controller';
import {runScopeText} from '../lib/run-presentation';
import {ENRICHED_PROFILE} from '../lib/external-context';
import {runSourceWithdrawn,terminalRun} from '../lib/run-types';
import {ExternalContextPanel} from './external-context';
import type {RunEvidence,RunOverlap} from '../lib/run-types';
import {RunProgressView} from './run-progress';
import {SavedEvidenceDraft,EvidenceDraftWorkspace} from './evidence-draft';
import {StudiesAndCohorts,CountAssessment} from './study-registry';
import {GraphOverlap,BoundRunGraph} from './graph-overlap';

export function RunEvidencePublication({evidence:e,overlap:o,onUnavailable}:{evidence:RunEvidence;overlap:RunOverlap|null;onUnavailable:()=>void}){
 const external=e.external_context&&!runSourceWithdrawn(e.unavailable_reason)?<ExternalContextPanel context={e.external_context}/>:null;
 if(e.availability==='pending')return <><section className="surface run-publication"><h2>Evidence checks are pending</h2><p role="status">No scientific draft is published while verification is in progress.</p></section>{external}</>;
 if(e.availability==='empty')return <><section className="surface run-publication"><h2>Not enough evidence to answer this question</h2><p>This search did not find enough usable passages in the selected papers. Check the papers and filters, or add relevant sources. This does not mean the wider research has no answer.</p><Link href="/question" className="text-link">Review your source scope →</Link><Link href={`/brief?run=${e.run_id}`} className="button secondary">Create a labeled no-answer draft →</Link></section>{external}</>;
 if(e.availability==='unavailable')return <><section className="surface run-publication"><h2>Verified evidence is unavailable</h2><p>{e.unavailable_reason?`Source or publication verification stopped safely: ${e.unavailable_reason.replaceAll('_',' ')}.`:'This run has no publishable scientific draft.'} The run details retain its saved outcome and accounting.</p></section>{external}</>;
 if(!e.draft||!e.assessment)return null;
 return <section className="run-publication" aria-label="Verified final evidence and original basis">
  <p className="inline-note"><strong>Machine checked; expert review required.</strong> The answer below uses saved paper passages. Open a citation to check its exact words. Computer checks can miss things; a researcher still needs to judge the answer. The counts and brief keep the original saved basis for this review.</p>
  <div className="hybrid-actions"><Link className="button primary" href={`/brief?run=${e.run_id}`}>Create a brief →</Link></div>
  <EvidenceDraftWorkspace draftId={e.draft.id} boundResult={e.draft} onUnavailable={onUnavailable}/>
  {external}
  <section className="surface run-original-counts"><CountAssessment assessment={e.assessment} title="Run-start original count basis · immutable"/><p className="inline-note">These six units describe the included context documents at the original registry pin. Unknown identity and overlap remain unknown; participant sizes are not added.</p></section>
  <section className="surface run-overlap" aria-label="Run-bound saved overlap"><h2>Original relationship and overlap basis</h2><p>Coverage: <strong>{o?.coverage.replaceAll('_',' ')??'unverified'}</strong> · saved status: <strong>{o?.status.replaceAll('_',' ')??'unavailable'}</strong>. A bounded graph does not establish independent studies or unique participants.</p>
   {!o||['pending','not_assessed','unavailable'].includes(o.status)?<p className="inline-note">Overlap not fully assessed. This is separate from the scientific support of the draft.</p>:null}
   {o?.warnings.map((w,i)=><p key={`${w.code}:${i}`} className="limitation">{w.code.replaceAll('_',' ')} · {w.message}</p>)}
   {o?.results.map(result=><BoundRunGraph key={result.id} result={result} assessment={e.assessment!} onUnavailable={onUnavailable}/>)}
  </section>
 </section>;
}
function EvidenceRunWorkspace({runId,draftId}:{runId:string;draftId:string|null}){
 const [state,setState]=useState(emptyRunState),[now,setNow]=useState(()=>Date.now()),ref=useRef<ReturnType<typeof createRunController>|null>(null);
 useEffect(()=>{const c=createRunController({runId,draftId,request:runJson,onChange:setState});ref.current=c;setState(emptyRunState());const visibility=()=>c.setVisible(document.visibilityState!=='hidden');document.addEventListener('visibilitychange',visibility);visibility();void c.load();return()=>{document.removeEventListener('visibilitychange',visibility);c.dispose();if(ref.current===c)ref.current=null;};},[runId,draftId]);
 useEffect(()=>{if(state.run?.status!=='interrupted')return;const timer=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer);},[state.run?.status]);
 const unavailable=useCallback(()=>ref.current?.invalidateEvidence(),[]),e=state.evidence,r=state.run;
 const progress=r&&<RunProgressView run={r} events={state.events} busy={state.mutating} onCancel={()=>void ref.current?.cancel()} onResume={()=>void ref.current?.resume()} now={now}/>;
 const showPublicationFirst=Boolean(r&&terminalRun(r.status)&&e&&e.availability!=='unavailable');
 return <div className="evidence-run-workspace">
  {e&&<section className="scope-strip run-scope"><div><p className="eyebrow">Your saved question</p><h2>{e.input.question}</h2><p>{runScopeText(e.input.filters)}</p><p className="small muted">{r?.profile_id===ENRICHED_PROFILE?'Saved papers with separately labeled Open Targets information':'Answer based on saved papers only'}</p><details><summary>Saved source details</summary><p className="small muted">Source snapshot <code>{e.input.corpus_snapshot_id}</code>. This preserves which paper versions were searched for this question.</p></details></div><Link className="text-link" href="/question">Ask another question →</Link></section>}
  <div className="hybrid-actions"><button type="button" className="button secondary" disabled={state.loading||state.mutating!==null} onClick={()=>void ref.current?.reload()}>Reload saved review</button><span className="small muted">Connection: {state.connection}</span></div>
  {state.loading&&<p role="status">Loading saved progress and revalidating the original source boundary…</p>}
  {state.connectionWarning&&<p className="inline-note" role="status">{state.connectionWarning}</p>}
  {state.mutationWarning&&<p className="inline-note" role="status">{state.mutationWarning}</p>}
  {state.error&&<p className="validation-message" role="alert">{state.error}</p>}
  {!showPublicationFirst&&progress}
  {e&&<RunEvidencePublication evidence={e} overlap={state.overlap} onUnavailable={unavailable}/>}
  {showPublicationFirst&&progress}
 </div>;
}
/** A run always resolves first; a conflicting draft query cannot merge legacy artifacts. */
export function EvidenceWorkspace(){
 const params=useSearchParams(),runs=params.getAll('run'),drafts=params.getAll('draft'),runId=runs[0],draftId=drafts[0]??null;
 if(runs.length>1||drafts.length>1)return <p className="validation-message" role="alert">This evidence link has conflicting identifiers. Open one exact saved run or draft.</p>;
 if(runId!==undefined){if(!UUID.test(runId))return <p className="validation-message" role="alert">This evidence review link is invalid. Open a review from Question.</p>;return <EvidenceRunWorkspace key={`${runId}:${draftId??''}`} runId={runId} draftId={draftId}/>;}
 return <><SavedEvidenceDraft/><StudiesAndCohorts/><GraphOverlap/></>;
}
