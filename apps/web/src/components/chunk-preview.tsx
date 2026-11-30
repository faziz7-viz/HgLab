"use client";

import { useEffect, useId, useRef, useState } from "react";
import { apiJson, complexTableExclusionLabel, type DocumentSummary, type Version } from "../lib/ingestion";
import { buildChunkPayload, CHUNK_PAGE_SIZE, chunkEligibility, chunkSegments, createChunkPreview, emptyChunkPreview, highlightSourceExcerpt, type ChunkDetail, type SpanMapping } from "../lib/chunking";

const roleLabels:Record<SpanMapping["role"],string>={body:"Source text",overlap:"Overlap",table_header:"Table header",table_row:"Table row"};
function sectionLabel(path:string[]){return path.join(" / ")||"Unlabelled section";}
const exclusionLabels:Record<string,string>={
  complex_table_requires_review:"The table has complex or unreadable structure. Review the original table before using its values.",
  explicit_leading_table_headers_required:"Column headers could not be established from this source version. The table needs review.",
  table_structure_requires_review:"The row and column structure could not be established reliably.",
  table_text_structure_mismatch:"The parsed table text does not match its recorded rows and columns.",
  multiline_table_cells_require_review:"Some cells contain line breaks or tabs, so their row and column relationships need review.",
  table_row_with_headers_exceeds_token_budget:"A complete row and its column headers exceed the maximum tokens. The row was not cut apart.",
  repeated_table_headers_exceed_overlap_budget:"Repeating the column headers would exceed the overlap budget. Try a larger overlap or review the source table.",
};
function exclusionLabel(reason:string){return exclusionLabels[reason]??"This passage could not be safely chunked. Review the source and its recorded exclusion reason.";}
function warningLabel(warning:string){
  const labels:Record<string,string>={
    "linked_table_context:consult_caption_and_footnotes":"Interpret this table with its linked caption and footnotes.",
    "linked_table_requires_review:quantitative_extraction_excluded":"The linked table needs review. This chunk is excluded from quantitative extraction.",
    "pdf_layout_not_reconstructed:quantitative_extraction_requires_review":"The PDF table layout was not reconstructed. Review the source before using numbers.",
    "pdf_layout_not_reconstructed:tables_require_review":"The PDF table layout was not reconstructed. Its tables need source review.",
  };
  if(labels[warning])return labels[warning];
  const complex=complexTableExclusionLabel(warning);
  if(complex)return complex;
  if(warning.startsWith("table_unreadable:"))return `Table ${warning.slice("table_unreadable:".length)} could not be read. Inspect the original source.`;
  if(warning.startsWith("unreadable_pdf_page:"))return `PDF page ${warning.slice("unreadable_pdf_page:".length)} could not be read.`;
  return warning.replaceAll("_"," ");
}

function ChunkComparison({detail}:{detail:ChunkDetail}) {
  const {chunk,source_excerpts}=detail,segments=chunkSegments(detail);
  return <>
    <div className="chunk-comparison-heading"><h4>Chunk {chunk.ordinal+1} · {sectionLabel(chunk.section_path)}</h4><p className="small muted">{chunk.kind}{chunk.table_id?` · table ${chunk.table_id}`:""}</p></div>
    <dl className="chunk-metrics" aria-label="Actual chunk token counts">
      <div><dt>Chunk tokens</dt><dd>{chunk.token_count}</dd></div><div><dt>Actual overlap</dt><dd>{chunk.overlap_token_count}</dd></div><div><dt>Repeated header</dt><dd>{chunk.repeated_header_token_count}</dd></div><div><dt>With title + section</dt><dd>{chunk.embedding_input_token_count}</dd></div>
    </dl>
    {!chunk.quantitative_extraction_eligible&&<p className="inline-note"><strong>Source review required.</strong> This chunk is excluded from quantitative extraction.</p>}
    {chunk.warnings.length>0&&<ul className="small chunk-warnings">{chunk.warnings.map((warning,index)=><li key={index} title={warning}>{warningLabel(warning)}</li>)}</ul>}
    <p className="small chunk-legend"><span className="chunk-role-overlap">Overlap</span> · <span className="chunk-role-table_header">Table header</span> · <span className="chunk-role-separator">Inserted separator</span>. Separators are generated formatting and are not source quotations.</p>
    <div className="chunk-comparison">
      <section aria-label="Chunk text"><h5>Exact chunk text</h5><pre className="chunk-source-text">{segments.map(part=><span key={part.start} className={`chunk-role-${part.role}`} title={part.role==="separator"?"Inserted separator · not source text":roleLabels[part.role]}>{part.text}</span>)}</pre></section>
      <section aria-label="Original source excerpts"><h5>Original source excerpts</h5><p className="small muted">Highlighted text is the exact mapped source. Surrounding text is context. All offsets count Unicode characters, starting at zero.</p><ol className="chunk-excerpts">{source_excerpts.map((excerpt,index)=>{
        const highlighted=highlightSourceExcerpt(excerpt),mapping=chunk.span_mappings[index];
        return <li key={`${excerpt.source_span_id}:${index}`}><p className="small"><strong>{roleLabels[mapping.role]}</strong> · {sectionLabel(excerpt.section_path)}{excerpt.paragraph_id?` · paragraph ${excerpt.paragraph_id}`:""}{excerpt.page_label?` · page ${excerpt.page_label}`:""}{excerpt.table_id?` · table ${excerpt.table_id}`:""}</p><pre className="chunk-source-text"><span className="chunk-context">{highlighted.before}</span><mark className={`chunk-role-${mapping.role}`}>{highlighted.highlight}</mark><span className="chunk-context">{highlighted.after}</span></pre><p className="small muted">Source characters {excerpt.source_start}–{excerpt.source_end} · artifact {excerpt.artifact_start}–{excerpt.artifact_end} · end exclusive<br/>Span <code>{excerpt.source_span_id}</code></p></li>;
      })}</ol></section>
    </div>
    <details className="chunk-provenance"><summary>Chunk provenance and title / section context</summary><dl className="source-metadata"><div><dt>Chunk ID</dt><dd><code>{chunk.id}</code></dd></div><div><dt>Chunk set</dt><dd><code>{chunk.chunk_set_id}</code></dd></div><div><dt>Source version</dt><dd><code>{chunk.document_version_id}</code></dd></div><div><dt>Parser / splitter</dt><dd>{chunk.parser_version}<br/>{chunk.splitter_version}</dd></div><div><dt>Text SHA-256</dt><dd><code>{chunk.text_hash}</code></dd></div><div><dt>Context input SHA-256</dt><dd><code>{chunk.embedding_input_hash}</code></dd></div></dl><p className="small muted">The title and section are included in this prepared input. Embedding status is tracked separately for each source snapshot in Question.</p><pre className="raw-source-text">{chunk.embedding_input}</pre></details>
  </>;
}

export function ChunkPreview({document,version}:{document:DocumentSummary;version:Version}) {
  const headingId=useId(),[state,setState]=useState(emptyChunkPreview),[maxTokens,setMaxTokens]=useState("500"),[overlapTokens,setOverlapTokens]=useState("75"),[exclusionLimit,setExclusionLimit]=useState(20);
  const controller=useRef<ReturnType<typeof createChunkPreview>|null>(null),ineligible=chunkEligibility(document,version);
  const selectedSet=state.sets.find(set=>set.id===state.selectedSetId);
  useEffect(()=>{
    setState(emptyChunkPreview());if(ineligible)return;
    const next=createChunkPreview({documentId:document.id,versionId:version.id,request:apiJson,onChange:setState});controller.current=next;void next.loadSets();
    return ()=>{next.dispose();if(controller.current===next)controller.current=null;};
  },[document.id,version.id,ineligible]);
  useEffect(()=>{if(selectedSet){setMaxTokens(String(selectedSet.config.max_tokens));setOverlapTokens(String(selectedSet.config.overlap_tokens));}setExclusionLimit(20);},[selectedSet?.id]);
  let configError="";try{buildChunkPayload(version.id,maxTokens,overlapTokens);}catch(cause){configError=cause instanceof Error?cause.message:"Check the token settings.";}
  const selectedOrdinal=state.chunks.find(chunk=>chunk.id===state.selectedChunkId)?.ordinal??state.pageCursor;
  return <section className="chunk-preview" aria-labelledby={headingId}>
    <div className="chunk-preview-heading"><div><span className="eyebrow">M04 · source boundaries</span><h3 id={headingId}>Token chunk preview</h3></div><span className="pill subtle">Source inspection</span></div>
    <p className="small muted">Inspect exact passages and their source boundaries before retrieval. Token counting runs locally and makes no model request. Saved sets preserve their source version and settings.</p>
    {ineligible?<p className="inline-note">{ineligible}</p>:<>
      {version.access_level==="abstract_only"&&<p className="inline-note"><strong>Abstract-only coverage.</strong> These chunks cover the acquired abstract; full text is not available in this version.</p>}
      <form className="chunk-settings" onSubmit={event=>{event.preventDefault();void controller.current?.build(maxTokens,overlapTokens);}}>
        <fieldset disabled={state.building||state.loadingSets}><legend>Chunk settings</legend><div className="chunk-setting-fields"><label>Maximum tokens<input type="number" min={100} max={1000} step={1} value={maxTokens} onChange={event=>setMaxTokens(event.target.value)} required/><span className="small muted">100–1,000 per chunk</span></label><label>Overlap target<input type="number" min={0} max={Math.min(200,Number(maxTokens)-1)} step={1} value={overlapTokens} onChange={event=>setOverlapTokens(event.target.value)} required/><span className="small muted">0–200; below maximum</span></label></div><div className="chunk-presets" aria-label="Token setting presets"><span className="small muted">Presets</span>{[[300,50],[500,75],[800,100]].map(([max,overlap])=><button key={max} type="button" className="quiet" aria-pressed={maxTokens===String(max)&&overlapTokens===String(overlap)} onClick={()=>{setMaxTokens(String(max));setOverlapTokens(String(overlap));}}>{max} / {overlap}{max===500?" · default":""}</button>)}</div></fieldset>
        <p className="small muted">The overlap is a maximum, not a promise. Section boundaries, tables and the chunk limit can reduce it.</p>
        {configError&&<p className="validation-message" role="alert">{configError}</p>}
        <button className="button primary" type="submit" disabled={!!configError||state.building||state.loadingSets}>{state.building?"Preparing chunk set…":"Create or reuse chunk set"}</button>
      </form>
      {state.buildError&&<p className="validation-message" role="alert">{state.buildError}</p>}{state.notice&&<p className="small" role="status">{state.notice}</p>}
      {state.loadingSets&&<p className="small" role="status">Loading saved chunk sets…</p>}
      {state.setsError&&<p className="validation-message" role="alert">{state.setsError} <button type="button" className="text-button" onClick={()=>void controller.current?.loadSets()}>Retry saved sets</button></p>}
      {state.sets.length>0?<label className="version-picker">Saved chunk sets<select value={state.selectedSetId} onChange={event=>controller.current?.selectSet(event.target.value)}>{state.sets.map(set=><option key={set.id} value={set.id}>{set.config.max_tokens} max / {set.config.overlap_tokens} overlap · {set.chunk_count} chunks · {set.id.slice(0,8)}</option>)}</select></label>:!state.loadingSets&&!state.setsError&&<p className="small muted">No saved chunk set for this version. Create one with the settings above.</p>}
      {selectedSet&&<>
        <p className="small chunk-set-summary"><strong>{selectedSet.chunk_count} chunks</strong> · {selectedSet.coverage.replaceAll("_"," ")} · {selectedSet.total_text_tokens.toLocaleString()} total chunk tokens · {selectedSet.total_overlap_tokens.toLocaleString()} overlap tokens<br/>Saved {new Date(selectedSet.created_at).toLocaleString()} · {selectedSet.config.tokenizer} {selectedSet.config.tokenizer_version}</p>
        {selectedSet.exclusions.length>0&&<section className="chunk-exclusions" aria-label="Excluded source passages"><h4>{selectedSet.exclusions.length} excluded passages · source review required</h4><p className="small">These passages were not safely chunked. Table exclusions require review of the original table before quantitative extraction.</p><ul>{selectedSet.exclusions.slice(0,exclusionLimit).map((excluded,index)=><li key={`${excluded.source_span_id}:${index}`} title={excluded.reason}><strong>{excluded.table_id?`Table ${excluded.table_id}`:sectionLabel(excluded.section_path)}</strong> · {exclusionLabel(excluded.reason)}<br/><span className="muted">{sectionLabel(excluded.section_path)} · span {excluded.source_span_id.slice(0,8)}</span></li>)}</ul>{exclusionLimit<selectedSet.exclusions.length&&<button type="button" className="text-button" onClick={()=>setExclusionLimit(value=>value+20)}>Show more exclusions ({selectedSet.exclusions.length-exclusionLimit} remaining)</button>}</section>}
        {selectedSet.warnings.length>0&&<details><summary>Chunk set warnings ({selectedSet.warnings.length})</summary><ul className="small">{selectedSet.warnings.map((warning,index)=><li key={index} title={warning}>{warningLabel(warning)}</li>)}</ul></details>}
        <details><summary>Saved set provenance</summary><dl className="source-metadata"><div><dt>Set ID</dt><dd><code>{selectedSet.id}</code></dd></div><div><dt>Parsed artifact SHA-256</dt><dd><code>{selectedSet.parsed_artifact_hash}</code></dd></div><div><dt>Configuration SHA-256</dt><dd><code>{selectedSet.config_hash}</code></dd></div><div><dt>Parser / splitter</dt><dd>{selectedSet.parser_version}<br/>{selectedSet.config.splitter_version}</dd></div><div><dt>Boundary / table policies</dt><dd>{selectedSet.config.boundary_policy}<br/>{selectedSet.config.table_policy}</dd></div><div><dt>Tokens with title / section</dt><dd>{selectedSet.total_embedding_input_tokens.toLocaleString()}</dd></div></dl></details>
        {selectedSet.chunk_count>0&&<>
          <nav className="chunk-jump" aria-label="Jump to chunk"><span className="small">Inspect a boundary</span><button type="button" className="quiet" onClick={()=>void controller.current?.goToOrdinal(0)}>First</button><button type="button" className="quiet" onClick={()=>void controller.current?.goToOrdinal(Math.floor((selectedSet.chunk_count-1)/2))}>Middle</button><button type="button" className="quiet" onClick={()=>void controller.current?.goToOrdinal(selectedSet.chunk_count-1)}>Last</button></nav>
          <ol className="chunk-list" aria-label="Chunks in this page" start={state.pageCursor+1}>{state.chunks.map(chunk=><li key={chunk.id}><button type="button" className={state.selectedChunkId===chunk.id?"selected":""} aria-current={state.selectedChunkId===chunk.id?"true":undefined} onClick={()=>void controller.current?.selectChunk(chunk.id)}><strong>{chunk.ordinal+1}. {sectionLabel(chunk.section_path)}</strong><span>{chunk.kind} · {chunk.token_count} tokens · {chunk.overlap_token_count} overlap{chunk.repeated_header_token_count?` · ${chunk.repeated_header_token_count} repeated header`:""}{!chunk.quantitative_extraction_eligible?" · source review required":""}</span></button></li>)}</ol>
          <nav className="chunk-pagination" aria-label="Chunk pages"><button type="button" className="quiet" disabled={state.pageCursor===0||state.loadingPage} onClick={()=>void controller.current?.goToOrdinal(state.pageCursor-CHUNK_PAGE_SIZE)}>Previous page</button><span className="small">{state.loadingPage?"Loading…":`${state.pageCursor+1}–${Math.min(state.pageCursor+state.chunks.length,selectedSet.chunk_count)} of ${selectedSet.chunk_count}`}</span><button type="button" className="quiet" disabled={!state.nextCursor||state.loadingPage} onClick={()=>void controller.current?.goToOrdinal(Number(state.nextCursor))}>Next page</button></nav>
        </>}
        {state.loadingPage&&<p className="small" role="status">Loading chunk page…</p>}{state.pageError&&<p className="validation-message" role="alert">{state.pageError} <button type="button" className="text-button" onClick={()=>void controller.current?.goToOrdinal(state.pageCursor,true)}>Retry chunk page</button></p>}
        {state.loadingDetail&&<p className="small" role="status">Loading chunk and exact source excerpts…</p>}{state.detailError&&<p className="validation-message" role="alert">{state.detailError} <button type="button" className="text-button" onClick={()=>void controller.current?.selectChunk(state.selectedChunkId)}>Retry comparison</button></p>}
        {state.detail&&<><nav className="chunk-detail-navigation" aria-label="Adjacent chunks"><button type="button" className="quiet" disabled={selectedOrdinal===0} onClick={()=>void controller.current?.goToOrdinal(selectedOrdinal-1)}>← Previous chunk</button><span className="small">Chunk {selectedOrdinal+1} of {selectedSet.chunk_count}</span><button type="button" className="quiet" disabled={selectedOrdinal===selectedSet.chunk_count-1} onClick={()=>void controller.current?.goToOrdinal(selectedOrdinal+1)}>Next chunk →</button></nav><ChunkComparison detail={state.detail}/></>}
        {selectedSet.chunk_count===0&&<p className="inline-note">This set has no included chunks. Review its exclusions and source warnings.</p>}
      </>}
    </>}
  </section>;
}
