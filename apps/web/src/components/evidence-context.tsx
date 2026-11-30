"use client";
import {useEffect, useId, useRef, useState} from "react";
import {DraftContextAction} from "./evidence-draft";
import {apiJson} from "../lib/ingestion";
import {highlightSourceExcerpt} from "../lib/chunking";
import type {ChunkDetail} from "../lib/chunking";
import type {HybridSearchResult} from "../lib/hybrid";
import {createEvidenceContext, emptyContextState, type ContextResult} from "../lib/context";

const reasons = {document_limit: "Two passages from this document already selected", token_budget: "Would exceed the 6,000-token evidence budget", chunk_limit: "Eight passages already selected", not_in_rerank_top_n: "Outside returned reranker results"};
export const contextScoreExplanation = "Rerank scores measure relevance to this question. They do not measure scientific strength, study quality, or confidence in a claim. Original combined ranks use reciprocal rank fusion; the scores have different scales and are not added.";

/** Shared result view also allows offline visual QA without adding an app simulation route. */
export function ContextResultView({result, onInspect, inspecting = false, detail = null}: {result: ContextResult; onInspect: (id: string) => void; inspecting?: boolean; detail?: ChunkDetail | null}) {
  const selected = result.context_chunk_ids.map(id => result.candidates.find(row => row.candidate.chunk_id === id)!.candidate);
  return <div className="context-result">
    <p role="status"><strong>{result.mode === "reranked" ? "Reranked context" : result.mode === "fused_fallback" ? "Fallback: original combined order" : "Empty context"}</strong> · {selected.length} passages · {result.context_tokens} / 6,000 evidence tokens</p>
    {result.mode === "fused_fallback" && <p className="inline-note" role="status">Reranking was unavailable. Selected passages retain the original combined order. Rerank ranks and scores are unavailable.</p>}
    {result.warnings.length > 0 && <ul className="inline-note">{result.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
    <p className="small muted">{contextScoreExplanation}</p>
    {!selected.length && <p className="inline-note">No passages fit this context. Review the saved search and the selection reasons below.</p>}
    <ol className="context-passages">{selected.map((candidate, index) => <li key={candidate.chunk_id}>
      <h4>{index + 1}. {candidate.title}</h4>
      <p className="small muted">{candidate.coverage.replaceAll("_", " ")} · {candidate.section_path.join(" / ") || "Unlabelled section"} · {candidate.token_count} tokens · original combined rank {candidate.rank}</p>
      <pre className="chunk-source-text">{candidate.text}</pre>
      {!candidate.quantitative_extraction_eligible && <p className="inline-note small">Source review required before quantitative extraction.</p>}
      <div className="hybrid-actions">
        {candidate.source_url && <a className="text-link" href={candidate.source_url} target="_blank" rel="noreferrer">Open canonical source ↗</a>}
        <button type="button" className="quiet" onClick={() => onInspect(candidate.chunk_id)}>Inspect exact context passage {index + 1} and source excerpts</button>
      </div>
    </li>)}</ol>
    <details className="context-ranks" open><summary>Before and after ranks and selection reasons</summary>
      <p className="small muted">Up to 30 original combined candidates; up to 10 returned reranker results. Selection allows eight chunks, two per document, within 6,000 actual evidence tokens. Text and repeated table headers remain intact.</p>
      <div className="hybrid-table-wrap" role="region" aria-label="Context candidate rank comparison" tabIndex={0}><table>
        <caption>All considered passages and relevance ranks</caption>
        <thead><tr><th scope="col">Passage</th><th scope="col">Original combined rank</th><th scope="col">Rerank rank</th><th scope="col">Relevance score</th><th scope="col">Selection</th></tr></thead>
        <tbody>{result.candidates.map(row => <tr key={row.candidate.chunk_id}>
          <th scope="row"><span>{row.candidate.title}</span><br/><code>{row.candidate.chunk_id}</code><br/><button type="button" className="quiet" aria-label={`Inspect source for original combined rank ${row.candidate.rank}`} onClick={() => onInspect(row.candidate.chunk_id)}>Inspect source</button></th>
          <td>{row.candidate.rank}</td><td>{row.rerank_rank ?? "Unavailable"}</td><td>{row.rerank_score === null ? "Unavailable" : row.rerank_score.toFixed(6)}</td>
          <td>{row.included ? "Included" : reasons[row.exclusion_reason!]}</td>
        </tr>)}</tbody>
      </table></div>
    </details>
    <details className="context-accounting"><summary>{result.cached ? "Original saved-context usage and cost" : "Context usage and partial cost"}</summary>
      {result.cached && <p className="inline-note">These figures belong to the original context operation at {result.created_at}. This cache retrieval revalidated source scope and made no new reranker call.</p>}
      <dl className="hybrid-metrics">
        <div><dt>Reranker calls / units</dt><dd>{result.usage.rerank_calls} / {result.usage.rerank_units ?? "unknown"}</dd></div>
        <div><dt>Reranker estimate / reserved</dt><dd>${result.usage.estimated_rerank_usd.toFixed(6)} / ${result.usage.reserved_rerank_usd.toFixed(6)}</dd></div>
      </dl>
      <p className="small muted">Partial cost covers this context operation. Earlier search, embedding, and storage costs are separate.{result.usage.uncertain ? " The provider outcome is uncertain. The full reservation remains charged; the request is not automatically retried." : ""}</p>
      <p className="small muted">{result.model} · trace delivery {result.trace_delivery_status} · <code>{result.trace_id}</code></p>
      <p className="small muted">Context <code>{result.id}</code> · search <code>{result.search_id}</code> · snapshot <code>{result.snapshot_id}</code></p>
      <p className="small muted">Configuration <code>{result.configuration_hash}</code></p>
    </details>
    {inspecting && <p role="status">Loading exact context passage and mapped source excerpts…</p>}
    {detail && <section className="context-inspection" aria-label="Exact context passage inspection">
      <h4>Exact passage and source boundaries</h4>
      <p className="small muted">Chunk <code>{detail.chunk.id}</code>. Highlights map directly to the saved passage. Surrounding text provides source context.</p>
      <pre className="chunk-source-text">{detail.chunk.text}</pre>
      {detail.chunk.warnings.length > 0 && <ul className="inline-note">{detail.chunk.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      <ol>{detail.source_excerpts.map((excerpt, index) => {
        const marked = highlightSourceExcerpt(excerpt);
        return <li key={`${excerpt.source_span_id}:${index}`}>
          <p className="small">{excerpt.section_path.join(" / ")} · {detail.chunk.span_mappings[index].role.replaceAll("_", " ")} · source characters {excerpt.source_start}–{excerpt.source_end} (end exclusive){excerpt.page_label ? ` · page ${excerpt.page_label}` : ""}</p>
          <pre className="chunk-source-text"><span className="chunk-context">{marked.before}</span><mark>{marked.highlight}</mark><span className="chunk-context">{marked.after}</span></pre>
        </li>;
      })}</ol>
    </section>}
  </div>;
}

export function EvidenceContext({search, question}: {search: HybridSearchResult; question: string}) {
  const heading = useId(), [state, setState] = useState(emptyContextState);
  const controller = useRef<ReturnType<typeof createEvidenceContext> | null>(null);
  useEffect(() => {
    const next = createEvidenceContext({search, question, request: apiJson, onChange: setState}); controller.current = next;
    setState(emptyContextState());
    return () => {next.dispose(); if (controller.current === next) controller.current = null;};
  }, [search, question]);
  return <section className="surface evidence-context" aria-labelledby={heading}>
    <p className="eyebrow">M07 · inspectable evidence context</p><h3 id={heading}>Prepare a focused evidence context</h3>
    <p className="small muted">Rerank the first 30 combined passages against this same question, then select a bounded set for source review. Relevance does not establish scientific support.</p>
    <div className="hybrid-actions">
      <button type="button" className="button primary" disabled={state.preparing} onClick={() => void controller.current?.prepare()}>{state.preparing ? "Preparing context…" : state.result ? "Reload saved context" : "Prepare evidence context"}</button>
      {state.preparing && <button type="button" className="quiet" onClick={() => controller.current?.cancel()}>Cancel local context request</button>}
    </div>
    <p className="small muted">Shared daily retrieval budget: $5; operation limit: $0.25. One bounded reranker request, with no automatic retries. Cancelling local display does not undo a provider operation.</p>
    {state.preparing && <p role="status">Preparing context within the saved search boundary…</p>}
    {state.error && <p className="validation-message" role="alert">{state.error}</p>}
    {state.result && <><ContextResultView result={state.result} onInspect={id => void controller.current?.inspect(id)} detail={state.detail} inspecting={state.inspecting}/><DraftContextAction context={state.result} question={question}/></>}
  </section>;
}
