import assert from "node:assert/strict";
import test from "node:test";
import {context, search, candidate, id} from "./context-fixtures.ts";
import {other} from "./hybrid-fixtures.ts";
const validation = await import("../src/lib/context-validation.ts").catch(() => ({})) as Record<string, any>;
test("contexts enforce closed shape, finite ranks, token totals, explicit fallback and safe usage", () => {
  assert.equal(typeof validation.validateContext, "function");
  assert.equal(validation.validateContext(context).id, id);
  for (const bad of [
    {...context, private: "extra"}, {...context, context_tokens: 8}, {...context, context_tokens: 6001},
    {...context, candidates: [{...context.candidates[0], rerank_score: Infinity}]},
    {...context, candidates: [{...context.candidates[0], rerank_rank: true}]},
    {...context, context_chunk_ids: [other]},
    {...context, candidates: [{...context.candidates[0], included: false}]},
    {...context, mode: "fused_fallback"},
    {...context, usage: {...context.usage, reserved_rerank_usd: 0.251}},
  ]) assert.throws(() => validation.validateContext(bad));
  const fallback = {...context, mode: "fused_fallback", warnings: ["Reranking unavailable; fused order retained."], candidates: [{...context.candidates[0], rerank_rank: null, rerank_score: null}]};
  assert.equal(validation.validateContext(fallback).mode, "fused_fallback");
});
test("context candidates bind the first thirty canonical search passages without substituted text or source", () => {
  assert.equal(typeof validation.assertContextBinding, "function");
  validation.assertContextBinding(validation.validateContext(context), search);
  for (const bad of [
    {...context, search_id: other}, {...context, snapshot_id: other}, {...context, query_hash: "b".repeat(64)},
    {...context, candidates: []},
    {...context, candidates: [{...context.candidates[0], candidate: {...candidate, text: "substituted text"}}]},
    {...context, candidates: [{...context.candidates[0], candidate: {...candidate, version_id: other}}]},
  ]) assert.throws(() => validation.assertContextBinding(bad, search));
});
test("selection guards prevent document/chunk excess and rank ties use stable chunk IDs", () => {
  assert.equal(typeof validation.validateContext, "function");
  const rows = Array.from({length: 3}, (_, n) => ({...context.candidates[0], candidate: {...candidate, rank: n + 1, chunk_id: `${n + 1}4b85ca1-4e4a-4e88-b979-a5213d03b583`}, rerank_rank: n + 1}));
  assert.throws(() => validation.validateContext({...context, candidates: rows, context_chunk_ids: rows.map(r => r.candidate.chunk_id), context_tokens: 21}));
  assert.throws(() => validation.validateContext({...context, candidates: [rows[1], rows[0]], context_chunk_ids: [rows[1].candidate.chunk_id, rows[0].candidate.chunk_id], context_tokens: 14}));
});
test("context selection cannot invent exclusions or skip a passage that fits the deterministic budgets", () => {
  const row = context.candidates[0];
  assert.throws(() => validation.validateContext({...context, candidates: [{...row, included: false, exclusion_reason: "document_limit"}], context_chunk_ids: [], context_tokens: 0}));
  const second = {...row, candidate: {...candidate, rank: 2, chunk_id: other, token_count: 5994}, rerank_rank: 2, rerank_score: 0.7, included: false, exclusion_reason: "token_budget"};
  const bounded = {...context, candidates: [row, second]};
  assert.equal(validation.validateContext(bounded).context_tokens, 7);
  assert.throws(() => validation.validateContext({...bounded, candidates: [row, {...second, exclusion_reason: "chunk_limit"}]}));
  const partial = {...context, candidates: [row, {...second, rerank_rank: null, rerank_score: null, exclusion_reason: "not_in_rerank_top_n"}]};
  assert.equal(validation.validateContext(partial).candidates.length, 2);
});
