import type {HybridCandidate, HybridSearchResult} from "./hybrid";
import type {ChunkDetail} from "./chunking";
import {chunkSegments} from "./chunking.ts";
import {normalizeQuestion} from "./retrieval.ts";
import {assertContextBinding, validateContext} from "./context-validation.ts";

export type ContextRequest = {search_id: string; question: string};
export type ContextCandidate = {candidate: HybridCandidate; rerank_rank: number | null; rerank_score: number | null; included: boolean; exclusion_reason: null | "document_limit" | "token_budget" | "chunk_limit" | "not_in_rerank_top_n"};
export type ContextResult = {
  id: string; search_id: string; snapshot_id: string; query_hash: string; configuration_hash: string; created_at: string; cached: boolean;
  mode: "reranked" | "fused_fallback" | "empty"; model: "bge-reranker-v2-m3"; warnings: string[];
  candidates: ContextCandidate[]; context_chunk_ids: string[]; context_tokens: number;
  usage: {rerank_calls: number; rerank_units: number | null; estimated_rerank_usd: number; reserved_rerank_usd: number; uncertain: boolean; cost_status: "partial"};
  trace_id: string; trace_delivery_status: string;
};
export type ContextState = {result: ContextResult | null; detail: ChunkDetail | null; preparing: boolean; inspecting: boolean; error: string};
export const emptyContextState = (): ContextState => ({result: null, detail: null, preparing: false, inspecting: false, error: ""});

/** One controller belongs to one immutable saved search and question. */
export function createEvidenceContext({search, question, request, onChange}: {search: HybridSearchResult; question: string; request: (path: string, init?: RequestInit) => Promise<unknown>; onChange: (state: ContextState) => void}) {
  let active = true, state = emptyContextState();
  const pending = new Map<string, AbortController>();
  // Keep the operation key through cancellation/ambiguous failures. The server may have completed it.
  const key = crypto.randomUUID();
  function publish(patch: Partial<ContextState>) { if (active) {state = {...state, ...patch}; onChange(state);} }
  function stop() {for (const controller of pending.values()) controller.abort(); pending.clear();}
  function start(slot: string) {
    pending.get(slot)?.abort(); const controller = new AbortController(); pending.set(slot, controller);
    return {signal: AbortSignal.any([controller.signal, AbortSignal.timeout(slot === "context" ? 70000 : 35000)]), current: () => active && pending.get(slot) === controller && !controller.signal.aborted};
  }
  const message = (cause: unknown) => cause instanceof Error ? cause.message : "Evidence context could not be loaded.";
  async function prepare() {
    if (!active || state.preparing) return;
    stop(); const operation = start("context"); publish({preparing: true, inspecting: false, result: null, detail: null, error: ""});
    try {
      if (!normalizeQuestion(question) || Array.from(question).length > 2000) throw new Error("Enter a question of at most 2,000 characters.");
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(normalizeQuestion(question)));
      const hash = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
      if (!operation.current()) return;
      if (hash !== search.query_hash) throw new Error("The question changed. Search again before preparing context.");
      const result = validateContext(await request("/api/contexts", {method: "POST", headers: {"Content-Type": "application/json", "Idempotency-Key": key}, body: JSON.stringify({search_id: search.id, question}), signal: operation.signal}));
      if (!operation.current()) return;
      assertContextBinding(result, search); publish({result});
    } catch (cause) {if (operation.current()) publish({error: message(cause)});}
    finally {if (operation.current()) publish({preparing: false});}
  }
  async function inspect(id: string) {
    const result = state.result, candidate = result?.candidates.find(row => row.candidate.chunk_id === id)?.candidate;
    if (!active || !candidate) return;
    const operation = start("detail"); publish({detail: null, inspecting: true, error: ""});
    try {
      const detail = await request(`/api/chunks/${id}`, {signal: operation.signal}) as ChunkDetail;
      if (!operation.current() || state.result !== result) return;
      const chunk = detail.chunk;
      if (chunk.id !== id || chunk.document_id !== candidate.document_id || chunk.document_version_id !== candidate.version_id || chunk.chunk_set_id !== candidate.chunk_set_id || chunk.text !== candidate.text || chunk.token_count !== candidate.token_count || chunk.quantitative_extraction_eligible !== candidate.quantitative_extraction_eligible) throw new Error("The source chunk does not match this context passage.");
      chunkSegments(detail); publish({detail});
    } catch (cause) {if (operation.current()) publish({error: message(cause)});}
    finally {if (operation.current()) publish({inspecting: false});}
  }
  return {prepare, inspect, cancel() {stop(); publish({preparing: false, inspecting: false, result: null, detail: null, error: ""});}, dispose() {stop(); active = false;}};
}
