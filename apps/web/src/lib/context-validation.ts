import type {ContextRequest, ContextResult} from "./context.ts";
import type {HybridSearchResult} from "./hybrid.ts";
import {validateHybridCandidate, HYBRID_ERROR_CODES} from "./hybrid-validation.ts";
import {normalizeQuestion} from "./retrieval.ts";
import {SECRET, UUID} from "./retrieval-validation.ts";

type Check = (value: unknown) => any;
function fail(): never { throw new Error("The evidence context does not match its saved search or source boundary."); }
function shape(fields: Record<string, Check>): Check { return value => {
  if (!value || typeof value !== "object" || Array.isArray(value)) fail();
  const input = value as Record<string, unknown>;
  if (Object.keys(input).length !== Object.keys(fields).length || Object.keys(input).some(key => !(key in fields))) fail();
  return Object.fromEntries(Object.entries(fields).map(([key, check]) => [key, check(input[key])]));
}; }
const str = (max = 2000): Check => value => {
  if (typeof value !== "string" || Array.from(value).length > max || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(value) || SECRET.test(value)) fail();
  return value;
};
const one = (values: unknown[]): Check => value => values.includes(value) ? value : fail();
const num = (max = 1e12, min = 0, integer = false): Check => value => {
  if (typeof value !== "number" || !Number.isFinite(value) || value < min || value > max || (integer && !Number.isSafeInteger(value))) fail();
  return value;
};
const nullable = (check: Check): Check => value => value === null ? null : check(value);
const array = (check: Check, max: number): Check => value => !Array.isArray(value) || value.length > max ? fail() : value.map(check);
const id: Check = value => typeof value === "string" && UUID.test(value) ? value : fail();
const hash: Check = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value) ? value : fail();
const date: Check = value => typeof value === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(value) && Number.isFinite(Date.parse(value)) ? value : fail();
const bool = one([true, false]);
export const CONTEXT_ERROR_CODES = [...HYBRID_ERROR_CODES, "CONTEXT_UNAVAILABLE", "CONTEXT_BUDGET_EXCEEDED", "CONTEXT_INCOMPLETE"];
export function validateContextRequest(value: unknown): ContextRequest {
  const request = shape({search_id: id, question: str(2000)})(value);
  if (!normalizeQuestion(request.question)) fail();
  return request;
}
export function validateContext(value: unknown): ContextResult {
  const result: ContextResult = shape({
    id, search_id: id, snapshot_id: id, query_hash: hash, configuration_hash: hash, created_at: date, cached: bool,
    mode: one(["reranked", "fused_fallback", "empty"]), model: one(["bge-reranker-v2-m3"]), warnings: array(str(1000), 40),
    candidates: array(shape({candidate: validateHybridCandidate, rerank_rank: nullable(num(10, 1, true)), rerank_score: nullable(num(1e12, -1e12)), included: bool, exclusion_reason: nullable(one(["document_limit", "token_budget", "chunk_limit", "not_in_rerank_top_n"]))}), 30),
    context_chunk_ids: array(id, 8), context_tokens: num(6000, 0, true),
    usage: shape({rerank_calls: num(1, 0, true), rerank_units: nullable(num(1e9, 0, true)), estimated_rerank_usd: num(0.25), reserved_rerank_usd: num(0.25), uncertain: bool, cost_status: one(["partial"])}),
    trace_id: id, trace_delivery_status: one(["disabled", "pending", "submitted", "failed"]),
  })(value);
  const rows = result.candidates;
  if (new Set(rows.map(row => row.candidate.chunk_id)).size !== rows.length || new Set(result.context_chunk_ids).size !== result.context_chunk_ids.length || rows.some((row, index) => row.candidate.rank !== index + 1 || row.included !== (row.exclusion_reason === null))) fail();
  if (result.mode === "empty") {
    if (rows.length || result.context_chunk_ids.length || result.context_tokens || result.usage.rerank_calls || result.usage.estimated_rerank_usd || result.usage.reserved_rerank_usd || result.usage.uncertain) fail();
  } else if (!rows.length) fail();
  if (result.mode === "fused_fallback" && (!result.warnings.length || rows.some(row => row.rerank_rank !== null || row.rerank_score !== null || row.exclusion_reason === "not_in_rerank_top_n"))) fail();
  if (result.mode === "reranked") {
    const ranked = rows.filter(row => row.rerank_rank !== null).sort((a, b) => a.rerank_rank! - b.rerank_rank!);
    if (!ranked.length || ranked.length > Math.min(10, rows.length) || rows.some(row => (row.rerank_rank === null) !== (row.rerank_score === null) || (row.rerank_rank === null && (row.included || row.exclusion_reason !== "not_in_rerank_top_n")))) fail();
    if (ranked.some((row, index) => row.rerank_rank !== index + 1 || (index > 0 && (ranked[index - 1].rerank_score! < row.rerank_score! || (ranked[index - 1].rerank_score === row.rerank_score && ranked[index - 1].candidate.chunk_id > row.candidate.chunk_id))))) fail();
    if (result.usage.rerank_calls !== 1 || result.usage.uncertain) fail();
  }
  const selected = rows.filter(row => row.included).sort((a, b) => result.mode === "reranked" ? a.rerank_rank! - b.rerank_rank! : a.candidate.rank - b.candidate.rank);
  if (selected.length !== result.context_chunk_ids.length || selected.some((row, index) => row.candidate.chunk_id !== result.context_chunk_ids[index]) || selected.reduce((sum, row) => sum + row.candidate.token_count, 0) !== result.context_tokens) fail();
  const perDocument = new Map<string, number>();
  for (const row of selected) { const count = (perDocument.get(row.candidate.document_id) ?? 0) + 1; if (count > 2) fail(); perDocument.set(row.candidate.document_id, count); }
  // Recompute the bounded selection from canonical token counts, never from returned flags.
  const ordered = result.mode === "reranked" ? rows.filter(row => row.rerank_rank !== null).sort((a, b) => a.rerank_rank! - b.rerank_rank!) : rows;
  let chunks = 0, tokens = 0; const documents = new Map<string, number>();
  for (const row of ordered) {
    const count = documents.get(row.candidate.document_id) ?? 0;
    const reason = chunks >= 8 ? "chunk_limit" : count >= 2 ? "document_limit" : tokens + row.candidate.token_count > 6000 ? "token_budget" : null;
    if (row.exclusion_reason !== reason || row.included !== (reason === null)) fail();
    if (!reason) {chunks++; tokens += row.candidate.token_count; documents.set(row.candidate.document_id, count + 1);}
  }
  return result;
}
export function assertContextBinding(context: ContextResult, search: HybridSearchResult) {
  const canonical = search.results.slice(0, 30);
  if (context.search_id !== search.id || context.snapshot_id !== search.snapshot_id || context.query_hash !== search.query_hash || context.candidates.length !== canonical.length) fail();
  context.candidates.forEach((row, index) => {
    const expected = canonical[index];
    if (Object.keys(expected).some(key => JSON.stringify(row.candidate[key as keyof typeof expected]) !== JSON.stringify(expected[key as keyof typeof expected]))) fail();
  });
}
