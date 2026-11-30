"""Pure, bounded M13 evaluation contracts and deterministic offline scoring.

No application/provider/database imports. Source labels remain agent-provisional;
these diagnostics can never satisfy the outstanding human release gates. Raw
source/chunk text and generation answers belong in ignored private artifacts.
Public summaries contain only identities, aggregate evidence and check outcomes.

JSON objects are closed. The field constants and validators below define v1;
byte hashes bind frozen public files, and one separate private preparation hash
binds canonical source intervals, chunks and the later alternative snapshot.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import statistics

MAX_BYTES = 32 * 1024 * 1024
RANKINGS = ("lexical", "dense", "rrf", "rerank")
IDENTITY = ("document_id", "version_id", "metadata_revision_id")
FILTER_FIELDS = "year_min year_max source_types full_text_only human_status target_ids phenotype_ids ancestries include_unknown"
METADATA_FIELDS = "publication_year source_type coverage human_status target_ids phenotype_ids ancestries"
METRIC_GOLD_FIELDS = "gold_id document_id version_id metadata_revision_id source_span_id start end"
METRIC_CHUNK_FIELDS = "chunk_id document_id version_id metadata_revision_id mappings"
QUESTION_FIELDS = "question_id split text category filters answerability expected_behavior forbidden_inferences gold_ids lineage known_exposure label_status human_review_status"
JUDGMENT_FIELDS = METRIC_GOLD_FIELDS + " question_id source_span_sha256 quote_sha256 quote locator label_status independent_agent_review human_review_status reviewer limitations source_annotations"
SOURCE_FIELDS = "document_id version_id metadata_revision_id artifact_sha256 parsed_artifact_sha256 metadata spans"
CONFIG_FIELDS = "schema_version config_id chunk_config embedding_config retrieval_parameters context_config workflow_profile_id workflow_profile_sha256 source_ids"
MANIFEST_FIELDS = "schema_version benchmark_id question_files judgments_file source_file config_files label_policy metric_policy generation_cases graph_question_ids execution_policy attribution"
FREEZE_FIELDS = "schema_version benchmark_id created_at files independent_review human_review_status"
PREPARATION_FIELDS = "schema_version benchmark_id freeze_sha256 sources configs"
PREP_CONFIG_FIELDS = "config_id hybrid_snapshot_id dense_snapshot_id chunk_set_id hybrid_configuration_hash dense_configuration_hash chunk_config_sha256 chunks"
CHUNK_FIELDS = METRIC_CHUNK_FIELDS + " text text_sha256"
USAGE_FIELDS = "recorded_estimate_usd new_cost_usd uncertain_reserved_usd embedding_calls rerank_calls read_units write_units cost_status"
COMMON_RESULT = "kind question_id split config_id freeze_sha256 preparation_sha256 snapshot_id filters status error_code timing_ms usage raw_sha256"
RETRIEVAL_FIELDS = COMMON_RESULT + " search_id context_id search_created_at context_created_at search_cached context_cached context_mode eligible_chunk_ids rankings selected_context"
GENERATION_FIELDS = COMMON_RESULT + " case_id repeat run_id draft_id context_id assessment_id registry_snapshot_id registry_revision run_status answer_status answer_text generation_calls empty_scope retrieval_cached context_cached checks"
EXPECTED_PARAMETERS = dict(dense_top_k=40, lexical_top_k=40, fused_top_k=80, rrf_k=60)
EXPECTED_CONTEXT = dict(model="bge-reranker-v2-m3", api_version="2026-07", truncate="NONE", candidates=30, top_n=10, chunks=8, per_document=2, tokens=6000, price_usd=.002, version="m07-context-v1")
CHUNK_POLICY = dict(tokenizer="cl100k_base", tokenizer_version="0.14.0", splitter_version="m04-recursive-v1", boundary_policy="paragraph-sentence-word-character-v1", context_policy="title-section-v1", table_policy="header-row-groups-v1")


def _fail(message):
    # Never include source texts, output answers, credentials or raw bad values.
    raise ValueError(message)


def _obj(value, fields, label):
    expected = set(fields.split()) if isinstance(fields, str) else set(fields)
    if type(value) is not dict or set(value) != expected:
        _fail(f"Invalid closed {label} fields")
    return value


def _str(value, label, maximum=2000, nullable=False):
    if nullable and value is None:
        return
    if type(value) is not str or not 1 <= len(value) <= maximum or "\x00" in value:
        _fail(f"Invalid {label} string")


def _id(value, nullable=False):
    _str(value, "identity", 128, nullable)


def _hash(value):
    if type(value) is not str or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        _fail("Invalid SHA256 hash")


def _num(value, label, maximum=1e12, nullable=False, integer=False):
    if nullable and value is None:
        return
    if type(value) not in ((int,) if integer else (int, float)) or not math.isfinite(value) or not 0 <= value <= maximum:
        _fail(f"Invalid {label} number")


def _bool(value, nullable=False):
    if not (type(value) is bool or (nullable and value is None)):
        _fail("Invalid boolean")


def _enum(value, allowed, label):
    if value not in allowed or type(value) not in (str, type(None)):
        _fail(f"Invalid {label}")


def _list(value, label, maximum=100, minimum=0):
    if type(value) is not list or not minimum <= len(value) <= maximum:
        _fail(f"Invalid bounded {label} list")
    return value


def _strings(value, label, maximum=100, unique=True, length=2000):
    _list(value, label, maximum)
    for part in value:
        _str(part, label, length)
    if unique and len(set(value)) != len(value):
        _fail(f"Invalid duplicate {label}")


def _time(value, nullable=False):
    if nullable and value is None:
        return
    _str(value, "timestamp", 64)
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.utcoffset() is None:
            _fail("Timestamp requires timezone")
    except ValueError:
        _fail("Invalid timestamp")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical_hash(value):
    """Canonical JSON configuration hash; not a substitute for frozen file bytes."""
    return _sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            _fail("Invalid duplicate JSON key")
        out[key] = value
    return out


def _json(raw):
    try:
        return json.loads(raw, object_pairs_hook=_pairs, parse_constant=lambda _: _fail("Nonfinite JSON number"))
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        _fail("Invalid JSON document")


def _read(path, root=None):
    """Admit regular files before reading; rooted members cannot traverse links."""
    descriptors = []
    try:
        path = Path(path)
        base = Path(root).resolve() if root is not None else path.parent.resolve()
        relative = path.absolute().relative_to(Path(root).absolute()) if root is not None else Path(path.name)
        if not relative.parts or ".." in relative.parts:
            _fail("Unsafe evaluation path")
        descriptors.append(os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))
        for part in relative.parts[:-1]:
            descriptors.append(os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptors[-1]))
        descriptors.append(os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptors[-1]))
        before = os.fstat(descriptors[-1])
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_BYTES:
            _fail("Evaluation file must be a bounded regular file")
        raw = bytearray()
        while part := os.read(descriptors[-1], min(65536, MAX_BYTES + 1 - len(raw))):
            raw.extend(part)
            if len(raw) > MAX_BYTES:
                _fail("Evaluation file exceeds bound")
        after = os.fstat(descriptors[-1])
        if len(raw) != before.st_size or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns:
            _fail("Evaluation file changed during read")
        return bytes(raw)
    except OSError:
        _fail("Required evaluation file unavailable")
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _relative(root, name):
    _str(name, "relative path", 200)
    part = Path(name)
    if part.is_absolute() or ".." in part.parts or "\\" in name or name in ("", "."):
        _fail("Unsafe evaluation path")
    resolved = (root / part).resolve()
    if not resolved.is_relative_to(root.resolve()):
        _fail("Evaluation path escapes root")
    return root / part


def _identity(row):
    for field in IDENTITY:
        _id(row[field])
    return tuple(row[field] for field in IDENTITY)


def _interval(row):
    _id(row["source_span_id"])
    _num(row["start"], "start", 2_000_000, integer=True)
    _num(row["end"], "end", 2_000_000, integer=True)
    if row["start"] >= row["end"]:
        _fail("Invalid source interval")


def _span_key(row):
    return (*_identity(row), row["source_span_id"])


def _metric_gold(gold):
    _list(gold, "gold", 3)
    ids = set()
    intervals = defaultdict(list)
    for row in gold:
        _obj(row, METRIC_GOLD_FIELDS, "metric gold")
        _id(row["gold_id"])
        if row["gold_id"] in ids:
            _fail("Invalid duplicate gold identity")
        ids.add(row["gold_id"])
        _interval(row)
        intervals[_span_key(row)].append((row["start"], row["end"]))
    for spans in intervals.values():
        spans.sort()
        if any(left[1] > right[0] for left, right in zip(spans, spans[1:])):
            _fail("Invalid overlapping gold intervals")


def _metric_chunks(chunks, maximum=80):
    _list(chunks, "ranked chunks", maximum)
    ids = set()
    for chunk in chunks:
        _obj(chunk, METRIC_CHUNK_FIELDS, "metric chunk")
        _identity(chunk)
        _id(chunk["chunk_id"])
        if chunk["chunk_id"] in ids:
            _fail("Invalid duplicate ranked chunk")
        ids.add(chunk["chunk_id"])
        for mapping in _list(chunk["mappings"], "source mappings", 500, 1):
            _obj(mapping, "source_span_id start end", "metric mapping")
            _interval(mapping)


def _covered(gold, chunks):
    intervals = []
    identity = _identity(gold)
    for chunk in chunks:
        if _identity(chunk) != identity:
            continue
        for mapping in chunk["mappings"]:
            if mapping["source_span_id"] == gold["source_span_id"]:
                intervals.append((mapping["start"], mapping["end"]))
    position = gold["start"]
    for start, end in sorted(intervals):
        if start > position:
            break
        position = max(position, end)
        if position >= gold["end"]:
            return True
    return False


def rank_metrics(gold: list[dict], ranked_chunks: list[dict], k: int = 10) -> dict:
    """Union full-span recall, matching binary nDCG, and single-hit MRR.

    Lists retain actual rank order including ties; this function never re-ranks.
    Each chunk and each gold unit can contribute once to the nDCG assignment.
    The metric intentionally gives different nDCG for different granularity even
    with identical recall. Wrong source identities never match by offsets alone.
    """
    _num(k, "cutoff", 10, integer=True)
    if k < 1:
        _fail("Invalid cutoff")
    _metric_gold(gold)
    _metric_chunks(ranked_chunks)
    if not gold:
        return dict(recalled_count=0, gold_count=0, recall=None, ndcg=None, mrr=None)
    chunks = ranked_chunks[:k]
    recalled = sum(_covered(item, chunks) for item in gold)
    # Tiny 2^G assignment DP; G <= 3, so this stays bounded without a dependency.
    matching = {0: 0.0}
    reciprocal = 0.0
    for rank, chunk in enumerate(chunks, 1):
        hits = [i for i, item in enumerate(gold) if _covered(item, [chunk])]
        if hits and not reciprocal:
            reciprocal = 1 / rank
        updated = dict(matching)
        for mask, weight in matching.items():
            for index in hits:
                bit = 1 << index
                if not mask & bit:
                    updated[mask | bit] = max(updated.get(mask | bit, 0), weight + 1 / math.log2(rank + 1))
        matching = updated
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(len(gold), k) + 1))
    return dict(recalled_count=recalled, gold_count=len(gold), recall=recalled / len(gold),
                ndcg=min(1.0, max(matching.values()) / ideal), mrr=reciprocal)


def _filters(value):
    _obj(value, FILTER_FIELDS, "filters")
    for name in ("year_min", "year_max"):
        _num(value[name], name, 2200, nullable=True, integer=True)
        if value[name] is not None and value[name] < 1600:
            _fail("Invalid filter year")
    if value["year_min"] is not None and value["year_max"] is not None and value["year_min"] > value["year_max"]:
        _fail("Invalid filter year order")
    for name in ("full_text_only", "include_unknown"):
        _bool(value[name])
    _enum(value["human_status"], (None, "human", "nonhuman"), "human status")
    for name in ("source_types", "target_ids", "phenotype_ids", "ancestries"):
        _strings(value[name], name, 20, length=100)
        if value[name] != sorted(value[name]) or any(part != part.strip().casefold() or any(ord(c) < 32 for c in part) for part in value[name]):
            _fail("Filters must be canonical")
    if not set(value["source_types"]) <= {"primary_research", "review", "abstract", "supplement"}:
        _fail("Invalid source type filter")


def _metadata(value):
    _obj(value, METADATA_FIELDS, "source metadata")
    _num(value["publication_year"], "publication year", 2200, nullable=True, integer=True)
    if value["publication_year"] is not None and value["publication_year"] < 1600:
        _fail("Invalid publication year")
    _enum(value["source_type"], (None, "primary_research", "review", "abstract", "supplement"), "source type")
    _enum(value["coverage"], (None, "full_text", "abstract_only"), "coverage")
    _enum(value["human_status"], (None, "human", "nonhuman"), "human status")
    for name in ("target_ids", "phenotype_ids", "ancestries"):
        if value[name] is not None:
            _strings(value[name], name, 20, length=100)
            if not value[name] or value[name] != sorted(value[name]) or any(s != s.strip().casefold() for s in value[name]):
                _fail("Source metadata must be canonical")


def _matches(metadata, filters):
    tests = []
    for name, operation in (("year_min", lambda a,b: a >= b), ("year_max", lambda a,b: a <= b)):
        if filters[name] is not None:
            value = metadata["publication_year"]
            tests.append(None if value is None else operation(value, filters[name]))
    if filters["source_types"]:
        value = metadata["source_type"]
        tests.append(None if value is None else value in filters["source_types"])
    if filters["full_text_only"]:
        tests.append(metadata["coverage"] == "full_text")
    if filters["human_status"] is not None:
        value = metadata["human_status"]
        tests.append(None if value is None else value == filters["human_status"])
    for name in ("target_ids", "phenotype_ids", "ancestries"):
        if filters[name]:
            value = metadata[name]
            tests.append(None if value is None else bool(set(value) & set(filters[name])))
    return all(value is True or (value is None and filters["include_unknown"]) for value in tests)


def _sources(sources, private=False):
    _list(sources, "sources", 20, 1)
    identities = set()
    for source in sources:
        _obj(source, SOURCE_FIELDS, "source")
        identity = _identity(source)
        if identity in identities:
            _fail("Invalid duplicate source")
        identities.add(identity)
        for name in ("artifact_sha256", "parsed_artifact_sha256"):
            _hash(source[name])
        _metadata(source["metadata"])
        span_ids = set()
        for span in _list(source["spans"], "spans", 10000, 1):
            _obj(span, "source_span_id sha256 locator " + ("text" if private else "length"), "source span")
            _id(span["source_span_id"])
            _str(span["locator"], "locator", 1000)
            _hash(span["sha256"])
            if span["source_span_id"] in span_ids:
                _fail("Invalid duplicate source span")
            span_ids.add(span["source_span_id"])
            if private:
                _str(span["text"], "source text", 2_000_000)
                if _sha(span["text"].encode()) != span["sha256"]:
                    _fail("Invalid source text hash")
            else:
                _num(span["length"], "source length", 2_000_000, integer=True)
                if not span["length"]:
                    _fail("Empty source span")


def _configs(configs, sources):
    _list(configs, "configurations", 2, 2)
    if [c.get("config_id") for c in configs] != ["baseline", "alternative"]:
        _fail("Invalid configuration arms")
    source_ids = [dict((name, s[name]) for name in IDENTITY) for s in sources]
    for config, size, overlap in zip(configs, (500, 300), (75, 50)):
        _obj(config, CONFIG_FIELDS, "configuration")
        if config["schema_version"] != "m13-config-v1":
            _fail("Invalid configuration schema")
        expected_chunk = dict(max_tokens=size, overlap_tokens=overlap, **CHUNK_POLICY)
        if config["chunk_config"] != expected_chunk or any(type(config["chunk_config"][k]) is not type(v) for k,v in expected_chunk.items()):
            _fail("Invalid frozen chunk configuration")
        embedding = config["embedding_config"]
        _obj(embedding, "model dimensions metric normalization_version config_hash", "embedding configuration")
        without_hash = {k:v for k,v in embedding.items() if k != "config_hash"}
        if without_hash != dict(model="text-embedding-3-small", dimensions=1536, metric="cosine", normalization_version="m05-input-v1") or embedding["config_hash"] != canonical_hash(without_hash):
            _fail("Invalid embedding configuration hash")
        if config["retrieval_parameters"] != EXPECTED_PARAMETERS or config["context_config"] != EXPECTED_CONTEXT:
            _fail("Invalid frozen retrieval/context configuration")
        if config["workflow_profile_id"] != "papers-m11-v1":
            _fail("Invalid workflow profile")
        _hash(config["workflow_profile_sha256"])
        if config["source_ids"] != source_ids:
            _fail("Configuration source mismatch")
    for key in ("embedding_config", "retrieval_parameters", "context_config", "workflow_profile_id", "workflow_profile_sha256", "source_ids"):
        if configs[0][key] != configs[1][key]:
            _fail("Comparison changes more than chunk configuration")


def _validate_questions(questions, judgments, sources):
    _list(questions, "questions", 30, 30)
    expected = [f"D{i:02}" for i in range(1,21)] + [f"H{i:02}" for i in range(1,11)]
    if [q.get("question_id") for q in questions] != expected:
        _fail("Invalid frozen question identities/order")
    qmap = {}
    for q in questions:
        _obj(q, QUESTION_FIELDS, "question")
        if q["split"] != ("dev" if q["question_id"].startswith("D") else "heldout"):
            _fail("Question split mismatch")
        for name in ("text", "category", "expected_behavior"):
            _str(q[name], name)
        _filters(q["filters"])
        _enum(q["answerability"], ("answerable", "partial", "no_answer", "unknown_independence"), "answerability")
        for name in ("forbidden_inferences", "lineage", "known_exposure"):
            _strings(q[name], name, 30)
        _strings(q["gold_ids"], "gold IDs", 3, length=128)
        if bool(q["gold_ids"]) != (q["answerability"] in ("answerable", "partial")):
            _fail("Answerability/gold mismatch")
        if q["label_status"] != "agent_provisional" or q["human_review_status"] != "pending":
            _fail("Human review remains pending")
        qmap[q["question_id"]] = q
    source_map = {_identity(s):s for s in sources}
    gold_map = {}
    for row in _list(judgments, "judgments", 90):
        _obj(row, JUDGMENT_FIELDS, "judgment")
        _id(row["gold_id"])
        if row["gold_id"] in gold_map or row["question_id"] not in qmap:
            _fail("Invalid duplicate/unbound judgment")
        gold_map[row["gold_id"]] = row
        _interval(row)
        source = source_map.get(_identity(row))
        if source is None:
            _fail("Judgment source/version/metadata mismatch")
        span = next((s for s in source["spans"] if s["source_span_id"] == row["source_span_id"]), None)
        if span is None or row["end"] > span["length"] or span["sha256"] != row["source_span_sha256"] or span["locator"] != row["locator"]:
            _fail("Judgment source span mismatch")
        _str(row["quote"], "gold quote", 20000)
        if len(row["quote"]) != row["end"] - row["start"] or _sha(row["quote"].encode()) != row["quote_sha256"]:
            _fail("Judgment quote hash/bounds mismatch")
        if row["label_status"] != "agent_provisional" or row["independent_agent_review"] != "agent_reviewed" or row["human_review_status"] != "pending":
            _fail("Invalid judgment review provenance")
        _str(row["reviewer"], "reviewer", 200)
        _strings(row["limitations"], "limitations", 30)
        annotations = _obj(row["source_annotations"], "source_kind table_id quantitative_extraction_eligible warnings", "source annotations")
        _str(annotations["source_kind"], "source kind", 100)
        _id(annotations["table_id"], nullable=True)
        _bool(annotations["quantitative_extraction_eligible"])
        _strings(annotations["warnings"], "source warnings", 30)
        if not _matches(source["metadata"], qmap[row["question_id"]]["filters"]):
            _fail("Gold source is excluded by question filters")
    for q in questions:
        actual = [j["gold_id"] for j in judgments if j["question_id"] == q["question_id"]]
        if set(actual) != set(q["gold_ids"]):
            _fail("Question/judgment gold mismatch")
        _metric_gold([{k:gold_map[identity][k] for k in METRIC_GOLD_FIELDS.split()} for identity in q["gold_ids"]])


def load_benchmark(root: Path) -> dict:
    """Validate exact frozen file bytes and public source/label/config contracts."""
    root = Path(root)
    freeze_raw = _read(root / "freeze.v1.json", root=root)
    freeze = _obj(_json(freeze_raw), FREEZE_FIELDS, "freeze")
    if freeze["schema_version"] != "m13-freeze-v1" or freeze["human_review_status"] != "pending":
        _fail("Invalid freeze provenance")
    _id(freeze["benchmark_id"])
    _time(freeze["created_at"])
    review = _obj(freeze["independent_review"], "status reviewer evidence_sha256", "independent review")
    if review["status"] != "agent_reviewed":
        _fail("Independent agent review is required")
    _str(review["reviewer"], "reviewer", 200)
    _hash(review["evidence_sha256"])
    if type(freeze["files"]) is not dict or len(freeze["files"]) != 7:
        _fail("Invalid frozen file set")
    raw_files = {}
    for name, digest in freeze["files"].items():
        _hash(digest)
        raw = _read(_relative(root, name), root=root)
        if _sha(raw) != digest:
            _fail("Frozen file hash mismatch")
        raw_files[name] = raw
    if "benchmark.v1.json" not in raw_files:
        _fail("Missing frozen manifest")
    manifest = _obj(_json(raw_files["benchmark.v1.json"]), MANIFEST_FIELDS, "manifest")
    if manifest["schema_version"] != "m13-benchmark-v1" or manifest["benchmark_id"] != freeze["benchmark_id"]:
        _fail("Manifest/freeze mismatch")
    if manifest["label_policy"] != "agent_provisional_human_pending" or manifest["metric_policy"] != "union-full-span_matching-binary-ndcg_single-hit-mrr_at10-v1":
        _fail("Invalid frozen label/metric policy")
    paths = _obj(manifest["question_files"], "dev heldout", "question paths")
    _strings(manifest["config_files"], "configuration paths", 2)
    if len(manifest["config_files"]) != 2:
        _fail("Exactly two configuration files required")
    names = ["benchmark.v1.json", *paths.values(), manifest["judgments_file"], manifest["source_file"], *manifest["config_files"]]
    if len(set(names)) != 7 or set(names) != set(raw_files):
        _fail("Frozen manifest file set mismatch")
    expected_policy = dict(concurrency=1, per_run_usd=.25, daily_usd=5, batch_stop_usd=2, minimum_percentile_n=30)
    if manifest["execution_policy"] != expected_policy or any(type(manifest["execution_policy"][k]) is bool for k in expected_policy):
        _fail("Invalid execution limits")
    attribution = _obj(manifest["attribution"], "title doi license license_url", "attribution")
    for value in attribution.values():
        _str(value, "attribution", 1000)
    if attribution["doi"] != "10.1007/s12072-021-10200-y" or attribution["license"] != "CC BY 4.0" or attribution["license_url"] != "https://creativecommons.org/licenses/by/4.0/":
        _fail("Invalid source attribution")
    def lines(name, maximum):
        raw = raw_files[name].splitlines()
        if not 1 <= len(raw) <= maximum or any(not line.strip() for line in raw):
            _fail("Invalid bounded JSONL")
        return [_json(line) for line in raw]
    questions = lines(paths["dev"],20) + lines(paths["heldout"],10)
    judgments = lines(manifest["judgments_file"],90)
    source_file = _obj(_json(raw_files[manifest["source_file"]]), "schema_version sources", "source file")
    if source_file["schema_version"] != "m13-sources-v1":
        _fail("Invalid source schema")
    sources = source_file["sources"]
    _sources(sources)
    configs = [_json(raw_files[name]) for name in manifest["config_files"]]
    _configs(configs, sources)
    _validate_questions(questions, judgments, sources)
    cases = manifest["generation_cases"]
    expected_cases = [dict(case_id=q["question_id"]+"-1", question_id=q["question_id"], config_id="baseline", repeat=1) for q in questions]
    expected_cases += [dict(case_id=q+"-2", question_id=q, config_id="baseline", repeat=2) for q in ("D11", "D13")]
    if cases != expected_cases or any(type(case["repeat"]) is not int for case in cases):
        _fail("Invalid frozen 32 generation cases")
    if manifest["graph_question_ids"] != ["D07", "D08", "D10"]:
        _fail("Invalid graph subset")
    return dict(manifest=manifest, freeze=freeze, freeze_sha256=_sha(freeze_raw), questions=questions,
                judgments=judgments, sources=sources, configs=configs)


def _validate_preparation(preparation, benchmark):
    _obj(preparation, PREPARATION_FIELDS, "preparation")
    if preparation["schema_version"] != "m13-preparation-v1" or preparation["benchmark_id"] != benchmark["manifest"]["benchmark_id"] or preparation["freeze_sha256"] != benchmark["freeze_sha256"]:
        _fail("Preparation/freeze mismatch")
    _sources(preparation["sources"], private=True)
    projected = []
    span_text = {}
    for source in preparation["sources"]:
        identity = _identity(source)
        spans = []
        for span in source["spans"]:
            span_text[(*identity,span["source_span_id"])] = span["text"]
            spans.append({**{k:v for k,v in span.items() if k != "text"}, "length":len(span["text"])})
        projected.append({**source,"spans":spans})
    if projected != benchmark["sources"]:
        _fail("Private source projection differs from freeze")
    for gold in benchmark["judgments"]:
        text = span_text.get(_span_key(gold))
        if text is None or text[gold["start"]:gold["end"]] != gold["quote"]:
            _fail("Gold quote differs from authoritative source slice")
    configs = _list(preparation["configs"], "prepared configurations", 2, 2)
    if [c.get("config_id") for c in configs] != ["baseline","alternative"]:
        _fail("Invalid prepared configuration arms")
    seen_snapshots = set()
    seen_chunks = set()
    for config, frozen in zip(configs, benchmark["configs"]):
        _obj(config, PREP_CONFIG_FIELDS, "prepared configuration")
        for name in ("hybrid_snapshot_id", "dense_snapshot_id", "chunk_set_id"):
            _id(config[name])
            if config[name] in seen_snapshots:
                _fail("Duplicate prepared snapshot identity")
            seen_snapshots.add(config[name])
        for name in ("hybrid_configuration_hash", "dense_configuration_hash", "chunk_config_sha256"):
            _hash(config[name])
        if config["chunk_config_sha256"] != canonical_hash(frozen["chunk_config"]):
            _fail("Prepared chunk configuration mismatch")
        for chunk in _list(config["chunks"], "prepared chunks", 5000, 1):
            _obj(chunk, CHUNK_FIELDS, "prepared chunk")
            identity = _identity(chunk)
            _id(chunk["chunk_id"])
            if chunk["chunk_id"] in seen_chunks:
                _fail("Duplicate prepared chunk identity")
            seen_chunks.add(chunk["chunk_id"])
            _str(chunk["text"], "chunk text", 20000)
            if _sha(chunk["text"].encode()) != chunk["text_sha256"]:
                _fail("Chunk text hash mismatch")
            for mapping in _list(chunk["mappings"], "prepared mappings", 500, 1):
                _obj(mapping, "source_span_id start end chunk_start chunk_end", "prepared mapping")
                _interval(mapping)
                for name in ("chunk_start", "chunk_end"):
                    _num(mapping[name], "mapping offset", 20000, integer=True)
                text = span_text.get((*identity,mapping["source_span_id"]))
                start,end,cs,ce = (mapping[k] for k in ("start","end","chunk_start","chunk_end"))
                if text is None or end > len(text) or ce > len(chunk["text"]) or ce <= cs or end-start != ce-cs or text[start:end] != chunk["text"][cs:ce]:
                    _fail("Authoritative source/chunk mapping mismatch")
    return preparation


def load_preparation(path: Path, benchmark: dict) -> dict:
    """Load ignored private authoritative source/chunk proof after public freeze."""
    raw = _read(path)
    preparation = _validate_preparation(_json(raw), benchmark)
    return {**preparation,"sha256":_sha(raw)}


def metric_chunk(chunk: dict) -> dict:
    """Project one authoritative prepared chunk, retaining exact source intervals."""
    return {**{k:chunk[k] for k in ("chunk_id",*IDENTITY)},
            "mappings":[{k:m[k] for k in ("source_span_id","start","end")} for m in chunk["mappings"]]}


def eligible_chunks(benchmark: dict, preparation: dict, config_id: str, filters: dict) -> list[dict]:
    """Independent metadata filter oracle using frozen metadata, never app code."""
    _filters(filters)
    config = next((c for c in preparation["configs"] if c["config_id"] == config_id), None)
    if config is None:
        _fail("Unknown configuration")
    eligible = {_identity(source) for source in benchmark["sources"] if _matches(source["metadata"],filters)}
    return [chunk for chunk in config["chunks"] if _identity(chunk) in eligible]


def _usage(value):
    _obj(value, USAGE_FIELDS, "usage")
    for name in USAGE_FIELDS.split():
        if name == "cost_status":
            if value[name] != "partial":
                _fail("Cost accounting must remain partial")
        else:
            _num(value[name], name, integer=name in ("embedding_calls","rerank_calls"))


def _result_common(row, benchmark, preparation, questions):
    q = questions.get(row["question_id"])
    if q is None or row["split"] != q["split"] or row["filters"] != q["filters"]:
        _fail("Result question/split/filter mismatch")
    config = next((c for c in preparation["configs"] if c["config_id"] == row["config_id"]),None)
    if config is None or row["snapshot_id"] != config["hybrid_snapshot_id"]:
        _fail("Result snapshot/configuration mismatch")
    if row["freeze_sha256"] != benchmark["freeze_sha256"] or row["preparation_sha256"] != preparation["sha256"]:
        _fail("Result frozen artifact binding mismatch")
    _hash(row["raw_sha256"])
    _id(row["error_code"],nullable=True)
    _usage(row["usage"])
    return q, config


def _retrieval(row, benchmark, preparation, questions):
    _obj(row, RETRIEVAL_FIELDS, "retrieval result")
    q, config = _result_common(row,benchmark,preparation,questions)
    _enum(row["status"], ("completed","failed","unavailable"), "retrieval status")
    for name in ("search_id","context_id"):
        _id(row[name],nullable=True)
    for name in ("search_created_at","context_created_at"):
        _time(row[name],nullable=True)
    for name in ("search_cached","context_cached"):
        _bool(row[name],nullable=True)
    _enum(row["context_mode"], (None,"reranked","fused_fallback","empty"), "context mode")
    timing = _obj(row["timing_ms"], "search context pipeline", "retrieval timing")
    for value in timing.values():
        _num(value,"timing",3_600_000,nullable=True)
    if row["status"] == "completed":
        if any(row[k] is None for k in ("search_id","context_id","search_created_at","context_created_at","search_cached","context_cached","context_mode")) or any(v is None for v in timing.values()) or row["error_code"] is not None:
            _fail("Completed retrieval lacks required evidence")
        if timing["pipeline"] + 1e-6 < timing["search"] + timing["context"]:
            _fail("Pipeline timing is shorter than serial requests")
    elif row["error_code"] is None:
        _fail("Failed/unavailable result requires reason")
    eligible = eligible_chunks(benchmark,preparation,row["config_id"],q["filters"])
    expected = {c["chunk_id"]:metric_chunk(c) for c in eligible}
    _strings(row["eligible_chunk_ids"],"eligible IDs",5000,length=128)
    if set(row["eligible_chunk_ids"]) != set(expected):
        _fail("Result eligible source set mismatch")
    _obj(row["rankings"],RANKINGS,"rankings")
    for name, maximum in zip(RANKINGS,(40,40,80,10)):
        value = row["rankings"][name]
        if value is None:
            if row["status"] == "completed" and not (name == "rerank" and row["context_mode"] == "fused_fallback"):
                _fail("Completed result missing required ranking")
            continue
        _metric_chunks(value,maximum)
        if any(expected.get(c["chunk_id"]) != c for c in value):
            _fail("Ranking source/version/metadata/mapping mismatch")
    selected = row["selected_context"]
    if selected is not None:
        _metric_chunks(selected,8)
        if any(expected.get(c["chunk_id"]) != c for c in selected):
            _fail("Selected context source mismatch")
    elif row["status"] == "completed":
        _fail("Completed result missing selected context")
    if row["context_mode"] == "fused_fallback" and row["rankings"]["rerank"] is not None:
        _fail("Fallback is not successful reranking")
    fused = row["rankings"]["rrf"]
    if fused is not None:
        candidate_ids = {c["chunk_id"] for c in fused[:30]}
        if any(c["chunk_id"] not in candidate_ids for c in (row["rankings"]["rerank"] or [])) or any(c["chunk_id"] not in candidate_ids for c in (selected or [])):
            _fail("Context/rerank candidate is absent from first thirty fused results")
        if row["context_mode"] == "reranked" and not row["rankings"]["rerank"]:
            _fail("Successful reranking requires actual ranked candidates")
    if row["context_mode"] == "empty" and any(value for value in [*row["rankings"].values(),selected]):
        _fail("Empty context cannot contain ranked candidates")
    if selected:
        order = row["rankings"]["rerank"] if row["context_mode"] == "reranked" else (fused or [])[:30]
        positions = {c["chunk_id"]:i for i,c in enumerate(order or [])}
        previous = -1
        per_document = defaultdict(int)
        for candidate in selected:
            position = positions.get(candidate["chunk_id"], -1)
            per_document[candidate["document_id"]] += 1
            if position <= previous or per_document[candidate["document_id"]] > 2:
                _fail("Selected context violates rank order or per-document cap")
            previous = position
    if not expected and (any(value for value in [*row["rankings"].values(),selected]) or any(row["usage"][k] for k in ("new_cost_usd","embedding_calls","rerank_calls"))):
        _fail("Empty scope cannot incur provider calls or results")
    if (row["search_cached"] and row["usage"]["embedding_calls"]) or (row["context_cached"] and row["usage"]["rerank_calls"]):
        _fail("Cached result cannot claim new provider calls")
    if row["search_cached"] and row["context_cached"] and row["usage"]["new_cost_usd"]:
        _fail("Cached result cannot claim new provider cost")
    return q


def _generation(row, benchmark, preparation, questions):
    _obj(row, GENERATION_FIELDS, "generation result")
    q, _ = _result_common(row,benchmark,preparation,questions)
    case = next((c for c in benchmark["manifest"]["generation_cases"] if c["case_id"] == row["case_id"]),None)
    if case is None or any(row[k] != case[k] for k in ("question_id","config_id","repeat")) or type(row["repeat"]) is not int:
        _fail("Generation case mismatch")
    _enum(row["status"],("completed","failed","cancelled","unavailable"),"generation status")
    allowed = {"completed":("completed","degraded","insufficient"),"failed":("failed",),"cancelled":("cancelled",),"unavailable":(None,)}
    _enum(row["run_status"],allowed[row["status"]],"actual run status")
    for name in ("run_id","draft_id","context_id","assessment_id","registry_snapshot_id"):
        _id(row[name],nullable=True)
    _num(row["registry_revision"],"registry revision",1e9,nullable=True,integer=True)
    if (row["registry_snapshot_id"] is None) != (row["registry_revision"] is None):
        _fail("Registry identity/revision must bind together")
    _enum(row["answer_status"],(None,"supported","partial","insufficient"),"answer status")
    _str(row["answer_text"],"private answer",100000,nullable=True)
    _num(row["generation_calls"],"generation calls",5,integer=True)
    _bool(row["empty_scope"])
    if row["empty_scope"] != (not eligible_chunks(benchmark,preparation,row["config_id"],q["filters"])):
        _fail("Generation empty scope mismatch")
    for name in ("retrieval_cached","context_cached"):
        _bool(row[name],nullable=True)
    timing = _obj(row["timing_ms"],"workflow","workflow timing")
    _num(timing["workflow"],"workflow timing",3_600_000,nullable=True)
    if row["status"] == "completed":
        empty_without_draft = (row["empty_scope"] and row["run_status"] == "insufficient" and row["answer_status"] == "insufficient"
                               and row["draft_id"] is None and row["generation_calls"] == 0)
        if row["run_id"] is None or row["answer_status"] is None or (row["answer_text"] is None and not empty_without_draft) or timing["workflow"] is None or row["error_code"] is not None:
            _fail("Completed workflow lacks required evidence")
    elif row["error_code"] is None:
        _fail("Failed/unavailable workflow requires reason")
    checks = _obj(row["checks"],"citations_valid source_scope_valid forbidden_inferences expected_behavior review_status reviewer human_review_status","generation checks")
    for name in ("citations_valid","source_scope_valid"):
        _bool(checks[name],nullable=True)
    _enum(checks["expected_behavior"],("pass","fail","unassessed"),"expected behavior assessment")
    _enum(checks["review_status"],("agent_reviewed","unassessed"),"semantic review status")
    _str(checks["reviewer"],"reviewer",200,nullable=True)
    if checks["human_review_status"] != "pending":
        _fail("Human review remains pending")
    if (checks["review_status"] == "agent_reviewed") != (checks["reviewer"] is not None):
        _fail("Semantic review attribution mismatch")
    observations = _list(checks["forbidden_inferences"],"forbidden observations",30)
    if [o.get("inference") for o in observations] != q["forbidden_inferences"]:
        _fail("Missing frozen forbidden-inference assessment")
    for observation in observations:
        _obj(observation,"inference status evidence","forbidden observation")
        _enum(observation["status"],("not_observed","observed","unassessed"),"inference assessment")
        _str(observation["evidence"],"private review evidence",4000,nullable=True)
        if observation["status"] != "unassessed" and (observation["evidence"] is None or checks["review_status"] != "agent_reviewed"):
            _fail("Assessed inference requires independent agent evidence")
    failures = []
    if row["empty_scope"]:
        if row["generation_calls"]:
            failures.append("empty_scope_generation")
        if row["status"] == "completed" and row["answer_status"] != "insufficient":
            failures.append("empty_scope_supported_answer")
    for name in ("citations_valid","source_scope_valid"):
        if checks[name] is False:
            failures.append(name)
    if checks["expected_behavior"] == "fail":
        failures.append("expected_behavior")
    if any(o["status"] == "observed" for o in observations):
        failures.append("forbidden_inference")
    assessed = (row["status"] == "completed" and checks["review_status"] == "agent_reviewed" and checks["expected_behavior"] == "pass"
                and checks["citations_valid"] is True and checks["source_scope_valid"] is True
                and all(o["status"] == "not_observed" for o in observations))
    return dict(status="failed" if failures else "agent_verified" if assessed else "unassessed",
                failures=failures, human_review_status="pending", no_answer_case=q["answerability"] in ("no_answer","unknown_independence"))


def _macro(cells):
    if not cells:
        return None
    return {name:statistics.fmean(c[name] for c in cells) for name in ("recall","ndcg","mrr")}


def _latency(config_id, pipeline, population, values, required):
    values = sorted(values)
    n = len(values)
    # Nearest-rank p95; median p50. Explicitly no percentile claim under n=30.
    return dict(config_id=config_id,pipeline=pipeline,population=population,n=n,required=required,
                complete=None if required is None else n == required,exploratory=n < 30,p50_ms=statistics.median(values) if n >= 30 else None,
                p95_ms=values[math.ceil(.95*n)-1] if n >= 30 else None,
                exploratory_median_ms=statistics.median(values) if values and n < 30 else None,
                min_ms=values[0] if values else None,max_ms=values[-1] if values else None)


def score_results(benchmark: dict, rows: list[dict], preparation: dict) -> dict:
    """Validate saved evidence and produce deterministic, sanitized diagnostics.

    Missing/failing answerable cells withhold complete means and paired deltas.
    Observed-case means retain explicit completed/required denominators. Latency
    groups describe the actual serial diagnostic pipeline or M11 terminal run;
    cached retrieval timing is never called provider or whole-workflow latency.
    """
    _obj(benchmark,"manifest freeze freeze_sha256 questions judgments sources configs","loaded benchmark")
    _obj(preparation,PREPARATION_FIELDS+" sha256","loaded preparation")
    _hash(preparation["sha256"])
    _validate_preparation({k:v for k,v in preparation.items() if k != "sha256"},benchmark)
    _list(rows,"result rows",92)
    questions = {q["question_id"]:q for q in benchmark["questions"]}
    retrieval, generation = {}, {}
    cost = {key:0.0 for key in ("recorded_estimate_usd","new_cost_usd","uncertain_reserved_usd","read_units","write_units")}
    cost.update(embedding_calls=0,rerank_calls=0,cost_status="partial",unknown_components=["Pinecone read/write/storage dollar amounts"])
    safety = {}
    run_ids = set()
    for row in rows:
        if type(row) is not dict:
            _fail("Invalid result row")
        if row.get("kind") == "retrieval":
            _retrieval(row,benchmark,preparation,questions)
            key = (row["config_id"],row["question_id"])
            if key in retrieval:
                _fail("Duplicate retrieval cell")
            retrieval[key] = row
        elif row.get("kind") == "generation":
            check = _generation(row,benchmark,preparation,questions)
            key = row["case_id"]
            if key in generation:
                _fail("Duplicate generation case")
            if row["run_id"] is not None:
                if row["run_id"] in run_ids:
                    _fail("One workflow run cannot fill multiple declared generation cases")
                run_ids.add(row["run_id"])
            generation[key], safety[key] = row, check
        else:
            _fail("Invalid result kind")
        for name in cost:
            if name in row["usage"] and name != "cost_status":
                cost[name] += row["usage"][name]
    judgments = {j["gold_id"]:j for j in benchmark["judgments"]}
    cells = []
    for config in benchmark["configs"]:
        for q in benchmark["questions"]:
            row = retrieval.get((config["config_id"],q["question_id"]))
            gold = [{key:judgments[g][key] for key in METRIC_GOLD_FIELDS.split()} for g in q["gold_ids"]]
            for name in (*RANKINGS,"selected_context"):
                ranking = None if row is None else row["selected_context"] if name == "selected_context" else row["rankings"][name]
                available = row is not None and row["status"] == "completed" and ranking is not None
                metrics = rank_metrics(gold,ranking) if available else None
                cells.append(dict(config_id=config["config_id"],question_id=q["question_id"],split=q["split"],category=q["category"],ranking=name,
                                  answerability=q["answerability"],status="missing" if row is None else row["status"],available=available,
                                  gold_count=len(gold),metrics=metrics))
    groups = []
    scopes = [("all","all"),("dev","all"),("heldout","all")]
    scopes += [(split,category) for split in ("all","dev","heldout") for category in sorted({q["category"] for q in benchmark["questions"]})
               if any((split == "all" or q["split"] == split) and q["category"] == category for q in benchmark["questions"])]
    for config in benchmark["configs"]:
        for split,category in scopes:
            for ranking in (*RANKINGS,"selected_context"):
                subset = [c for c in cells if c["config_id"] == config["config_id"] and c["ranking"] == ranking and (split == "all" or c["split"] == split) and (category == "all" or c["category"] == category)]
                required = [c for c in subset if c["gold_count"]]
                completed = [c["metrics"] for c in required if c["available"]]
                observed = _macro(completed)
                groups.append(dict(config_id=config["config_id"],split=split,category=category,ranking=ranking,required_answerable=len(required),completed_answerable=len(completed),
                                   no_gold=len(subset)-len(required),complete_macro=observed if len(required) == len(completed) else None,
                                   observed_macro=observed,missing_or_unavailable=len(required)-len(completed)))
    group_map = {(g["config_id"],g["split"],g["category"],g["ranking"]):g for g in groups}
    paired = []
    for split,category in scopes:
        for ranking in (*RANKINGS,"selected_context"):
            a,b = [group_map[(config,split,category,ranking)] for config in ("baseline","alternative")]
            complete = a["complete_macro"] is not None and b["complete_macro"] is not None
            paired.append(dict(split=split,category=category,ranking=ranking,required_answerable=a["required_answerable"],
                               baseline_completed=a["completed_answerable"],alternative_completed=b["completed_answerable"],
                               complete_delta={name:b["complete_macro"][name]-a["complete_macro"][name] for name in ("recall","ndcg","mrr")} if complete else None))
    latency = []
    for config in benchmark["configs"]:
        selected = [r for r in retrieval.values() if r["config_id"] == config["config_id"] and r["status"] == "completed"]
        for pipeline,field in (("search","search"),("context","context"),("retrieval_context","pipeline")):
            for population,predicate in (("all",lambda r:True),("both_cached",lambda r:r["search_cached"] and r["context_cached"]),
                                         ("neither_cached",lambda r:not r["search_cached"] and not r["context_cached"]),
                                         ("mixed_cache",lambda r:r["search_cached"] != r["context_cached"]),("empty_scope",lambda r:not r["eligible_chunk_ids"]),
                                         ("nonempty_scope",lambda r:bool(r["eligible_chunk_ids"]))):
                subset = [r["timing_ms"][field] for r in selected if predicate(r)]
                latency.append(_latency(config["config_id"],pipeline,population,subset,30 if population == "all" else None))
    generation_cases = []
    for case in benchmark["manifest"]["generation_cases"]:
        row = generation.get(case["case_id"])
        generation_cases.append({**case,"status":"missing" if row is None else row["status"],"run_status":None if row is None else row["run_status"],
                                 "answer_status":None if row is None else row["answer_status"],"run_id":None if row is None else row["run_id"],
                                 "draft_id":None if row is None else row["draft_id"],"context_id":None if row is None else row["context_id"],
                                 "assessment_id":None if row is None else row["assessment_id"],"registry_snapshot_id":None if row is None else row["registry_snapshot_id"],
                                 "registry_revision":None if row is None else row["registry_revision"],
                                 "safety":safety.get(case["case_id"],dict(status="unassessed",failures=[],human_review_status="pending",no_answer_case=questions[case["question_id"]]["answerability"] in ("no_answer","unknown_independence")))})
    complete_generation = [r for r in generation.values() if r["status"] == "completed"]
    for population,predicate in (("terminal_completed",lambda r:True),("first_pass",lambda r:r["repeat"] == 1),
                                 ("development_repetitions",lambda r:r["repeat"] == 2),("supported_answer",lambda r:r["answer_status"] == "supported"),
                                 ("partial_answer",lambda r:r["answer_status"] == "partial"),("insufficient_answer",lambda r:r["answer_status"] == "insufficient"),
                                 ("both_retrieval_context_cached",lambda r:r["retrieval_cached"] and r["context_cached"])):
        values = [r["timing_ms"]["workflow"] for r in complete_generation if predicate(r)]
        required = {"terminal_completed":32,"first_pass":30,"development_repetitions":2}.get(population)
        latency.append(_latency("baseline","workflow",population,values,required))
    return dict(schema_version="m13-scores-v1",benchmark_id=benchmark["manifest"]["benchmark_id"],freeze_sha256=benchmark["freeze_sha256"],preparation_sha256=preparation["sha256"],
                label_status="agent_provisional",human_review_status="pending",release_status="withheld_human_evaluation_pending",
                cells=cells,groups=groups,paired=paired,latency=latency,cost=cost,
                generation=dict(required=32,present=len(generation),terminal_completed=len(complete_generation),cases=generation_cases),
                limitations=["Provisional agent-curated source labels are not human gold.","Matching-based nDCG is sensitive to chunk and gold granularity; higher nDCG alone does not establish greater coverage.",
                             "Diagnostic hybrid retrieval is serial; retrieval/context latency is not parallel M11 or answer latency.","Human faithfulness, usefulness and fresh-user checks remain unperformed."])
