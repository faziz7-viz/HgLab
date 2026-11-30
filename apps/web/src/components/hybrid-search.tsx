"use client";
import Link from "next/link";
import {useRouter} from "next/navigation";
import {createRunAdmission,emptyAdmission,runJson} from "../lib/run-controller";
import {isStandardReviewParameters,runScopeText} from "../lib/run-presentation";
import {ENRICHED_PROFILE,PAPER_PROFILE} from "../lib/external-context";
import type {ExternalScope} from "../lib/external-context";
import type {RunRequest} from "../lib/run-types";
import {defaultParameters} from "../lib/hybrid";
import {externalScopeReady,ReviewAdmissionControls} from "./run-admission";
import {useEffect, useId, useRef, useState, type InvalidEvent} from "react";
import {apiJson,reviewedAnnotationFields,type AnnotationList} from "../lib/ingestion";
import {highlightSourceExcerpt} from "../lib/chunking";
import {createHybridSearch, emptyHybridState, type FilterSpec, type HybridSearchResult, type Parameters} from "../lib/hybrid";
import {hybridScopeSummary, hybridScoreExplanation, hybridUsageProvenance, revealInvalidYear} from "../lib/hybrid-presentation";
import type {Stage, Usage} from "../lib/retrieval";
import {EvidenceContext} from "./evidence-context";
import {corpusMatches,createLibraryCorpus,emptyLibraryCorpusState} from "../lib/library-corpus";
import {withCurrentCorpus} from "../lib/library-scope-actions";
import {LibraryCorpusScope,type SourceScopeMode} from "./library-corpus-scope";

function OperationDetails({usage, events, traceId, delivery, search}: {usage: Usage; events: Stage[]; traceId: string; delivery: string; search?: HybridSearchResult}) {
  const provenance = search ? hybridUsageProvenance(search) : null;
  return <details className="hybrid-operation">
    <summary>{provenance?.summary ?? "Preparation usage and stages"}</summary>
    {provenance?.attribution && <p className="small muted">{provenance.attribution}</p>}
    {provenance?.currentWork && <p className="inline-note">{provenance.currentWork}</p>}
    <dl className="hybrid-metrics">
      <div><dt>Input tokens</dt><dd>{usage.input_tokens}</dd></div>
      <div><dt>Embedding calls / cache hits</dt><dd>{usage.embedding_calls} / {usage.cache_hits}</dd></div>
      <div><dt>Embedding estimate / reserved</dt><dd>${usage.estimated_embedding_usd.toFixed(6)} / ${usage.reserved_embedding_usd.toFixed(6)}</dd></div>
      <div><dt>Pinecone read / write units</dt><dd>{usage.read_units} / {usage.write_units}</dd></div>
    </dl>
    <p className="small muted">Partial cost: Pinecone charges and storage are unknown. Usage belongs to this operation; parent snapshot costs are separate.{usage.uncertain ? " An embedding outcome is uncertain; its reservation remains charged." : ""}</p>
    <ol className="hybrid-stages">{events.map(event => <li key={event.id}>
      <strong>{event.stage.replaceAll("_", " ")}</strong> · {event.status} · {event.elapsed_ms === null ? "in progress" : `${event.elapsed_ms} ms`}
      <span>{Object.entries(event.counts).map(([key, value]) => `${key.replaceAll("_", " ")}: ${value}`).join(" · ")}</span>
    </li>)}</ol>
    {!events.length && <p className="small muted">No stage events recorded yet.</p>}
    <p className="small muted">Trace delivery: {delivery} · <code>{traceId}</code>. Local stage history remains available if telemetry fails or is disabled.</p>
  </details>;
}

const snapshotStatus = {
  indexing: "Preparing search",
  ready: "Ready to search",
  failed: "Preparation stopped",
  revoked: "Source unavailable",
} as const;

const sourceTypes: {value: FilterSpec["source_types"][number]; label: string}[] = [
  {value: "primary_research", label: "Primary research"}, {value: "review", label: "Review"},
  {value: "abstract", label: "Abstract"}, {value: "supplement", label: "Supplement"},
];
const yearFields = [{key:"year_min",label:"From year"},{key:"year_max",label:"Through year"}] as const;
type YearField=typeof yearFields[number]["key"];

const settingFields: {key: keyof Parameters; label: string; max: number}[] = [
  {key: "dense_top_k", label: "Dense candidate limit", max: 40},
  {key: "lexical_top_k", label: "Lexical candidate limit", max: 40},
  {key: "fused_top_k", label: "Combined passage limit", max: 80},
  {key: "rrf_k", label: "Rank fusion k", max: 200},
];

export function HybridSearch() {
  const [state, setState] = useState(emptyHybridState);
  const hybridState=useRef(state);
  const [scopeMode,setScopeMode]=useState<SourceScopeMode>('all'),modeRef=useRef<SourceScopeMode>('all');
  const [corpus,setCorpus]=useState(emptyLibraryCorpusState),corpusState=useRef(corpus);
  const libraryController=useRef<ReturnType<typeof createLibraryCorpus>|null>(null);
  const [checkingScope,setCheckingScope]=useState(false),checkingScopeRef=useRef(false);
  const [corpusPollStopped,setCorpusPollStopped]=useState(false);
  const [annotationInput,setAnnotationInput]=useState<Partial<Record<AnnotationList,string>>>({});
  const [externalScope, setExternalScope] = useState<ExternalScope|null>(null);
  const externalRef=useRef(externalScope);
  const router=useRouter(),[admission,setAdmission]=useState(emptyAdmission);
  const runController=useRef<ReturnType<typeof createRunAdmission>|null>(null);
  useEffect(()=>{const c=createRunAdmission({request:runJson,onChange:next=>{setAdmission(next);if(next.runId&&next.busy)router.push(`/evidence?run=${next.runId}`);}});runController.current=c;return()=>{c.dispose();if(runController.current===c)runController.current=null;};},[router]);
  const controller = useRef<ReturnType<typeof createHybridSearch> | null>(null);
  const [gene, setGene] = useState("HSD17B13"), [disease, setDisease] = useState("metabolic liver disease");
  const [pollStopped, setPollStopped] = useState(false);
  const [invalidYear,setInvalidYear]=useState<YearField|null>(null);
  const yearErrorId=useId(),yearFocusPending=useRef(false);
  useEffect(() => {
    const next = createHybridSearch({request: apiJson, onChange: value=>{hybridState.current=value;setState(value);}});
    controller.current = next;
    return () => { next.dispose(); if (controller.current === next) controller.current = null; };
  }, []);
  useEffect(()=>{
    if(scopeMode!=='all'){void controller.current?.load();return;}
    const next=createLibraryCorpus({request:apiJson,onChange:value=>{corpusState.current=value;setCorpus(value);}});
    libraryController.current=next;void next.load();
    return()=>{next.dispose();if(libraryController.current===next)libraryController.current=null;};
  },[scopeMode]);
  useEffect(()=>{
    if(scopeMode!=='all'||corpus.loading||corpus.preparing||checkingScopeRef.current)return;
    if(corpus.snapshot?.status==='ready'&&corpus.denseSnapshot&&!corpus.error&&corpusMatches(corpus.snapshot,corpus.sources)){
      if(hybridState.current.snapshot?.id!==corpus.snapshot.id)controller.current?.adoptSnapshot(corpus.snapshot,corpus.denseSnapshot);
    }else if(hybridState.current.snapshot)controller.current?.clearScope();
  },[scopeMode,corpus,checkingScope]);
  useEffect(()=>{
    setCorpusPollStopped(false);
    if(scopeMode!=='all'||corpus.error||(corpus.denseSnapshot?.status!=='indexing'&&corpus.snapshot?.status!=='indexing'))return;
    let polls=0;
    const timer=setInterval(()=>{
      if(++polls>40){clearInterval(timer);setCorpusPollStopped(true);return;}
      void libraryController.current?.refresh();
    },3000);
    return()=>clearInterval(timer);
  },[scopeMode,corpus.error,corpus.denseSnapshot?.id,corpus.denseSnapshot?.status,corpus.snapshot?.id,corpus.snapshot?.status]);
  useEffect(() => {
    setPollStopped(false);
    if (scopeMode!=='custom'||state.snapshot?.status !== "indexing") return;
    let polls = 0;
    const timer = setInterval(() => {
      if (++polls > 40) { clearInterval(timer); setPollStopped(true); return; }
      void controller.current?.refresh();
    }, 3000);
    return () => clearInterval(timer);
  }, [scopeMode,state.snapshot?.id, state.snapshot?.status, state.snapshot?.attempt]);

  const snapshot = scopeMode==='all'&&(corpus.loading||corpus.error||!corpusMatches(corpus.snapshot,corpus.sources))?null:state.snapshot;
  const result = snapshot?.status === "ready" && state.result?.snapshot_id === snapshot.id && state.result.configuration_hash === snapshot.configuration_hash ? state.result : null;
  const parent = state.options?.dense_snapshots.find(item => item.id === state.denseSnapshotId);
  const changeFilter = <K extends keyof FilterSpec>(key: K, value: FilterSpec[K]) => controller.current?.setFilters({...state.filters, [key]: value});
  function showInvalidYear(event:InvalidEvent<HTMLDetailsElement>){
    const field=event.target;
    if(!(field instanceof HTMLInputElement)||(field.name!=="year_min"&&field.name!=="year_max"))return;
    event.preventDefault();
    if(yearFocusPending.current)return;
    yearFocusPending.current=true;
    setInvalidYear(field.name);
    revealInvalidYear(event.currentTarget,field,focus=>requestAnimationFrame(()=>{
      yearFocusPending.current=false;
      focus();
    }));
  }
  function changeYear(key:YearField,field:HTMLInputElement){
    if(field.validity.valid)setInvalidYear(current=>current===key?null:current);
    changeFilter(key,field.value===""?null:Number(field.value));
  }
  const exact = `What evidence links ${gene || "the target"} to ${disease || "the phenotype"}?`;
  const paraphrase = `Which passages describe how variation in ${gene || "the target"} relates to the risk or severity of ${disease || "the phenotype"}?`;

  const ready=snapshot?.status==="ready"&&snapshot.members.length>0&&!state.preparing&&!checkingScope&&(scopeMode==='custom'||(!corpus.loading&&!corpus.preparing&&!corpus.error&&corpus.snapshot?.id===snapshot.id&&corpusMatches(snapshot,corpus.sources)));
  const standard=isStandardReviewParameters(state.parameters);
  // Temporary loading states must not cancel a request that just passed revalidation.
  const sourceIdentity=(value:typeof corpus)=>value.sources.map(source=>[source.document_id,source.version_id,source.metadata_revision_id]);
  const scopeKey=JSON.stringify([state.question,scopeMode,scopeMode==='all'?sourceIdentity(corpus):snapshot?.id,state.filters,state.parameters,externalScope]);
  const currentToken=()=>JSON.stringify([hybridState.current.question,modeRef.current,modeRef.current==='all'?sourceIdentity(corpusState.current):hybridState.current.snapshot?.id,hybridState.current.filters,hybridState.current.parameters,externalRef.current]);
  const previousScope=useRef(scopeKey);
  useEffect(()=>{
    if(previousScope.current===scopeKey)return;
    previousScope.current=scopeKey;
    runController.current?.scopeChanged();
  },[scopeKey]);

  function changeExternalScope(scope:ExternalScope|null){
    externalRef.current=scope;
    setExternalScope(scope);
    controller.current?.setQuestion(state.question);
  }
  function changeScopeMode(mode:SourceScopeMode){
    if(mode===modeRef.current)return;
    modeRef.current=mode;libraryController.current?.dispose();controller.current?.clearScope();setScopeMode(mode);
  }
  async function inCurrentScope(action:(selected:NonNullable<typeof snapshot>)=>Promise<unknown>){
    if(checkingScopeRef.current||!snapshot||!ready)return;
    if(scopeMode==='custom'){await action(snapshot);return;}
    const token=currentToken();checkingScopeRef.current=true;setCheckingScope(true);
    try{
      await withCurrentCorpus({token,currentToken,revalidate:async()=>{
        const verified=await libraryController.current?.revalidate(),parent=corpusState.current.denseSnapshot;
        return verified&&parent?{snapshot:verified,parent}:null;
      },adopt:(selected,parent)=>controller.current?.adoptSnapshot(selected,parent)??false,action});
    }finally{checkingScopeRef.current=false;setCheckingScope(false);}
  }
  function startReview(fresh=false){
    if(!standard||!state.question.trim()||!externalScopeReady(externalScope)||admission.busy||admission.ambiguous)return;
    void inCurrentScope(async selected=>{
      const base={question:state.question,corpus_snapshot_id:selected.id,filters:state.filters};
      const input:RunRequest=externalScope
        ? {...base,include_open_targets:true,profile_id:ENRICHED_PROFILE,external_scope:externalScope}
        : {...base,include_open_targets:false,profile_id:PAPER_PROFILE};
      if(fresh)await runController.current?.newReview(input);
      else await runController.current?.submit(input);
    });
  }

  return <section className="hybrid-search" aria-label="Evidence review question and sources">
    {state.loading && <p role="status">Loading local snapshots…</p>}
    {state.error && <p className="validation-message" role="alert">{state.error}</p>}
    <div className="hybrid-layout">
      <section className="surface" aria-label="Hybrid question and filters">
        <form onSubmit={event=>{event.preventDefault();startReview();}}>
          <label htmlFor="hybrid-question">What would you like to know?</label>
          <textarea id="hybrid-question" rows={4} maxLength={2000} placeholder="What do these papers say about fatty liver?" value={state.question} onChange={event => controller.current?.setQuestion(event.target.value)} aria-describedby="hybrid-question-help"/>
          <p id="hybrid-question-help" className="small muted">Ask about the papers in your Library. If the selected passages do not support an answer, the app will show what is missing or uncertain. You can ask another question using the same saved papers.</p>
          <div className="hybrid-actions" role="group" aria-label="Try an example question">
            <button type="button" className="quiet" onClick={()=>controller.current?.setQuestion('What do these papers say about fatty liver?')}>Find the main findings</button>
            <button type="button" className="quiet" onClick={()=>controller.current?.setQuestion('What limitations do these papers report?')}>Ask about limitations</button>
          </div>
          <details className="hybrid-advanced hybrid-topic-hints"><summary>More specific question examples</summary>
            <div className="field-pair">
              <label>Example gene or target<input maxLength={80} value={gene} onChange={event=>setGene(event.target.value)}/></label>
              <label>Example disease or phenotype<input maxLength={180} value={disease} onChange={event=>setDisease(event.target.value)}/></label>
            </div>
            <div className="hybrid-actions">
              <button type="button" className="quiet" onClick={() => controller.current?.setQuestion(exact)}>Use exact-term example</button>
              <button type="button" className="quiet" onClick={() => controller.current?.setQuestion(paraphrase)}>Use paraphrase example</button>
            </div>
          </details>
          <details className="hybrid-advanced" onInvalid={showInvalidYear}><summary>Source filters</summary>
            <p className="small muted">{runScopeText(state.filters)}</p>
            <fieldset><legend>Publication filters</legend>
              <div className="field-pair">
                {yearFields.map(({key,label})=><label key={key}>{label}<input name={key} type="number" min={1600} max={2200} step={1} value={state.filters[key]??""} aria-invalid={invalidYear===key||undefined} aria-describedby={invalidYear===key?yearErrorId:undefined} onChange={event=>changeYear(key,event.currentTarget)}/></label>)}
              </div>
              <fieldset className="hybrid-source-types"><legend>Source type · any selected type</legend>
                {sourceTypes.map(type => <label className="hybrid-check" key={type.value}><input type="checkbox" checked={state.filters.source_types.includes(type.value)} onChange={event => changeFilter("source_types", event.target.checked ? [...state.filters.source_types, type.value] : state.filters.source_types.filter(value => value !== type.value))}/>{type.label}</label>)}
              </fieldset>
              <label className="hybrid-check"><input type="checkbox" checked={state.filters.full_text_only} onChange={event => changeFilter("full_text_only", event.target.checked)}/>Full-text versions only</label>
              <label className="hybrid-check"><input type="checkbox" checked={state.filters.include_unknown} onChange={event => changeFilter("include_unknown", event.target.checked)}/>Include sources with unknown filtered metadata</label>
              <p className="small muted">Different filters combine together. Unknown values are excluded by restrictive filters unless included above. Full-text coverage and the saved source boundary are always enforced.</p>
            </fieldset>
            <details className="hybrid-advanced"><summary>Advanced reviewed-metadata filters</summary>
              <p className="small muted">These filters use source-checked metadata saved in the selected snapshot. Enter one value per line, up to 20 values of 100 characters each. Any matching value within a field qualifies.</p>
              <label>Reviewed population status<select value={state.filters.human_status ?? ""} onChange={event => changeFilter("human_status", (event.target.value || null) as FilterSpec["human_status"])}><option value="">Any status</option><option value="human">Human</option><option value="nonhuman">Nonhuman</option></select></label>
              {reviewedAnnotationFields.map(([key, label]) => <label key={key}>{label}<textarea rows={2} value={annotationInput[key] ?? ""} maxLength={4020} onChange={event=>{
                const text=event.target.value;
                setAnnotationInput(previous=>({...previous,[key]:text}));
                controller.current?.setAnnotationFilter(key,text);
              }}/></label>)}
            </details>
          </details>
          {invalidYear&&<p id={yearErrorId} className="validation-message" role="alert">Enter a whole {invalidYear==="year_min"?"start":"end"} year from 1600 through 2200.</p>}
          <details className="hybrid-advanced"><summary>Retrieval settings and score meaning</summary>
            <p className="small muted">{hybridScoreExplanation}</p>
            <div className="field-pair">{settingFields.map(field => <label key={field.key}>{field.label}<input type="number" min={1} max={field.max} step={1} value={state.parameters[field.key]} onChange={event => controller.current?.setParameters({...state.parameters, [field.key]: event.target.value === "" ? 0 : Number(event.target.value)})}/></label>)}</div>
            <p className="small muted">Equal weights are fixed at 1. Defaults: 40 candidates per branch, 80 combined passages, k = 60. Editing any setting clears earlier results.</p>
          </details>
          <ReviewAdmissionControls ready={ready} hasQuestion={Boolean(state.question.trim())} standard={standard} state={admission} externalScope={externalScope} onExternalScope={changeExternalScope} onReset={()=>controller.current?.setParameters(defaultParameters())} onRetry={()=>void runController.current?.retry()} onNewReview={()=>startReview(true)}/>
          <details className="hybrid-advanced run-diagnostic"><summary>Diagnostic passage search · optional</summary><p className="small muted">Search only, using the displayed scope and diagnostic retrieval settings. This does not start a durable evidence review.</p><button type="button" className="button secondary" disabled={!ready||!state.question.trim()||state.searching||admission.busy} onClick={()=>void inCurrentScope(async()=>controller.current?.search())}>{state.searching?"Searching passages…":"Search saved passages"}</button></details>
        </form>
      </section>
      <section className="surface" aria-label="Hybrid source boundary">
        <LibraryCorpusScope mode={scopeMode} state={corpus} onMode={changeScopeMode} onPrepare={()=>void libraryController.current?.prepare()} onRefresh={()=>void (corpus.denseSnapshot?.status==='indexing'||corpus.snapshot?.status==='indexing'?libraryController.current?.refresh():libraryController.current?.load())} pollStopped={corpusPollStopped} checking={checkingScope}/>
        {scopeMode==='custom'&&<>
        <h3>Saved sources</h3>
        <p className="small muted">A snapshot fixes the paper versions for your review. Choose a search-ready snapshot or prepare search for a saved set of papers.</p>
        <button type="button" className="quiet" disabled={state.loading} onClick={() => void controller.current?.load()}>Refresh saved snapshots</button>
        <label>Saved source snapshot
          <select value={state.denseSnapshotId} onChange={event => controller.current?.selectDense(event.target.value)}>
            <option value="">Choose saved paper versions</option>
            {state.options?.dense_snapshots.map(item => <option key={item.id} value={item.id}>{item.members.length} documents · {item.chunk_count} passages · {new Date(item.created_at).toLocaleString()} · {item.id.slice(0, 8)}</option>)}
          </select>
        </label>
        {state.options && !state.options.dense_snapshots.length && <p className="inline-note">No saved source snapshots yet. <Link href="/library">Import papers and save their passages in Library</Link>, then <a href="#prepare-search">prepare a source snapshot below</a> and refresh this list.</p>}
        {parent && <ul className="hybrid-source-list">{parent.members.map(member => <li key={member.document_id}><strong>{member.title}</strong><span>{member.coverage.replaceAll("_", " ")} · {member.chunk_count} passages</span></li>)}</ul>}
        <button type="button" className="button primary" disabled={!parent || state.preparing} onClick={() => void controller.current?.prepare()}>{state.preparing ? "Preparing search…" : "Prepare search"}</button>
        <p className="small muted">Preparation checks that search can use each saved paper version.</p>
        {state.notice && <p role="status" className="small">{state.notice}</p>}
        <label>Search-ready snapshot
          <select value={snapshot?.id ?? ""} onChange={event => void controller.current?.selectSnapshot(event.target.value)}>
            <option value="">Choose a snapshot to search</option>
            {state.snapshots.map(item => <option key={item.id} value={item.id}>{snapshotStatus[item.status]} · {item.members.length} documents · {new Date(item.created_at).toLocaleString()} · {item.id.slice(0, 8)}</option>)}
          </select>
        </label>
        {snapshot && <div className="hybrid-readiness">
          <p role="status"><strong>{snapshotStatus[snapshot.status]}</strong> · attempt {snapshot.attempt} / {snapshot.max_attempts}</p>
          {snapshot.status === "indexing" && <p className="small">{pollStopped ? "Automatic refresh paused after two minutes. Refresh status to continue checking." : "The app is checking the saved papers for search. Status refreshes for up to two minutes."}</p>}
          {snapshot.status === "revoked" && <p className="inline-note">A saved source changed or became unavailable. Check it in Library and prepare a new source snapshot.</p>}
          {snapshot.error_code && <p className="inline-note">Preparation stopped safely: {snapshot.error_code.replaceAll("_", " ")}. Review local setup and source eligibility before retrying.</p>}
          <div className="hybrid-actions">
            <button type="button" className="quiet" onClick={() => void controller.current?.refresh()}>Refresh status</button>
            {snapshot.retryable && snapshot.attempt < snapshot.max_attempts && <button type="button" className="quiet" disabled={state.preparing} onClick={() => void controller.current?.prepare(true)}>Retry preparation</button>}
          </div>
          <details><summary>Exact paper versions and search settings</summary>
            <p className="small">Snapshot <code>{snapshot.id}</code> · parent <code>{snapshot.dense_snapshot_id}</code></p>
            <ul className="hybrid-source-list">{snapshot.members.map(member => <li key={member.document_id}>
              <strong>{member.title}</strong><span>{member.coverage.replaceAll("_", " ")}</span>
              <span>Document {member.document_id}<br/>Version {member.version_id}<br/>Metadata revision {member.metadata_revision_id}<br/>Chunk set {member.chunk_set_id}</span>
            </li>)}</ul>
            <p className="small">Configuration <code>{snapshot.configuration_hash}</code></p>
            <p className="small">text-embedding-3-small · 1536 dimensions · cosine</p>
          </details>
          <OperationDetails usage={snapshot.usage} events={snapshot.events} traceId={snapshot.trace_id} delivery={snapshot.trace_delivery_status}/>
        </div>}
        </>}
      </section>
    </div>
    {result && <EvidenceContext key={result.id} search={result} question={state.question}/>}
    {result && <section className="surface hybrid-results" aria-label="Retrieved hybrid passages">
      <h3>Retrieved passages</h3>
      <p className="small muted">{hybridScopeSummary(result.scope_counts)}</p>
      <p className="small muted">{result.results.length} passages · {result.candidate_count} distinct branch candidates · {result.rejected_count} rejected · {result.cached ? "saved result, scope revalidated" : "new search"}. These are document and chunk counts, not study or participant counts.</p>
      {result.warnings.length > 0 && <ul className="inline-note">{result.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>}
      {!result.results.length && <p role="status">No eligible passages were returned. Review the filters, unknown metadata, or selected sources.</p>}
      <ol className="hybrid-passages">{result.results.map(candidate => <li key={candidate.chunk_id}>
        <h4>{candidate.rank}. {candidate.title}</h4>
        <p className="small muted">Combined rank {candidate.rank} · {candidate.coverage.replaceAll("_", " ")} · {candidate.section_path.join(" / ") || "Unlabelled section"} · {candidate.token_count} tokens</p>
        <pre className="chunk-source-text">{candidate.text}</pre>
        {!candidate.quantitative_extraction_eligible && <p className="small inline-note">Source review required before quantitative extraction.</p>}
        <div className="hybrid-actions">
          {candidate.source_url && <a className="text-link" href={candidate.source_url} target="_blank" rel="noreferrer">Open canonical source ↗</a>}
          <button type="button" className="quiet" onClick={() => void controller.current?.inspect(candidate.chunk_id)}>Inspect exact passage and source excerpts</button>
        </div>
        <details><summary>Compare retrieval ranks for this passage</summary>
          <p className="small">Combined: {candidate.rank} · dense: {candidate.dense_rank ?? "absent"} · lexical: {candidate.lexical_rank ?? "absent"}</p>
          <p className="small">Fusion score: {candidate.score.toFixed(8)} · cosine: {candidate.dense_score?.toFixed(6) ?? "absent"} · lexical rank score: {candidate.lexical_score?.toFixed(6) ?? "absent"}</p>
          <p className="small muted">{hybridScoreExplanation}</p>
          <p className="small muted">Chunk <code>{candidate.chunk_id}</code></p>
        </details>
      </li>)}</ol>
      <details className="hybrid-advanced"><summary>Compare dense, lexical, and combined retrieval</summary>
        <p className="small muted">Both branches use the same eligible source scope. Empty successful branches contribute zero; a failed branch stops the search.</p>
        <p className="small muted">{hybridScoreExplanation}</p>
        <div className="hybrid-table-wrap"><table><caption>Candidate branch ranks and combined results</caption><thead><tr><th scope="col">Chunk</th><th scope="col">Dense</th><th scope="col">Lexical</th><th scope="col">Combined</th></tr></thead>
          <tbody>{[...new Set([...result.branches.dense.hits, ...result.branches.lexical.hits].map(hit => hit.chunk_id))].map(id => <tr key={id}><th scope="row"><code>{id}</code></th><td>{result.branches.dense.hits.find(hit => hit.chunk_id === id)?.rank ?? "absent"}</td><td>{result.branches.lexical.hits.find(hit => hit.chunk_id === id)?.rank ?? "absent"}</td><td>{result.results.find(item => item.chunk_id === id)?.rank ?? "outside limit"}</td></tr>)}</tbody>
        </table></div>
      </details>
      <OperationDetails usage={result.usage} events={result.events} traceId={result.trace_id} delivery={result.trace_delivery_status} search={result}/>
    </section>}
    {state.inspecting && <p role="status">Loading exact passage and mapped source excerpts…</p>}
    {state.detail && result && <section className="surface hybrid-inspection" aria-label="Exact hybrid passage inspection">
      <h3>Exact passage and source boundaries</h3>
      <p className="small muted">Chunk <code>{state.detail.chunk.id}</code>. Highlighted excerpts map directly to the saved passage; surrounding text is source context.</p>
      <pre className="chunk-source-text">{state.detail.chunk.text}</pre>
      <ol>{state.detail.source_excerpts.map((excerpt, index) => {
        const marked = highlightSourceExcerpt(excerpt);
        return <li key={`${excerpt.source_span_id}:${index}`}>
          <p className="small">{excerpt.section_path.join(" / ")} · {state.detail!.chunk.span_mappings[index].role.replaceAll("_", " ")} · source characters {excerpt.source_start}–{excerpt.source_end} (end exclusive)</p>
          <pre className="chunk-source-text"><span className="chunk-context">{marked.before}</span><mark>{marked.highlight}</mark><span className="chunk-context">{marked.after}</span></pre>
        </li>;
      })}</ol>
    </section>}
  </section>;
}
