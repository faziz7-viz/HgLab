"use client";
import { useId, type ReactNode } from "react";
export type PreviewState="ready"|"empty"|"loading"|"error";
export function ScreenTools({state,onChange,children}:{state:PreviewState;onChange:(value:PreviewState)=>void;children:ReactNode}) {
  const previewId = useId();
  return <section className="screen-tools" aria-label="Learning and state previews"><details className="learning-panel"><summary>Explain this step <span aria-hidden="true">↗</span></summary><div>{children}<p className="small muted">Week 2 · <a href="https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit" target="_blank" rel="noreferrer">Context engineering (W2-A)</a> · <a href="https://docs.google.com/document/d/1J86kVvwlSb8EJH8mOpZE6t4XSXzS58y0ukMvmbtmkn8/edit" target="_blank" rel="noreferrer">Components handout (W2-G)</a>. Course references open in a new tab.</p></div></details><details className="state-tools"><summary>Preview screen states</summary><label htmlFor={previewId}>Example state</label><select id={previewId} value={state} onChange={event=>onChange(event.target.value as PreviewState)}><option value="ready">Populated</option><option value="empty">Empty</option><option value="loading">Loading</option><option value="error">Error</option></select><p className="small muted">These controls simulate a screen state. They do not run a service or change your selected documents.</p></details></section>;
}
export function StateNotice({state,onReset}:{state:PreviewState;onReset:()=>void}) {
  const titles={empty:"Nothing to show in this example",loading:"Loading preview",error:"Example error",ready:""};
  const descriptions={empty:"A real screen would explain what is missing and help you choose the next step.",loading:"This is an illustrative loading state. No request is running, and you can cancel the preview.",error:"This is a simulated failure, not a service outage. Your example selections are unchanged.",ready:""};
  return <section className="empty-state" aria-live="polite"><span className="state-symbol" aria-hidden="true">{state==="error"?"!":state==="loading"?"…":"○"}</span><p className="eyebrow">Illustrative state</p><h2>{titles[state]}</h2><p>{descriptions[state]}</p><button className="button secondary" onClick={onReset}>{state==="loading"?"Cancel preview":state==="error"?"Try the example again":"Show example content"}</button></section>;
}
export function PageHeading({ title, description, artwork }: {
  title: string;
  description: string;
  artwork?: "liver" | "dna";
}) {
  return <div className={artwork ? "page-heading page-heading-with-art" : "page-heading"}>
    <div>
      <h1>{title}<span className="heading-punctuation">.</span></h1>
      <p className="page-description">{description}</p>
    </div>
    {artwork && <img className="heading-art" src={`/images/reference-${artwork}.png`} alt=""/>}
  </div>;
}
