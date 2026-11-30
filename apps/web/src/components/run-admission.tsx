'use client';
import Link from 'next/link';
import {validateExternalScope} from '../lib/external-context';
import type {ExternalScope} from '../lib/external-context';
import type {AdmissionState} from '../lib/run-controller';

export function externalScopeReady(scope:ExternalScope|null){
 if(!scope)return true;
 try{validateExternalScope(scope);return true;}catch{return false;}
}
export function ReviewAdmissionControls({ready,hasQuestion,standard,state,externalScope,onExternalScope,onReset,onRetry,onNewReview}:{
 ready:boolean;hasQuestion:boolean;standard:boolean;state:AdmissionState;externalScope:ExternalScope|null;
 onExternalScope:(scope:ExternalScope|null)=>void;onReset:()=>void;onRetry:()=>void;onNewReview?:()=>void;
}){
 const scopeReady=externalScopeReady(externalScope),canSubmit=ready&&hasQuestion&&standard&&scopeReady&&!state.busy;
 return <div className="run-admission">
  {!standard&&<p className="inline-note">Evidence review uses the standard retrieval settings. <button type="button" className="text-button" onClick={onReset}>Reset to standard settings</button></p>}
  <p className="inline-note"><strong>{externalScope?'Papers plus extra database information.':'Use my saved papers only.'}</strong> {externalScope?'The extra information is labeled separately from your paper-based answer.':'Supported answer points must cite the papers searched. Gaps remain visible; the app may not find enough evidence.'}</p>
  <details className="hybrid-advanced" onInvalid={event=>{event.currentTarget.open=true;}}><summary>Extra database information (optional){externalScope?' · included':''}</summary>
  <label className="hybrid-check"><input type="checkbox" checked={externalScope!==null} onChange={event=>onExternalScope(event.target.checked?{target_label:'',phenotype_label:''}:null)}/>Include Open Targets context</label>
  <p className="small muted">Optional database context stays separate from the saved papers and their counts. Coverage can be partial. Open Targets cost is unknown.</p>
  {externalScope&&<fieldset className="external-scope"><legend>Confirm external scope</legend>
   <p className="small muted">Enter exact labels for the external query. For the narrower diagnosis, use “non-alcoholic fatty liver.” Choose a distinct diagnostic scope for broader liver disease questions.</p>
   <div className="field-pair">
    <label>External target label<input required maxLength={100} value={externalScope.target_label} onChange={event=>onExternalScope({...externalScope,target_label:event.target.value,selected_target_id:null})}/></label>
    <label>External phenotype label<input required maxLength={100} value={externalScope.phenotype_label} onChange={event=>onExternalScope({...externalScope,phenotype_label:event.target.value,selected_phenotype_id:null})}/></label>
   </div>
   <details className="hybrid-advanced"><summary>Use confirmed identifiers</summary><div className="field-pair">
    <label>Open Targets target ID<input placeholder="ENSG followed by 11 digits" maxLength={15} value={externalScope.selected_target_id??''} onChange={event=>onExternalScope({...externalScope,selected_target_id:event.target.value||null})}/></label>
    <label>Open Targets phenotype ID<input placeholder="Prefix and number, e.g. EFO_…" maxLength={21} value={externalScope.selected_phenotype_id??''} onChange={event=>onExternalScope({...externalScope,selected_phenotype_id:event.target.value||null})}/></label>
   </div><p className="small muted">Without identifiers, the query requires a unique exact label for each entity. Candidate mappings that need review appear with the saved context.</p></details>
   {!scopeReady&&<p role="status" className="inline-note">{externalScope.target_label&&externalScope.phenotype_label?'Check that the two labels are distinct and entered without leading or trailing spaces. Check any confirmed identifiers.':'Enter a target and phenotype label.'}</p>}
  </fieldset>}
  </details>
  <p className="small muted">Allow up to two minutes. Each answer reserves up to <strong>$0.25</strong>, with a shared limit of <strong>$5 per UTC day</strong>. These estimates do not include every service cost.</p>
  <details className="hybrid-advanced"><summary>How this answer is prepared</summary><p className="small muted">A review uses up to 8 passages, 5 generation and support calls, one repair, and 120 seconds. Unpriced services and uncertain charges can make the estimate partial. Saved paper preparation is reused; a new question still requires its own search and answer checks.</p></details>
  {state.hasUnconfirmed&&<p className="inline-note">An unconfirmed review request is saved in this browser session. {state.ambiguous?'Retry uses its original question, snapshot, filters and external scope.':'Re-enter that question, snapshot, filters and external scope to check the request with its original key. The browser saves an opaque key and a scope hash.'}</p>}
  <div className="hybrid-actions"><button type="submit" className="button primary" disabled={!canSubmit||state.ambiguous}>{state.busy?'Starting your answer…':'Find an answer'}</button>{state.ambiguous&&<button type="button" className="button secondary" disabled={state.busy} onClick={onRetry}>Retry saved request</button>}</div>
  {!ready&&<p className="small muted">Prepare or refresh the selected sources before running your review.</p>}
  {state.error&&<p className="validation-message" role="alert">{state.error}</p>}
  {state.runId&&onNewReview&&<p><button type="button" className="button secondary" disabled={!canSubmit||state.hasUnconfirmed} onClick={onNewReview}>Check this question again</button><span className="small muted"> This starts a new paid review using the selected papers.</span></p>}
  {state.runId&&<p><Link className="text-link" href={`/evidence?run=${state.runId}`}>Open saved answer →</Link></p>}
 </div>;
}
