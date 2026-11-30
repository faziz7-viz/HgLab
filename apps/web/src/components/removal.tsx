"use client";
import {useEffect,useId,useRef,useState,type Ref} from "react";
import {containCitationDrawerFocus,openSourceDrawer} from "../lib/citation-drawer-focus";
import {REMOVAL_STORES,type RemovalJob,type RemovalRequest} from "../lib/removal-contract";
import {removalInProgress,retryableRemoval,type RemovalEntry,type RemovalState} from "../lib/removal";

export type RemovalTarget={document_id:string;version_id:string|null;title:string};

export function RemoveSourceDialog({target,opener,busy,onCancel,onConfirm}:{
 target:RemovalTarget;opener:HTMLButtonElement|null;busy:boolean;onCancel:()=>void;onConfirm:(input:RemovalRequest)=>void;
}){
 const dialog=useRef<HTMLDialogElement>(null),title=useId(),description=useId();
 useEffect(()=>{if(dialog.current)return openSourceDrawer(dialog.current,opener);},[opener]);
 return <dialog ref={dialog} className="removal-confirmation" aria-labelledby={title} aria-describedby={description}
   onCancel={event=>{event.preventDefault();if(!busy)onCancel();}}
   onKeyDown={event=>containCitationDrawerFocus(event,document.activeElement)}>
  <h2 id={title}>Remove this source permanently?</h2>
  <p><strong>{target.title}</strong></p>
  <dl className="source-metadata">
   <div><dt>Document</dt><dd><code>{target.document_id}</code></dd></div>
   <div><dt>Current version</dt><dd>{target.version_id?<code>{target.version_id}</code>:"No published version"}</dd></div>
  </dl>
  <p id={description}>Confirming withdraws this source and all its saved versions permanently. Dependent reviews and exports become unavailable.</p>
  <p className="small muted">Cleanup runs in the background for managed source files, search data and relationship data. Files that may still be in use, local audit records, downloaded files and copies held by outside services can remain.</p>
  {busy&&<p role="status">Waiting for the app to confirm withdrawal…</p>}
  <div className="hybrid-actions">
   <button type="button" autoFocus className="button secondary" disabled={busy} onClick={onCancel}>Cancel</button>
   <button type="button" className="button primary" disabled={busy} onClick={()=>onConfirm({confirm_document_id:target.document_id,expected_version_id:target.version_id})}>{busy?"Removing source…":"Remove source permanently"}</button>
  </div>
 </dialog>;
}

const cleanupLabels:Record<RemovalJob["status"],string>={
 pending:"Cleanup queued",running:"Cleanup in progress",failed:"Cleanup needs attention",
 complete:"Managed cleanup verified",retained_shared:"Potentially shared files retained",
};
const storeLabels:Record<typeof REMOVAL_STORES[number],string>={
 database:"Saved local records",artifacts:"Saved source files",vectors:"Search index",graph:"Relationship index",
};
const storeStatus:Record<RemovalJob["stores"][typeof REMOVAL_STORES[number]],string>={
 pending:"Pending",verified:"Verified",failed:"Failed",retained_shared:"Retained because another source may use this file.",
};

function RemovalStatus({entry,busy,onRefresh,onRetry,onRecover}:{
 entry:RemovalEntry;busy:boolean;onRefresh:(id:string)=>void;onRetry:(id:string)=>void;onRecover:(key:string)=>void;
}){
 const {job,job_id:jobId}=entry;
 const watch=Boolean(jobId&&(!job||removalInProgress(job)));
 const [paused,setPaused]=useState(false);
 useEffect(()=>{
  if(!jobId||!watch)return;
  let checks=0;
  setPaused(false);
  if(!job)onRefresh(jobId);
  const timer=setInterval(()=>{
   if(++checks>60){clearInterval(timer);setPaused(true);return;}
   onRefresh(jobId);
  },2000);
  return ()=>clearInterval(timer);
 },[watch,jobId,onRefresh]);

 return <li className="removal-job">
  <p className="small">Document <code>{entry.document_id}</code></p>
  {!jobId&&<p className="small">Version in saved confirmation {entry.version_id?<code>{entry.version_id}</code>:"No published version"}</p>}
  {entry.error&&<p className="validation-message" role="alert">{entry.error}</p>}
  {job?<><p role="status"><strong>Source withdrawn.</strong> {cleanupLabels[job.status]}.</p>
    <details><summary>Cleanup details</summary>
     <p className="small">Job <code>{job.id}</code> · attempt {job.attempt}</p>
     <dl className="source-metadata">{REMOVAL_STORES.map(store=><div key={store}><dt>{storeLabels[store]}</dt><dd>{storeStatus[job.stores[store]]}</dd></div>)}</dl>
     <p className="small muted">Downloaded files, external service retention and local audit records are outside managed cleanup.</p>
    </details>
   </>:jobId?<p role="status">Checking the saved cleanup job…</p>:<p role="status">Withdrawal unconfirmed. Recover the same saved confirmation to check its outcome.</p>}
  {paused&&watch&&<p className="small muted">Automatic checks paused. Refresh for the latest cleanup status.</p>}
  <div className="hybrid-actions">
   {jobId?<button type="button" className="text-button" disabled={busy} onClick={()=>onRefresh(jobId)}>Refresh cleanup status</button>
    :<button type="button" className="button secondary" disabled={busy} onClick={()=>onRecover(entry.key)}>Recover saved confirmation</button>}
   {job&&retryableRemoval(job)&&<button type="button" className="button secondary" disabled={busy} onClick={()=>onRetry(job.id)}>Retry cleanup</button>}
  </div>
 </li>;
}

export function RemovalJobs({state,panelRef,onRefresh,onRetry,onRecover}:{
 state:RemovalState;panelRef:Ref<HTMLElement>;onRefresh:(id:string)=>void;onRetry:(id:string)=>void;onRecover:(key:string)=>void;
}){
 const title=useId();
 if(!state.entries.length&&!state.error)return null;
 return <section ref={panelRef} tabIndex={-1} className="removal-jobs" aria-labelledby={title}>
  <h2 id={title}>Source removals</h2>
  {state.error&&<p className="validation-message" role="alert">{state.error}</p>}
  {state.busy&&<p role="status">Checking the saved removal request…</p>}
  <ul>{state.entries.map(entry=><RemovalStatus key={entry.key} entry={entry} busy={state.busy!==null} onRefresh={onRefresh} onRetry={onRetry} onRecover={onRecover}/>)}</ul>
 </section>;
}
