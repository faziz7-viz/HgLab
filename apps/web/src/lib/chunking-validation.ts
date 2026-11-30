// Validate the local API boundary before source text reaches the preview.
import type { ChunkDetail } from "./chunking.ts";

type Check = (value: unknown) => unknown;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const SECRET = /sk-(?:proj-)?[A-Za-z0-9_-]{20,}|lsv2_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|M0[134]_FAKE_SECRET_DO_NOT_SEND/;
function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) throw Error();
  return value as Record<string, unknown>;
}
const shape = (fields: Record<string, Check>): Check => value => {
  const input = object(value);
  return Object.fromEntries(Object.entries(fields).map(([key, check]) => [key, check(input[key])]));
};
const string = (max = 2000): Check => value => {
  if (typeof value !== "string" || value.length > max || value.includes("\0") || SECRET.test(value)) throw Error();
  return value;
};
const integer = (max = 2_000_000, min = 0): Check => value => {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < min || value > max) throw Error();
  return value;
};
const one = (choices: unknown[]): Check => value => { if (!choices.includes(value)) throw Error(); return value; };
const nullable = (check: Check): Check => value => value === null ? null : check(value);
const array = (check: Check, max = 5000): Check => value => {
  if (!Array.isArray(value) || value.length > max) throw Error();
  return value.map(check);
};
const id: Check = value => { if (typeof value !== "string" || !UUID.test(value)) throw Error(); return value; };
const hash: Check = value => { if (typeof value !== "string" || !/^[a-f0-9]{64}$/.test(value)) throw Error(); return value; };
const bool = one([true, false]);
const date: Check = value => {
  if (typeof value !== "string" || !/^\d{4}-\d\d-\d\dT/.test(value) || !Number.isFinite(Date.parse(value))) throw Error();
  return value;
};
const sections = array(string(), 30), warnings = array(string(), 5000);
const configShape = shape({
  max_tokens: integer(1000, 100), overlap_tokens: integer(200),
  tokenizer: one(["cl100k_base"]), tokenizer_version: one(["0.14.0"]),
  splitter_version: one(["m04-recursive-v1"]),
  boundary_policy: one(["paragraph-sentence-word-character-v1"]),
  context_policy: one(["title-section-v1"]), table_policy: one(["header-row-groups-v1"]),
});
const config: Check = value => {
  const result = object(configShape(value));
  if (Number(result.overlap_tokens) >= Number(result.max_tokens)) throw Error();
  return result;
};
const chunkSet = shape({
  id, workspace_id: id, document_id: id, document_version_id: id, parsed_artifact_hash: hash,
  config, config_hash: hash, parser_version: string(200), created_at: date,
  chunk_count: integer(5000), total_text_tokens: integer(5_000_000),
  total_embedding_input_tokens: integer(40_955_000), total_overlap_tokens: integer(1_000_000),
  exclusions: array(shape({ source_span_id: id, section_path: sections, table_id: nullable(string()), reason: string() })),
  warnings, coverage: one(["full_text", "abstract_only"]), indexing_status: one(["not_started"]),
});
const listFields = {
  id, ordinal: integer(4999), kind: one(["text", "table", "caption"]), section_path: sections,
  table_id: nullable(string()), token_count: integer(1000), overlap_token_count: integer(200),
  repeated_header_token_count: integer(200), quantitative_extraction_eligible: bool, warnings,
};
const rangeFields = { chunk_start: integer(), chunk_end: integer(2_000_000, 1) };
const chunk = shape({
  ...listFields, workspace_id: id, document_id: id, document_version_id: id, chunk_set_id: id,
  text: string(200000), text_hash: hash, embedding_input_hash: hash, config_hash: hash,
  parser_version: string(200), splitter_version: one(["m04-recursive-v1"]),
  embedding_input: string(220000), embedding_input_token_count: integer(8191),
  span_mappings: array(shape({
    source_span_id: id, ...rangeFields, source_start: integer(), source_end: integer(2_000_000, 1),
    role: one(["body", "overlap", "table_header", "table_row"]),
  })),
  generated_ranges: array(shape({ ...rangeFields, kind: one(["separator"]) })),
});
const excerpt = shape({
  source_span_id: id, source_start: integer(), source_end: integer(2_000_000, 1),
  artifact_start: integer(), artifact_end: integer(2_000_000, 1), text: string(200000),
  context_text: string(200480), context_start: integer(), source_length: integer(),
  kind: one(["paragraph", "abstract", "caption", "table", "heading"]),
  paragraph_id: nullable(string()), page_label: nullable(string()), table_id: nullable(string()), section_path: sections,
});
export const chunkBuildResponse = shape({ chunk_set: chunkSet, reused: bool });
export const chunkSetPageResponse = shape({ items: array(chunkSet, 100), next_cursor: one([null]) });
const cursor: Check = value => {
  if (typeof value !== "string" || !/^\d{1,4}$/.test(value) || Number(value) > 5000) throw Error();
  return value;
};
export const chunkPageResponse = shape({ items: array(shape(listFields), 100), next_cursor: nullable(cursor) });
const detailShape = shape({ chunk, source_excerpts: array(excerpt) });
export const chunkDetailResponse: Check = value => {
  const result = detailShape(value) as ChunkDetail;
  const { chunk, source_excerpts: excerpts } = result;
  const text = Array.from(chunk.text);
  if (!text.length || !chunk.span_mappings.length || chunk.span_mappings.length !== excerpts.length) throw Error();
  const ranges: { chunk_start: number; chunk_end: number }[] = [];
  const sourceIdentities = new Map<string, string>();
  chunk.span_mappings.forEach((mapping, index) => {
    const source = excerpts[index], context = Array.from(source.context_text);
    const size = mapping.chunk_end - mapping.chunk_start;
    if (size <= 0 || mapping.chunk_end > text.length || size !== mapping.source_end - mapping.source_start ||
        source.source_span_id !== mapping.source_span_id || source.source_start !== mapping.source_start ||
        source.source_end !== mapping.source_end || source.source_end > source.source_length ||
        source.artifact_end - source.artifact_start !== size || source.context_start > source.source_start ||
        source.artifact_start < source.source_start || source.source_start - source.context_start > 120 ||
        source.context_start + context.length - source.source_end > 120 ||
        source.table_id !== chunk.table_id || JSON.stringify(source.section_path) !== JSON.stringify(chunk.section_path) ||
        source.context_start + context.length > source.source_length ||
        source.text !== text.slice(mapping.chunk_start, mapping.chunk_end).join("") ||
        source.text !== context.slice(source.source_start - source.context_start, source.source_end - source.context_start).join("")) throw Error();
    const identity = JSON.stringify([source.artifact_start - source.source_start, source.source_length, source.kind, source.paragraph_id, source.page_label]);
    if (sourceIdentities.has(source.source_span_id) && sourceIdentities.get(source.source_span_id) !== identity) throw Error();
    sourceIdentities.set(source.source_span_id, identity);
    ranges.push(mapping);
  });
  chunk.generated_ranges.forEach(range => {
    if (range.chunk_end <= range.chunk_start || range.chunk_end > text.length ||
        !/^\s+$/.test(text.slice(range.chunk_start, range.chunk_end).join(""))) throw Error();
    ranges.push(range);
  });
  let end = 0;
  for (const range of ranges.sort((a, b) => a.chunk_start - b.chunk_start)) {
    if (range.chunk_start !== end) throw Error();
    end = range.chunk_end;
  }
  if (end !== text.length) throw Error();
  return result;
};

// The route supplies request-specific bounds that a generic shape cannot know.
export function validateChunkResponseRequest(path: string, method: "GET" | "POST", checked: Record<string, unknown>, body?: unknown) {
  const [pathname, query] = path.split("?"), parts = pathname.split("/"), params = new URLSearchParams(query);
  const sameId = (value: unknown, expected: unknown) => typeof value === "string" && typeof expected === "string" && value.toLowerCase() === expected.toLowerCase();
  if (parts[0] === "chunks" && !sameId(object(checked.chunk).id, parts[1])) throw Error();
  if (parts[0] === "documents" && parts[2] === "chunk-sets") {
    const input = method === "POST" ? object(body) : null;
    const sets = method === "POST" ? [object(checked.chunk_set)] : (checked.items as Record<string, unknown>[]);
    for (const set of sets) {
      if (!sameId(set.document_id, parts[1]) || !sameId(set.document_version_id, input?.version_id ?? params.get("version_id"))) throw Error();
      if (input) {
        const wanted = input.config === undefined ? {} : object(input.config), actual = object(set.config);
        if (actual.max_tokens !== (wanted.max_tokens ?? 500) || actual.overlap_tokens !== (wanted.overlap_tokens ?? 75)) throw Error();
      }
    }
  }
  if (parts[0] === "chunk-sets" && parts[2] === "chunks") {
    const start = Number(params.get("cursor") ?? 0), limit = Number(params.get("limit") ?? 20);
    const items = checked.items as Record<string, unknown>[];
    if (items.length > limit || new Set(items.map(item => item.id)).size !== items.length ||
        items.some((item, index) => item.ordinal !== start + index) ||
        checked.next_cursor !== null && (items.length === 0 || Number(checked.next_cursor) !== start + items.length)) throw Error();
  }
}
