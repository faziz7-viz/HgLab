import type {Candidate, EmbeddingConfig, Member, Snapshot, Stage, Usage} from "./retrieval";
import type {AnnotationList} from "./ingestion";
import {annotationLines} from "./ingestion.ts";
export type FilterSpec = {
  year_min: number | null; year_max: number | null;
  source_types: ("primary_research" | "review" | "abstract" | "supplement")[];
  full_text_only: boolean; human_status: "human" | "nonhuman" | null;
  target_ids: string[]; phenotype_ids: string[]; ancestries: string[]; include_unknown: boolean;
  variant_ids?: string[]; study_types?: string[];
};
export type Parameters = {dense_top_k: number; lexical_top_k: number; fused_top_k: number; rrf_k: number};
export type HybridSnapshot = {
  id: string; dense_snapshot_id: string; status: "indexing" | "ready" | "failed" | "revoked";
  created_at: string; configuration_hash: string; lexical_config_hash: string; config: EmbeddingConfig;
  members: Member[]; chunk_count: number; attempt: number; max_attempts: 3; retryable: boolean;
  error_code: string | null; usage: Usage; events: Stage[]; trace_id: string; trace_delivery_status: string;
};
export type HybridOptions = {
  dense_snapshots: Snapshot[]; defaults: Parameters;
  lexical_config: {version: "m06-lexical-v1"; english_config: "english"; identifier_config: "simple"; ranking: "ts_rank_cd+exact-identifiers"};
  unavailable_metadata: ("human_status" | AnnotationList)[];
};
export type BranchHit = {chunk_id: string; rank: number; score: number; exact_match_count: number};
export type Branch = {status: "succeeded" | "skipped_empty_scope"; hits: BranchHit[]};
export type HybridCandidate = Candidate & {dense_rank: number | null; lexical_rank: number | null; dense_score: number | null; lexical_score: number | null};
export type ScopeCounts = {total_documents: number; total_chunks: number; eligible_documents: number; eligible_chunks: number; excluded_unknown_documents: number; excluded_unknown_chunks: number};
export type HybridSearchResult = {
  id: string; snapshot_id: string; created_at: string; query_hash: string; configuration_hash: string;
  filters: FilterSpec; parameters: Parameters; cached: boolean; retrieval_mode: "hybrid";
  branches: {dense: Branch; lexical: Branch}; results: HybridCandidate[]; scope_counts: ScopeCounts;
  candidate_count: number; rejected_count: number; warnings: string[]; usage: Usage; events: Stage[];
  trace_id: string; trace_delivery_status: string;
};
export type HybridRequest = {snapshot_id: string; question: string; filters: FilterSpec; parameters: Parameters};
export const defaultFilters = (): FilterSpec => ({year_min: null, year_max: null, source_types: [], full_text_only: false, human_status: null, target_ids: [], phenotype_ids: [], ancestries: [], include_unknown: false});
export const defaultParameters = (): Parameters => ({dense_top_k: 40, lexical_top_k: 40, fused_top_k: 80, rrf_k: 60});

import type {ChunkDetail} from "./chunking";
import {chunkSegments} from "./chunking.ts";
import {normalizeQuestion} from "./retrieval.ts";
import {assertFrozenMembers, validateSnapshot} from "./retrieval-validation.ts";
import {assertHybridBinding, assertHybridMembers, validateFilters, validateHybridEnvelope, validateHybridOptions, validateHybridPage, validateHybridSearch, validateHybridSnapshot, validateParameters} from "./hybrid-validation.ts";

export type HybridState = {
  options: HybridOptions | null; snapshots: HybridSnapshot[]; denseSnapshotId: string;
  snapshot: HybridSnapshot | null; question: string; filters: FilterSpec; parameters: Parameters;
  result: HybridSearchResult | null; detail: ChunkDetail | null;
  loading: boolean; preparing: boolean; searching: boolean; inspecting: boolean; error: string; notice: string;
};
export const emptyHybridState = (): HybridState => ({options: null, snapshots: [], denseSnapshotId: "", snapshot: null, question: "", filters: defaultFilters(), parameters: defaultParameters(), result: null, detail: null, loading: false, preparing: false, searching: false, inspecting: false, error: "", notice: ""});
async function questionHash(question: string) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(normalizeQuestion(question)));
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
}
/** Each request owns a slot, so a transport ignoring abort cannot restore stale passages. */
export function createHybridSearch({request, onChange}: {request: (path: string, init?: RequestInit) => Promise<unknown>; onChange: (state: HybridState) => void}) {
  let state = emptyHybridState(), active = true;
  let directParent: Snapshot | null = null;
  const pending = new Map<string, AbortController>();
  function publish(patch: Partial<HybridState>) { if (active) { state = {...state, ...patch}; onChange(state); } }
  function cancel(...slots: string[]) { for (const slot of slots) { pending.get(slot)?.abort(); pending.delete(slot); } }
  function start(slot: string) {
    cancel(slot); const controller = new AbortController(); pending.set(slot, controller);
    return {signal: AbortSignal.any([controller.signal, AbortSignal.timeout(slot === "search" ? 70000 : 35000)]), current: () => active && pending.get(slot) === controller && !controller.signal.aborted};
  }
  const message = (cause: unknown) => cause instanceof Error ? cause.message : "The local hybrid request could not be completed.";
  function invalidateResults() { cancel("search", "detail"); publish({result: null, detail: null, searching: false, inspecting: false}); }
  function clearSelection() {
    directParent = null;
    cancel("load", "prepare", "snapshot"); invalidateResults();
    publish({snapshot: null, loading: false, preparing: false, error: "", notice: ""});
  }
  function currentReady(snapshot: HybridSnapshot) { return state.snapshot?.status === "ready" && state.snapshot.id === snapshot.id && state.snapshot.configuration_hash === snapshot.configuration_hash; }
  function parentEligible(id: string, options = state.options) {
    return directParent?.id === id && directParent.status === "dense_ready" || !!options?.dense_snapshots.some(item => item.id === id);
  }
  function clearScope() { clearSelection(); publish({denseSnapshotId: ""}); }
  function adoptSnapshot(rawSnapshot: unknown, rawParent: unknown) {
    clearScope();
    try {
      const snapshot = validateHybridSnapshot(rawSnapshot), parent = validateSnapshot(rawParent);
      if (snapshot.status !== "ready" || parent.status !== "dense_ready" || snapshot.dense_snapshot_id !== parent.id || JSON.stringify(snapshot.config) !== JSON.stringify(parent.config)) throw Error("The complete source snapshot is not ready.");
      assertHybridMembers(snapshot, parent.members);
      directParent = parent;
      publish({snapshot, denseSnapshotId: parent.id});
      return true;
    } catch (cause) { publish({error: message(cause)}); return false; }
  }
  async function checkedDirectParent(parent: Snapshot, signal: AbortSignal) {
    const updated = validateSnapshot(await request(`/api/corpus-snapshots/${parent.id}`, {signal}));
    if (updated.id !== parent.id || updated.status !== "dense_ready" || updated.configuration_hash !== parent.configuration_hash || JSON.stringify(updated.config) !== JSON.stringify(parent.config)) throw Error("The complete source snapshot changed or is no longer ready.");
    assertFrozenMembers(updated, parent.members);
    return updated;
  }
  function selectDense(id: string) { clearSelection(); publish({denseSnapshotId: state.options?.dense_snapshots.some(item => item.id === id) ? id : ""}); }
  function setQuestion(question: string) { invalidateResults(); publish({question, error: ""}); }
  function setFilters(filters: FilterSpec) { invalidateResults(); publish({filters: {...filters}, error: ""}); }
  function setAnnotationFilter(field:AnnotationList, text:string){setFilters({...state.filters,[field]:annotationLines(text)});}
  function setParameters(parameters: Parameters) { invalidateResults(); publish({parameters: {...parameters}, error: ""}); }
  function assertSnapshotIdentity(updated: HybridSnapshot, expected: HybridSnapshot) {
    if (updated.id !== expected.id || updated.dense_snapshot_id !== expected.dense_snapshot_id || updated.configuration_hash !== expected.configuration_hash || updated.lexical_config_hash !== expected.lexical_config_hash || JSON.stringify(updated.config) !== JSON.stringify(expected.config)) throw new Error("The saved snapshot identity changed.");
    assertHybridMembers(updated, expected.members);
  }
  async function load() {
    const operation = start("load"); publish({loading: true, error: ""});
    try {
      const [rawOptions, rawPage] = await Promise.all([request("/api/hybrid/options", {signal: operation.signal}), request("/api/hybrid/snapshots", {signal: operation.signal})]);
      if (!operation.current()) return;
      const options = validateHybridOptions(rawOptions), snapshots = validateHybridPage(rawPage).items;
      const selected = state.snapshot;
      if (selected && directParent) {
        const [parent, updated] = await Promise.all([
          checkedDirectParent(directParent, operation.signal),
          request(`/api/hybrid/snapshots/${selected.id}`, {signal: operation.signal}).then(validateHybridSnapshot),
        ]);
        if (!operation.current()) return;
        assertSnapshotIdentity(updated, selected);
        if (updated.status !== "ready") invalidateResults();
        directParent = parent;
        publish({options, snapshots, snapshot: updated});
        return;
      }
      if (state.denseSnapshotId && !parentEligible(state.denseSnapshotId, options)) {
        cancel("snapshot", "prepare");
        invalidateResults();
        publish({preparing: false, notice: ""});
      }
      if (selected) {
        const refreshed = snapshots.find(item => item.id === selected.id);
        if (refreshed) assertSnapshotIdentity(refreshed, selected);
        const parentEligible = options.dense_snapshots.some(item => item.id === selected.dense_snapshot_id);
        if (!parentEligible || !refreshed || refreshed.status !== "ready") {
          if (!parentEligible || !refreshed || refreshed.status === "revoked") {
            cancel("snapshot", "prepare");
            publish({preparing: false, notice: ""});
          }
          invalidateResults();
          publish({snapshot: parentEligible && refreshed ? refreshed : {...selected, status: "revoked"}});
        }
      }
      publish({options, snapshots});
    } catch (cause) { if (operation.current()) { invalidateResults(); if (directParent) { directParent = null; publish({snapshot: null}); } publish({error: message(cause)}); } }
    finally { if (operation.current()) publish({loading: false}); }
  }
  async function selectSnapshot(id: string) {
    clearSelection(); const snapshot = state.snapshots.find(item => item.id === id);
    if (!snapshot) return;
    publish({snapshot, denseSnapshotId: snapshot.dense_snapshot_id}); await refresh();
  }
  async function refresh() {
    const snapshot = state.snapshot; if (!snapshot) return;
    const operation = start("snapshot");
    try {
      if (directParent) await checkedDirectParent(directParent, operation.signal);
      const updated = validateHybridSnapshot(await request(`/api/hybrid/snapshots/${snapshot.id}`, {signal: operation.signal}));
      if (!operation.current() || state.snapshot?.id !== snapshot.id || state.denseSnapshotId !== snapshot.dense_snapshot_id || !parentEligible(snapshot.dense_snapshot_id)) return;
      assertSnapshotIdentity(updated, snapshot);
      if (updated.status !== "ready") invalidateResults();
      publish({snapshot: updated, snapshots: [updated, ...state.snapshots.filter(item => item.id !== updated.id)].slice(0, 20)});
    } catch (cause) { if (operation.current()) { invalidateResults(); publish({snapshot: null, error: message(cause)}); } }
  }
  async function prepare(retry = false) {
    if (state.preparing) return;
    const parent = state.options?.dense_snapshots.find(item => item.id === state.denseSnapshotId), snapshot = state.snapshot;
    if (!parent) { publish({error: "Choose an eligible prepared dense snapshot first."}); return; }
    if (retry && (!snapshot?.retryable || snapshot.attempt >= snapshot.max_attempts)) return;
    cancel("load", "snapshot"); invalidateResults();
    const operation = start("prepare"); publish({loading: false, preparing: true, error: "", notice: ""});
    try {
      const path = retry ? `/api/hybrid/snapshots/${snapshot!.id}/retry` : "/api/hybrid/snapshots";
      const envelope = validateHybridEnvelope(await request(path, {method: "POST", headers: {"Content-Type": "application/json", ...(retry ? {} : {"Idempotency-Key": crypto.randomUUID()})}, body: JSON.stringify(retry ? {} : {dense_snapshot_id: parent.id}), signal: operation.signal}));
      if (!operation.current() || state.denseSnapshotId !== parent.id || !parentEligible(parent.id)) return;
      if (envelope.snapshot.dense_snapshot_id !== parent.id || (retry && (envelope.snapshot.id !== snapshot!.id || envelope.reused))) throw new Error("The prepared snapshot does not match the selected parent.");
      assertHybridMembers(envelope.snapshot, retry ? snapshot!.members : parent.members);
      if (JSON.stringify(envelope.snapshot.config) !== JSON.stringify(parent.config)) throw new Error("The embedding configuration differs from the selected parent.");
      if (retry) assertSnapshotIdentity(envelope.snapshot, snapshot!);
      publish({snapshot: envelope.snapshot, snapshots: [envelope.snapshot, ...state.snapshots.filter(item => item.id !== envelope.snapshot.id)].slice(0, 20), notice: envelope.reused ? "Reused the existing search setup for these paper versions." : "Search setup saved. The app will check that these paper versions can be searched."});
    } catch (cause) { if (operation.current()) publish({error: message(cause)}); }
    finally { if (operation.current()) publish({preparing: false}); }
  }
  async function search() {
    const snapshot = state.snapshot, question = state.question;
    if (!snapshot || snapshot.status !== "ready" || state.searching || state.preparing) return;
    if (!normalizeQuestion(question) || Array.from(question).length > 2000) { publish({error: "Enter a question of at most 2,000 characters."}); return; }
    let filters: FilterSpec, parameters: Parameters;
    try { filters = validateFilters(state.filters); parameters = validateParameters(state.parameters); }
    catch { publish({error: "Check the filter values and whole-number retrieval settings. The start year must not exceed the end year."}); return; }
    invalidateResults(); const operation = start("search"); publish({searching: true, error: ""});
    try {
      const body = {snapshot_id: snapshot.id, question, filters, parameters};
      const queryHash = await questionHash(question);
      if (!operation.current()) return;
      const result = validateHybridSearch(await request("/api/hybrid/search", {method: "POST", headers: {"Content-Type": "application/json", "Idempotency-Key": crypto.randomUUID()}, body: JSON.stringify(body), signal: operation.signal}));
      if (!operation.current() || !currentReady(snapshot)) return;
      assertHybridBinding(result, snapshot, body, queryHash); publish({result});
    } catch (cause) { if (operation.current()) publish({error: message(cause)}); }
    finally { if (operation.current()) publish({searching: false}); }
  }
  async function inspect(id: string) {
    const result = state.result, snapshot = state.snapshot, candidate = result?.results.find(item => item.chunk_id === id);
    if (!candidate || !snapshot || !currentReady(snapshot)) return;
    const operation = start("detail"); publish({detail: null, inspecting: true, error: ""});
    try {
      const detail = await request(`/api/chunks/${id}`, {signal: operation.signal}) as ChunkDetail;
      if (!operation.current() || !currentReady(snapshot) || state.result !== result) return;
      const chunk = detail.chunk;
      if (chunk.id !== id || chunk.document_id !== candidate.document_id || chunk.document_version_id !== candidate.version_id || chunk.chunk_set_id !== candidate.chunk_set_id || chunk.text !== candidate.text) throw new Error("The source chunk does not match this retrieved passage.");
      chunkSegments(detail); publish({detail});
    } catch (cause) { if (operation.current()) publish({error: message(cause)}); }
    finally { if (operation.current()) publish({inspecting: false}); }
  }
  return {load, selectDense, selectSnapshot, adoptSnapshot, clearScope, refresh, prepare, setQuestion, setFilters, setAnnotationFilter, setParameters, search, inspect, dispose() { active = false; cancel(...pending.keys()); }};
}
