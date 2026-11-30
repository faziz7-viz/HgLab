"use client";
import { useEffect, useRef } from "react";
import { openSourceDrawer } from "../lib/citation-drawer-focus";
import { DEMO_LABEL, demoSources } from "../lib/demo";
export function SourceDrawer({sourceId,opener,onClose}:{sourceId:string|null;opener:HTMLButtonElement|null;onClose:()=>void}) {
  const dialog=useRef<HTMLDialogElement>(null);
  const source=demoSources.find(item=>item.id===sourceId);
  useEffect(()=>{
    if(source&&dialog.current)return openSourceDrawer(dialog.current,opener);
  },[source,opener]);
  if (!source) return null;
  return <dialog ref={dialog} className="source-drawer" aria-labelledby="source-title" aria-describedby="source-label" onCancel={event=>{event.preventDefault();onClose();}} onKeyDown={event=>{
    if (event.key!=="Tab") return;
    // Explicit movement also supports browsers whose Tab preference skips buttons.
    const controls=Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
    if (!controls.length) return;
    event.preventDefault();
    const current=controls.findIndex(control=>control===document.activeElement);
    const next=current<0 ? (event.shiftKey ? controls.length-1 : 0) : (current+(event.shiftKey ? -1 : 1)+controls.length)%controls.length;
    controls[next]?.focus();
  }}>
    <div className="drawer-heading"><span className="eyebrow">Source detail</span><button autoFocus className="quiet" onClick={onClose} aria-label="Close source drawer">Close <span aria-hidden="true">×</span></button></div>
    <div className="drawer-content"><p id="source-label" className="fixture-label">{DEMO_LABEL}</p><h2 id="source-title">{source.title}</h2><p className="muted">A synthetic document for learning the interface. This is not one of the real papers in the source manifest.</p>
      <dl className="source-metadata"><div><dt>Document ID</dt><dd><code>{source.id}</code></dd></div><div><dt>Source version</dt><dd>{source.version}</dd></div><div><dt>Coverage</dt><dd>{source.coverage}</dd></div><div><dt>Authors / year / DOI</dt><dd>Not applicable · synthetic example</dd></div><div><dt>Rights and access</dt><dd>Original teaching text; no paper acquired</dd></div><div><dt>Extraction quality</dt><dd>Not assessed · no parsing performed</dd></div></dl>
      <h3>{source.section}</h3><blockquote className="source-passage"><mark>{source.passage}</mark></blockquote><p className="small muted">In a real review, this panel will locate the exact passage and immutable source version behind a claim.</p>
      <button className="button secondary" onClick={onClose}>Return to workspace</button>
    </div>
  </dialog>;
}
