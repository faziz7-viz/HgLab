import type {FilterSpec, Parameters, HybridSnapshot, HybridOptions, HybridSearchResult, HybridRequest} from "./hybrid.ts";
import {normalizeQuestion} from "./retrieval.ts";
import {UUID, SECRET, SAFE_ERROR_CODES} from "./retrieval-validation.ts";

// Includes all five 20-by-100 lists, a 2,000-character question, and escaped Unicode JSON.
export const MAX_FILTERED_REQUEST_BYTES=160_000;

type Check = (value: unknown) => any;
function fail(): never { throw new Error("The hybrid response does not match its saved source boundary or request."); }
function object(value: unknown): Record<string, any> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return fail();
  return value as Record<string, any>;
}
const shape = (fields: Record<string, Check>, optional: Record<string, Check> = {}): Check => value => {
  const input = object(value);
  if (Object.keys(input).some(key => !Object.hasOwn(fields, key) && !Object.hasOwn(optional, key)) || Object.keys(fields).some(key => !Object.hasOwn(input, key))) fail();
  const present = Object.entries(optional).filter(([key]) => Object.hasOwn(input, key));
  return Object.fromEntries([...Object.entries(fields), ...present].map(([key, check]) => [key, check(input[key])]));
};
const str = (max = 2000): Check => value => {
  if (typeof value !== "string" || Array.from(value).length > max || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(value) || SECRET.test(value)) fail();
  return value;
};
const one = (values: unknown[]): Check => value => values.includes(value) ? value : fail();
const num = (max = 1e12, min = 0, integer = false): Check => value => {
  if (typeof value !== "number" || !Number.isFinite(value) || value < min || value > max || (integer && !Number.isSafeInteger(value))) fail();
  return value;
};
const count = (max = 1e9) => num(max, 0, true);
const nullable = (check: Check): Check => value => value === null ? null : check(value);
const array = (check: Check, max = 100): Check => value => {
  if (!Array.isArray(value) || value.length > max) fail();
  return value.map(check);
};
const id: Check = value => typeof value === "string" && UUID.test(value) ? value : fail();
const hash: Check = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value) ? value : fail();
const date: Check = value => typeof value === "string" && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(value) && Number.isFinite(Date.parse(value)) ? value : fail();
const bool = one([true, false]);
const coverage = one(["full_text", "abstract_only"]);
const url: Check = value => {
  const parsed = new URL(str()(value));
  if (parsed.protocol !== "https:" || parsed.username || parsed.password || (parsed.port && parsed.port !== "443")) fail();
  return value;
};
const config = shape({
  model: one(["text-embedding-3-small"]), dimensions: one([1536]),
  metric: one(["cosine"]), normalization_version: one(["m05-input-v1"]), config_hash: hash,
});
const usage = shape({
  input_tokens: count(), embedding_calls: count(), cache_hits: count(),
  estimated_embedding_usd: num(), reserved_embedding_usd: num(),
  cost_status: one(["partial"]), uncertain: bool, read_units: num(), write_units: num(),
});
const countNames = ["chunks", "inputs", "cache_hits", "candidates", "rejected", "attempt", "expected", "actual", "eligible", "excluded_unknown", "dense_candidates", "lexical_candidates", "fused_candidates"];
const counts: Check = value => {
  const input = object(value);
  if (Object.keys(input).some(key => !countNames.includes(key))) fail();
  return Object.fromEntries(Object.entries(input).map(([key, value]) => [key, num()(value)]));
};
const stages = ["validate_scope", "normalize_query", "embed", "upsert", "reconcile", "retrieve_dense", "finalize", "index_lexical", "reconcile_dense", "reconcile_lexical", "retrieve_lexical", "fuse"];
const stage = shape({
  id, stage: one(stages), status: one(["running", "succeeded", "failed"]),
  started_at: date, ended_at: nullable(date), elapsed_ms: nullable(num()), counts,
});
const trace = {trace_id: id, trace_delivery_status: one(["disabled", "pending", "submitted", "failed"])};
const member = shape({document_id: id, version_id: id, metadata_revision_id: id, chunk_set_id: id, title: str(1000), coverage, chunk_count: count(5000)});
export const HYBRID_ERROR_CODES = [...SAFE_ERROR_CODES, "HYBRID_STAGE_INCOMPLETE", "HYBRID_UNAVAILABLE", "FILTER_SCOPE_MISMATCH"];
const snapshotFields = {
  id, created_at: date, config, configuration_hash: hash,
  members: array(member, 20), chunk_count: count(5000), attempt: num(3, 0, true),
  max_attempts: one([3]), retryable: bool, error_code: nullable(one(HYBRID_ERROR_CODES)),
  usage, events: array(stage, 100), ...trace,
};
function unique(items: any[], key: string) { if (new Set(items.map(item => item[key])).size !== items.length) fail(); }
function checkMembers(snapshot: any) {
  unique(snapshot.members, "document_id"); unique(snapshot.members, "chunk_set_id");
  if (!snapshot.members.length || snapshot.members.reduce((sum: number, item: any) => sum + item.chunk_count, 0) !== snapshot.chunk_count) fail();
  return snapshot;
}
export function validateHybridSnapshot(value: unknown): HybridSnapshot {
  return checkMembers(shape({...snapshotFields, status: one(["indexing", "ready", "failed", "revoked"]), dense_snapshot_id: id, lexical_config_hash: hash})(value));
}
export function validateHybridOptions(value: unknown): HybridOptions {
  const result = shape({
    dense_snapshots: array(value => checkMembers(shape({...snapshotFields, status: one(["dense_ready"])})(value)), 20),
    defaults: validateParameters,
    lexical_config: shape({
      version: one(["m06-lexical-v1"]), english_config: one(["english"]),
      identifier_config: one(["simple"]), ranking: one(["ts_rank_cd+exact-identifiers"]),
    }),
    unavailable_metadata: array(one(["human_status", "target_ids", "phenotype_ids", "ancestries", "variant_ids", "study_types"]), 6),
  })(value);
  unique(result.dense_snapshots, "id");
  if (new Set(result.unavailable_metadata).size !== result.unavailable_metadata.length) fail();
  return result;
}
// Full case folding differs from lowercase for ligatures, Greek, and Cherokee.
// Per-code-point upper/lower expands full folds; these exceptions preserve
// dotless i and Unicode's uppercase Cherokee canonical form.
export function casefoldFilterValue(value: string) {
  return Array.from(value, character => {
    if (character === "ı") return character;
    if (character === "ẞ") return "ss";
    if (/[\u13a0-\u13fd\uab70-\uabbf]/u.test(character)) return character.toUpperCase();
    return character.toUpperCase().toLowerCase();
  }).join("");
}
function codePointOrder(left: string, right: string) {
  const a = Array.from(left), b = Array.from(right);
  for (let index = 0; index < Math.min(a.length, b.length); index++) {
    const difference = a[index].codePointAt(0)! - b[index].codePointAt(0)!;
    if (difference) return difference;
  }
  return a.length - b.length;
}
const canonicalList = (check: Check, fold = false): Check => value => {
  const values = array(check, 20)(value).map((item: string) => {
    if (/\p{C}/u.test(item)) fail();
    const normalized = fold ? casefoldFilterValue(item.trim()) : item;
    if (!normalized.length || Array.from(normalized).length > 100) fail();
    return normalized;
  });
  return [...new Set<string>(values)].sort(codePointOrder);
};
export function validateFilters(value: unknown): FilterSpec {
  const result: FilterSpec = shape({
    year_min: nullable(num(2200, 1600, true)), year_max: nullable(num(2200, 1600, true)),
    source_types: canonicalList(one(["primary_research", "review", "abstract", "supplement"])),
    full_text_only: bool, human_status: nullable(one(["human", "nonhuman"])),
    target_ids: canonicalList(str(100), true), phenotype_ids: canonicalList(str(100), true),
    ancestries: canonicalList(str(100), true), include_unknown: bool,
  }, {variant_ids: canonicalList(str(100), true), study_types: canonicalList(str(100), true)})(value);
  if (result.year_min !== null && result.year_max !== null && result.year_min > result.year_max) fail();
  // The API omits empty extension fields in historical and new canonical pins.
  if (!result.variant_ids?.length) delete result.variant_ids;
  if (!result.study_types?.length) delete result.study_types;
  return result;
}
export function validateParameters(value: unknown): Parameters {
  return shape({dense_top_k: num(40, 1, true), lexical_top_k: num(40, 1, true), fused_top_k: num(80, 1, true), rrf_k: num(200, 1, true)})(value);
}
export function validateHybridRequest(value: unknown): HybridRequest {
  const checked = shape({snapshot_id: id, question: str(2000), filters: validateFilters, parameters: validateParameters})(value);
  if (!normalizeQuestion(checked.question)) fail();
  return checked;
}
export function validateHybridPrepare(value: unknown) { return shape({dense_snapshot_id: id})(value) as {dense_snapshot_id: string}; }
export function validateHybridRetry(value: unknown) { return shape({})(value); }
export function validateHybridPage(value: unknown) {
  const result = shape({items: array(validateHybridSnapshot, 20), next_cursor: one([null])})(value);
  unique(result.items, "id"); return result as {items: HybridSnapshot[]; next_cursor: null};
}
export function validateHybridEnvelope(value: unknown) {
  const result = shape({snapshot: validateHybridSnapshot, reused: bool, status_url: str(150)})(value);
  if (result.status_url !== `/api/v1/hybrid/snapshots/${result.snapshot.id}`) fail();
  return result as {snapshot: HybridSnapshot; reused: boolean; status_url: string};
}
const candidate = shape({
  rank: num(80, 1, true), chunk_id: id, document_id: id, version_id: id, chunk_set_id: id,
  title: str(1000), source_url: nullable(url), section_path: array(str(), 30),
  text: str(200000), token_count: count(8191), coverage, quantitative_extraction_eligible: bool,
  score: num(1), dense_rank: nullable(num(40, 1, true)), lexical_rank: nullable(num(40, 1, true)),
  dense_score: nullable(num(1, -1)), lexical_score: nullable(num()),
});
export function validateHybridCandidate(value: unknown) { return candidate(value) as import("./hybrid").HybridCandidate; }
const branch = (dense: boolean): Check => value => {
  const checked = shape({
    status: one(["succeeded", "skipped_empty_scope"]),
    hits: array(shape({
      chunk_id: id, rank: num(40, 1, true), score: dense ? num(1, -1) : num(),
      exact_match_count: dense ? one([0]) : count(),
    }), 40),
  })(value);
  unique(checked.hits, "chunk_id");
  if (checked.hits.some((hit: any, index: number) => hit.rank !== index + 1) || (checked.status === "skipped_empty_scope" && checked.hits.length)) fail();
  return checked;
};
export function validateHybridSearch(value: unknown): HybridSearchResult {
  const result: HybridSearchResult = shape({
    id, snapshot_id: id, created_at: date, query_hash: hash, configuration_hash: hash,
    filters: validateFilters, parameters: validateParameters, cached: bool, retrieval_mode: one(["hybrid"]),
    branches: shape({dense: branch(true), lexical: branch(false)}), results: array(candidate, 80),
    scope_counts: shape({
      total_documents: count(20), total_chunks: count(5000),
      eligible_documents: count(20), eligible_chunks: count(5000),
      excluded_unknown_documents: count(20), excluded_unknown_chunks: count(5000),
    }),
    candidate_count: count(80), rejected_count: count(80), warnings: array(str(1000), 40),
    usage, events: array(stage, 100), ...trace,
  })(value);
  const {dense, lexical} = result.branches, p = result.parameters, c = result.scope_counts;
  if (dense.hits.length > p.dense_top_k || lexical.hits.length > p.lexical_top_k || c.eligible_documents + c.excluded_unknown_documents > c.total_documents || c.eligible_chunks + c.excluded_unknown_chunks > c.total_chunks || c.eligible_documents > c.eligible_chunks || c.total_documents > c.total_chunks) fail();
  if (!c.eligible_chunks && (dense.status !== "skipped_empty_scope" || lexical.status !== "skipped_empty_scope")) fail();
  if (c.eligible_chunks && (dense.status !== "succeeded" || lexical.status !== "succeeded")) fail();
  const union = [...new Set([...dense.hits, ...lexical.hits].map(hit => hit.chunk_id))].map(chunk_id => {
    const d = dense.hits.find(hit => hit.chunk_id === chunk_id), l = lexical.hits.find(hit => hit.chunk_id === chunk_id);
    const numerator = d && l ? 2 * p.rrf_k + d.rank + l.rank : 1;
    const denominator = d && l ? (p.rrf_k + d.rank) * (p.rrf_k + l.rank) : p.rrf_k + (d?.rank ?? l!.rank);
    return {
      chunk_id, numerator, denominator, score: numerator / denominator,
      dense_rank: d?.rank ?? null, lexical_rank: l?.rank ?? null,
      dense_score: d?.score ?? null, lexical_score: l?.score ?? null,
    };
    // Integer cross products preserve rational ties that IEEE additions split.
    // Bounds k<=200 and rank<=40 keep every product exactly representable.
  }).sort((a, b) => b.numerator * a.denominator - a.numerator * b.denominator || (a.chunk_id < b.chunk_id ? -1 : a.chunk_id > b.chunk_id ? 1 : 0));
  if (result.candidate_count !== union.length || union.length > c.eligible_chunks || result.results.length !== Math.min(union.length, p.fused_top_k)) fail();
  result.results.forEach((item, index) => {
    const expected = union[index];
    if (item.rank !== index + 1 || item.chunk_id !== expected.chunk_id || Math.abs(item.score - expected.score) > 1e-12 || item.dense_rank !== expected.dense_rank || item.lexical_rank !== expected.lexical_rank || item.dense_score !== expected.dense_score || item.lexical_score !== expected.lexical_score) fail();
  });
  return result;
}
export function assertHybridMembers(snapshot: Pick<HybridSnapshot, "members">, expected: HybridSnapshot["members"]) {
  if (snapshot.members.length !== expected.length || snapshot.members.some(member => !expected.some(source => (["document_id", "version_id", "metadata_revision_id", "chunk_set_id", "title", "coverage", "chunk_count"] as const).every(key => member[key] === source[key])))) fail();
}
export function assertHybridBinding(result: HybridSearchResult, snapshot: HybridSnapshot, request?: HybridRequest, queryHash?: string) {
  if (snapshot.status !== "ready" || result.snapshot_id !== snapshot.id || result.configuration_hash !== snapshot.configuration_hash || result.scope_counts.total_documents !== snapshot.members.length || result.scope_counts.total_chunks !== snapshot.chunk_count || result.results.some(item => !snapshot.members.some(member => item.document_id === member.document_id && item.version_id === member.version_id && item.chunk_set_id === member.chunk_set_id && item.title === member.title && item.coverage === member.coverage))) fail();
  if (result.filters.full_text_only && result.results.some(item => item.coverage !== "full_text")) fail();
  if (request && (request.snapshot_id !== result.snapshot_id || JSON.stringify(validateFilters(request.filters)) !== JSON.stringify(result.filters) || JSON.stringify(validateParameters(request.parameters)) !== JSON.stringify(result.parameters))) fail();
  if (queryHash && result.query_hash !== queryHash) fail();
}
