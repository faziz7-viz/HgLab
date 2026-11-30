import Link from 'next/link';
import type {LibraryCorpusState} from '../lib/library-corpus';

export type SourceScopeMode='all'|'custom';
export function LibraryCorpusScope({mode='all',state,onMode,onPrepare,onRefresh,pollStopped,checking=false}:{
 mode?:SourceScopeMode;state:LibraryCorpusState;onMode:(mode:SourceScopeMode)=>void;
 onPrepare:()=>void;onRefresh:()=>void;pollStopped:boolean;checking?:boolean;
}){
 const indexing=state.denseSnapshot?.status==='indexing'||state.snapshot?.status==='indexing';
 const ready=state.snapshot?.status==='ready'&&!state.loading&&!state.preparing&&!state.error;
 return <>
  <h3>Sources for this question</h3>
  <fieldset><legend>Search scope</legend>
   <label className="hybrid-check"><input type="radio" name="source-scope" value="all" checked={mode==='all'} onChange={()=>onMode('all')}/>All parsed sources</label>
   <label className="hybrid-check"><input type="radio" name="source-scope" value="custom" checked={mode==='custom'} onChange={()=>onMode('custom')}/>Choose a saved snapshot</label>
  </fieldset>
  {mode==='all'&&<>
   <p className="small muted">“Parsed” means the paper has readable text saved in your Library. Search all eligible papers with saved text. The answer uses the most relevant passages; it may not cite every paper. Source filters can narrow the results.</p>
   <p className="small muted">Already prepared papers are reused for new questions and later visits. You only need to prepare again if the papers or preparation settings change. Keep this local app running to ask questions.</p>
   {(state.loading||checking)&&<p role="status">Checking all parsed sources…</p>}
   {state.error&&<p className="validation-message" role="alert">{state.error}</p>}
   {!state.loading&&<p role="status"><strong>{ready?`Ready across all ${state.sources.length} parsed source${state.sources.length===1?'':'s'}`:`${state.sources.length} eligible parsed source${state.sources.length===1?'':'s'}`}</strong></p>}
   <ul className="hybrid-source-list">{state.sources.map(source=><li key={source.document_id}><strong>{source.title}</strong><span>{source.coverage.replaceAll('_',' ')}</span></li>)}</ul>
   {state.excluded.length>0&&<details><summary>{state.excluded.length} sources not searchable</summary><ul className="hybrid-source-list">{state.excluded.map(source=><li key={source.id}><strong>{source.title}</strong><span>{source.reason}</span></li>)}</ul><Link href="/library">Review sources in Library</Link></details>}
   {state.notice&&<p className="small" role="status">{state.notice}</p>}
   {indexing&&<p className="small">{pollStopped?'Automatic refresh paused after two minutes. Refresh preparation status to continue.':'Preparing passages for search. This page checks progress automatically.'}</p>}
   {!ready&&!indexing&&!state.loading&&state.sources.length>0&&!state.error&&<p className="small">First, prepare these papers for questions. This saves their searchable passages so you can reuse them.</p>}
   <div className="hybrid-actions">
    {!ready&&<button type="button" className="button primary" disabled={state.loading||state.preparing||indexing||checking||!state.sources.length||Boolean(state.error)} onClick={onPrepare}>{state.preparing||indexing?'Preparing search…':'Prepare all parsed sources'}</button>}
    <button type="button" className="quiet" disabled={state.loading||state.preparing||checking} onClick={onRefresh}>{indexing?'Refresh preparation status':'Refresh Library scope'}</button>
   </div>
  </>}
 </>;
}
