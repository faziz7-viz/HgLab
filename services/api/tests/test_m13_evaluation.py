"""Hand-calculated M13 fixtures. Illustrative — not research evidence.

These tests catch score inflation, frozen-evidence substitution, silent missing
cells, and pretending incomplete semantic review or small samples passed.
"""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "m13_evaluation.py"


def core():
    assert SCRIPT.exists(), "M13 pure evaluation implementation is missing"
    spec = importlib.util.spec_from_file_location("m13_evaluation", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


FILTERS = dict(year_min=None, year_max=None, source_types=[], full_text_only=False,
               human_status=None, target_ids=[], phenotype_ids=[], ancestries=[], include_unknown=False)
IDENTITY = dict(document_id="illustrative-document", version_id="illustrative-version", metadata_revision_id="illustrative-metadata")


def gold(identity="gold-1", start=0, end=10, span="span-1"):
    return dict(gold_id=identity, **IDENTITY, source_span_id=span, start=start, end=end)


def chunk(identity="chunk-1", start=0, end=10, span="span-1"):
    return dict(chunk_id=identity, **IDENTITY, mappings=[dict(source_span_id=span, start=start, end=end)])


def write_fixture(root):
    """Create a fully synthetic, bounded 30-question frozen contract example."""
    root.mkdir(exist_ok=True)
    (root / "configs").mkdir()
    text = "αβ gamma delta\n"
    metadata = dict(publication_year=2021, source_type="primary_research", coverage="full_text",
                    human_status=None, target_ids=None, phenotype_ids=None, ancestries=None)
    source = dict(**IDENTITY, artifact_sha256=sha("synthetic artifact"), parsed_artifact_sha256=sha("synthetic parsed"),
                  metadata=metadata, spans=[dict(source_span_id="span-1", length=len(text), sha256=sha(text), locator="Illustrative paragraph")])
    questions, judgments = [], []
    for split, prefix, count in [("dev", "D", 20), ("heldout", "H", 10)]:
        for number in range(1, count + 1):
            qid = f"{prefix}{number:02}"
            no_answer = qid in {"D09", "H09"}
            filters = deepcopy(FILTERS)
            if no_answer:
                filters["year_min"] = 2022
            questions.append(dict(question_id=qid, split=split, text=f"Illustrative question {qid}?", category="empty" if no_answer else "identifier", filters=filters,
                                  answerability="no_answer" if no_answer else "answerable", expected_behavior="State insufficient evidence." if no_answer else "Name the illustrative letters only.",
                                  forbidden_inferences=["Do not assert a participant total."], gold_ids=[] if no_answer else [qid + "-G1"],
                                  lineage=[f"M00-Q{number:02}"] if prefix == "D" and number <= 10 else [], known_exposure=["synthetic test"],
                                  label_status="agent_provisional", human_review_status="pending"))
            if not no_answer:
                judgments.append(dict(gold(qid + "-G1", 0, 2), question_id=qid, source_span_sha256=sha(text), quote_sha256=sha(text[:2]), quote=text[:2], locator="Illustrative paragraph",
                                      label_status="agent_provisional", independent_agent_review="agent_reviewed", human_review_status="pending", reviewer="synthetic independent agent",
                                      limitations=["Illustrative — not research evidence."], source_annotations=dict(source_kind="paragraph", table_id=None, quantitative_extraction_eligible=True, warnings=[])))
    embedding = dict(model="text-embedding-3-small", dimensions=1536, metric="cosine", normalization_version="m05-input-v1")
    embedding["config_hash"] = sha(canonical(embedding))
    configs = []
    for config_id, size, overlap in [("baseline", 500, 75), ("alternative", 300, 50)]:
        configs.append(dict(schema_version="m13-config-v1", config_id=config_id,
                            chunk_config=dict(max_tokens=size, overlap_tokens=overlap, tokenizer="cl100k_base", tokenizer_version="0.14.0", splitter_version="m04-recursive-v1", boundary_policy="paragraph-sentence-word-character-v1", context_policy="title-section-v1", table_policy="header-row-groups-v1"),
                            embedding_config=deepcopy(embedding), retrieval_parameters=dict(dense_top_k=40, lexical_top_k=40, fused_top_k=80, rrf_k=60),
                            context_config=dict(model="bge-reranker-v2-m3", api_version="2026-07", truncate="NONE", candidates=30, top_n=10, chunks=8, per_document=2, tokens=6000, price_usd=.002, version="m07-context-v1"),
                            workflow_profile_id="papers-m11-v1", workflow_profile_sha256=sha("synthetic workflow"), source_ids=[deepcopy(IDENTITY)]))
    manifest = dict(schema_version="m13-benchmark-v1", benchmark_id="illustrative-m13-v1",
                    question_files=dict(dev="questions.dev.jsonl", heldout="questions.heldout.jsonl"), judgments_file="judgments.jsonl", source_file="configs/sources.v1.json",
                    config_files=["configs/baseline.v1.json", "configs/alternative.v1.json"], label_policy="agent_provisional_human_pending",
                    metric_policy="union-full-span_matching-binary-ndcg_single-hit-mrr_at10-v1",
                    generation_cases=[dict(case_id=q["question_id"]+"-1", question_id=q["question_id"], config_id="baseline", repeat=1) for q in questions] + [dict(case_id=qid+"-2", question_id=qid, config_id="baseline", repeat=2) for qid in ["D11", "D13"]],
                    graph_question_ids=["D07", "D08", "D10"], execution_policy=dict(concurrency=1, per_run_usd=.25, daily_usd=5, batch_stop_usd=2, minimum_percentile_n=30),
                    attribution=dict(title="Illustrative — not research evidence", doi="10.1007/s12072-021-10200-y", license="CC BY 4.0", license_url="https://creativecommons.org/licenses/by/4.0/"))
    files = {"benchmark.v1.json": manifest, "configs/sources.v1.json": dict(schema_version="m13-sources-v1", sources=[source])}
    files.update({"configs/" + c["config_id"] + ".v1.json": c for c in configs})
    for name, value in files.items():
        (root / name).write_text(canonical(value)+"\n")
    for name, rows in [("questions.dev.jsonl", questions[:20]), ("questions.heldout.jsonl", questions[20:]), ("judgments.jsonl", judgments)]:
        (root / name).write_text("".join(canonical(row)+"\n" for row in rows))
    hashes = {name: sha((root/name).read_bytes()) for name in [*files, "questions.dev.jsonl", "questions.heldout.jsonl", "judgments.jsonl"]}
    freeze = dict(schema_version="m13-freeze-v1", benchmark_id=manifest["benchmark_id"], created_at="2026-11-04T10:00:00Z", files=hashes,
                  independent_review=dict(status="agent_reviewed", reviewer="synthetic independent agent", evidence_sha256=sha("synthetic review")), human_review_status="pending")
    (root/"freeze.v1.json").write_text(canonical(freeze)+"\n")
    private_source = deepcopy(source)
    private_source["spans"][0].pop("length")
    private_source["spans"][0]["text"] = text
    prepared_configs = []
    for config in configs:
        cid = config["config_id"]
        prepared_configs.append(dict(config_id=cid, hybrid_snapshot_id=cid+"-hybrid", dense_snapshot_id=cid+"-dense", chunk_set_id=cid+"-chunks", hybrid_configuration_hash=sha(cid+"-hybrid-config"), dense_configuration_hash=sha(cid+"-dense-config"), chunk_config_sha256=sha(canonical(config["chunk_config"])),
                                     chunks=[dict(chunk_id=cid+"-chunk", **IDENTITY, text=text, text_sha256=sha(text), mappings=[dict(source_span_id="span-1", start=0, end=len(text), chunk_start=0, chunk_end=len(text))])]))
    prep = dict(schema_version="m13-preparation-v1", benchmark_id=manifest["benchmark_id"], freeze_sha256=sha((root/"freeze.v1.json").read_bytes()), sources=[private_source], configs=prepared_configs)
    private_path = root.parent / "private-preparation.json"
    private_path.write_text(canonical(prep)+"\n")
    return private_path


def loaded(tmp_path):
    m = core()
    path = write_fixture(tmp_path/"evals")
    benchmark = m.load_benchmark(tmp_path/"evals")
    return m, benchmark, m.load_preparation(path, benchmark), path


def usage(**values):
    return dict(recorded_estimate_usd=.002, new_cost_usd=0, uncertain_reserved_usd=0,
                embedding_calls=0, rerank_calls=0, read_units=0, write_units=0, cost_status="partial", **values)


def retrieval_rows(m, benchmark, preparation):
    rows = []
    for cfg in preparation["configs"]:
        for q in benchmark["questions"]:
            eligible = m.eligible_chunks(benchmark, preparation, cfg["config_id"], q["filters"])
            ranked = [m.metric_chunk(c) for c in eligible]
            rows.append(dict(kind="retrieval", question_id=q["question_id"], split=q["split"], config_id=cfg["config_id"], freeze_sha256=benchmark["freeze_sha256"], preparation_sha256=preparation["sha256"], snapshot_id=cfg["hybrid_snapshot_id"], filters=deepcopy(q["filters"]), status="completed", error_code=None,
                             search_id=cfg["config_id"]+q["question_id"]+"-search", context_id=cfg["config_id"]+q["question_id"]+"-context", search_created_at="2026-11-04T10:00:00Z", context_created_at="2026-11-04T10:00:01Z", search_cached=True, context_cached=True, context_mode="reranked" if ranked else "empty", eligible_chunk_ids=[c["chunk_id"] for c in eligible], rankings={name:deepcopy(ranked) for name in ["lexical", "dense", "rrf", "rerank"]}, selected_context=deepcopy(ranked), timing_ms=dict(search=10, context=20, pipeline=30), usage=usage(), raw_sha256=sha("synthetic raw")))
    return rows


def generation_row(benchmark, preparation, qid="D09"):
    q = next(q for q in benchmark["questions"] if q["question_id"] == qid)
    return dict(kind="generation", case_id=qid+"-1", question_id=qid, split=q["split"], config_id="baseline", repeat=1, freeze_sha256=benchmark["freeze_sha256"], preparation_sha256=preparation["sha256"], snapshot_id="baseline-hybrid", filters=deepcopy(q["filters"]), status="completed", error_code=None, run_id="synthetic-run", draft_id="synthetic-draft", context_id="synthetic-context", assessment_id=None, registry_snapshot_id=None, registry_revision=None, run_status="insufficient", answer_status="insufficient", answer_text="No eligible source.", generation_calls=0, empty_scope=True, retrieval_cached=False, context_cached=False, timing_ms=dict(workflow=100), usage=usage(), checks=dict(citations_valid=True, source_scope_valid=True, forbidden_inferences=[dict(inference=s, status="not_observed", evidence="The actual output contains no count.") for s in q["forbidden_inferences"]], expected_behavior="pass", review_status="agent_reviewed", reviewer="independent synthetic reviewer", human_review_status="pending"), raw_sha256=sha("synthetic generation"))


def test_union_recall_does_not_invent_single_hit_relevance():
    result = core().rank_metrics([gold()], [chunk("left",0,6), chunk("right",5,10)])
    assert result == dict(recalled_count=1, gold_count=1, recall=1.0, ndcg=0.0, mrr=0.0)


def test_duplicate_coverage_adds_no_recall_or_ranking_gain():
    result = core().rank_metrics([gold(), gold("g2",20,30)], [chunk("a"), chunk("b"), chunk("c",20,30)])
    assert result["recall"] == 1
    assert result["ndcg"] == pytest.approx(1.5 / 1.6309297535714575)
    assert result["mrr"] == 1


def test_one_chunk_two_gold_units_cannot_exceed_unit_ndcg():
    result = core().rank_metrics([gold("a",0,5),gold("b",5,10)], [chunk()])
    assert result["recall"] == 1
    assert result["ndcg"] == pytest.approx(.6131471927654584)
    assert result["mrr"] == 1


def test_matching_chooses_assignment_that_preserves_later_unique_match():
    result = core().rank_metrics([gold("a",0,5),gold("b",5,10)], [chunk(),chunk("only-a",0,5)])
    assert result["ndcg"] == pytest.approx(1)


def test_order_and_cutoff_are_preserved_without_local_score_sorting():
    result = core().rank_metrics([gold()], [chunk("miss",20,30),chunk("hit")])
    assert result["mrr"] == .5
    assert result["ndcg"] == pytest.approx(.6309297535714575)
    assert core().rank_metrics([gold()], [chunk("miss",20,30),chunk("hit")], k=1)["recall"] == 0


@pytest.mark.parametrize("second", [gold("same",0,10),gold("nested",2,5),gold("overlap",8,11)])
def test_overlapping_gold_is_rejected(second):
    with pytest.raises(ValueError, match="overlap"):
        core().rank_metrics([gold(),second], [chunk()])


def test_repeated_chunk_id_is_invalid_even_beyond_cutoff():
    with pytest.raises(ValueError, match="duplicate"):
        core().rank_metrics([gold()], [chunk(),chunk()], k=1)


def test_empty_gold_is_unscored_not_a_perfect_answer():
    assert core().rank_metrics([], []) == dict(recalled_count=0,gold_count=0,recall=None,ndcg=None,mrr=None)


@pytest.mark.parametrize("field", ["version_id", "metadata_revision_id", "document_id"])
def test_same_offsets_wrong_source_do_not_score(field):
    c=chunk(); c[field]="different"
    assert core().rank_metrics([gold()], [c])["recall"] == 0


def test_frozen_loader_and_private_source_proof(tmp_path):
    m,b,p,_=loaded(tmp_path)
    assert len(b["questions"]) == 30
    assert len(b["manifest"]["generation_cases"]) == 32
    assert len(p["configs"]) == 2
    assert all("text" not in span for source in b["sources"] for span in source["spans"])
    assert p["sha256"]


def test_frozen_bytes_tamper_fails_even_when_json_meaning_is_unchanged(tmp_path):
    m,_,_,_=loaded(tmp_path)
    path=tmp_path/"evals"/"questions.heldout.jsonl"
    path.write_text(path.read_text()+"\n")
    with pytest.raises(ValueError, match="hash"):
        m.load_benchmark(tmp_path/"evals")


@pytest.mark.parametrize("target", ["freeze.v1.json", "questions.dev.jsonl", "private-preparation.json"])
def test_special_file_rejected_before_blocking_read(tmp_path, target):
    import os
    import subprocess
    import sys
    private = write_fixture(tmp_path/"evals")
    path = private if target == "private-preparation.json" else tmp_path/"evals"/target
    path.unlink(); os.mkfifo(path)
    code = ("import importlib.util,sys; s=importlib.util.spec_from_file_location('m',sys.argv[1]); "
            "m=importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
            "try: m._read(sys.argv[2])\nexcept ValueError: sys.exit(0)\n"
            "sys.exit(1)\n")
    try:
        result = subprocess.run([sys.executable, "-c", code, str(SCRIPT), str(path)], timeout=2, capture_output=True)
    except subprocess.TimeoutExpired:
        pytest.fail("Evaluation file read blocked before rejecting FIFO")
    assert result.returncode == 0


@pytest.mark.parametrize("target", ["freeze.v1.json", "questions.dev.jsonl", "private-preparation.json", "configs"])
def test_symlinked_evaluation_inputs_rejected(tmp_path, target):
    m,b,_,private=loaded(tmp_path)
    path = private if target == "private-preparation.json" else tmp_path/"evals"/target
    other = tmp_path/("original-"+target)
    path.rename(other); path.symlink_to(other, target_is_directory=target=="configs")
    with pytest.raises(ValueError):
        if target == "private-preparation.json": m.load_preparation(private,b)
        else: m.load_benchmark(tmp_path/"evals")


def test_in_root_directory_symlink_does_not_bypass_descriptor_policy(tmp_path):
    m,b,_,_=loaded(tmp_path)
    root=tmp_path/"evals"; (root/"configs").rename(root/"original-configs")
    (root/"configs").symlink_to(root/"original-configs",target_is_directory=True)
    with pytest.raises(ValueError): m.load_benchmark(root)


@pytest.mark.parametrize("attack", ["not_reranked", "reordered", "per_document", "fallback_reordered"])
def test_selected_context_obeys_actual_rank_order_and_document_cap(tmp_path, attack):
    m,b,p,path=loaded(tmp_path)
    private=json.loads(path.read_text())
    cfg=private["configs"][0]
    original=cfg["chunks"][0]
    cfg["chunks"]=[dict(deepcopy(original),chunk_id=f"synthetic-chunk-{n}") for n in range(3)]
    path.write_text(canonical(private)); p=m.load_preparation(path,b)
    row=next(r for r in retrieval_rows(m,b,p) if r["config_id"]=="baseline" and r["question_id"]=="D01")
    rank=row["rankings"]["rrf"]
    row["selected_context"]=deepcopy(rank[:2])
    # A valid two-chunk selection passes first, so rejection tests the specific attack.
    m.score_results(b,[deepcopy(row)],p)
    if attack=="not_reranked":
        row["rankings"]["rerank"]=deepcopy(rank[:1]);row["selected_context"]=deepcopy(rank[1:2])
    elif attack=="reordered": row["selected_context"]=deepcopy(list(reversed(rank[:2])))
    elif attack=="per_document": row["selected_context"]=deepcopy(rank)
    else:
        row["context_mode"]="fused_fallback";row["rankings"]["rerank"]=None
        row["selected_context"]=deepcopy(list(reversed(rank[:2])))
    with pytest.raises(ValueError): m.score_results(b,[row],p)


def test_private_source_slice_substitution_fails(tmp_path):
    m,b,_,path=loaded(tmp_path)
    data=json.loads(path.read_text()); data["sources"][0]["spans"][0]["text"]="XX gamma delta\n"
    path.write_text(canonical(data))
    with pytest.raises(ValueError, match="source"):
        m.load_preparation(path,b)


def test_chunk_mapping_text_substitution_fails(tmp_path):
    m,b,_,path=loaded(tmp_path)
    data=json.loads(path.read_text()); c=data["configs"][0]["chunks"][0]; c["mappings"][0]["start"]=1
    path.write_text(canonical(data))
    with pytest.raises(ValueError, match="mapping"):
        m.load_preparation(path,b)


def test_unknown_keys_duplicate_json_keys_nonfinite_and_path_escape_fail(tmp_path):
    m,b,_,path=loaded(tmp_path)
    data=json.loads(path.read_text()); data["surprise"]=True; path.write_text(canonical(data))
    with pytest.raises(ValueError): m.load_preparation(path,b)
    path.write_text('{"schema_version":"a","schema_version":"b"}')
    with pytest.raises(ValueError, match="duplicate"): m.load_preparation(path,b)
    path.write_text('{"value":NaN}')
    with pytest.raises(ValueError): m.load_preparation(path,b)
    freeze=tmp_path/"evals"/"freeze.v1.json"; value=json.loads(freeze.read_text()); value["files"]["../outside.json"]=sha("x"); freeze.write_text(canonical(value))
    with pytest.raises(ValueError): m.load_benchmark(tmp_path/"evals")


def test_scores_preserve_required_denominators_and_partial_costs(tmp_path):
    m,b,p,_=loaded(tmp_path); report=m.score_results(b,retrieval_rows(m,b,p),p)
    group=next(g for g in report["groups"] if g["config_id"]=="baseline" and g["split"]=="all" and g["category"]=="all" and g["ranking"]=="dense")
    assert group["required_answerable"]==28
    assert group["completed_answerable"]==28
    assert group["no_gold"]==2
    assert group["complete_macro"]==dict(recall=1.0,ndcg=1.0,mrr=1.0)
    assert report["cost"]["new_cost_usd"]==0
    assert report["cost"]["recorded_estimate_usd"]==pytest.approx(.12)
    assert report["release_status"]=="withheld_human_evaluation_pending"
    assert report["generation"]["required"]==32 and report["generation"]["present"]==0


@pytest.mark.parametrize("change", ["missing","failed","fallback"])
def test_missing_failed_or_unavailable_answerable_cell_withholds_complete_macro(tmp_path,change):
    m,b,p,_=loaded(tmp_path); rows=retrieval_rows(m,b,p)
    if change=="missing": rows.pop(0)
    elif change=="failed": rows[0].update(status="failed",error_code="SYNTHETIC_FAILURE")
    else: rows[0].update(context_mode="fused_fallback"); rows[0]["rankings"]["rerank"]=None
    report=m.score_results(b,rows,p)
    ranking="rerank" if change=="fallback" else "dense"
    group=next(g for g in report["groups"] if g["config_id"]=="baseline" and g["split"]=="all" and g["category"]=="all" and g["ranking"]==ranking)
    assert group["complete_macro"] is None
    assert group["observed_macro"]["recall"]==1
    assert group["completed_answerable"]==27 and group["required_answerable"]==28
    assert next(g for g in report["paired"] if g["split"]=="all" and g["category"]=="all" and g["ranking"]==ranking)["complete_delta"] is None


@pytest.mark.parametrize("change",["version","metadata","filter","eligible","snapshot","config","preparation","duplicate"])
def test_result_scope_substitution_fails_before_scoring(tmp_path,change):
    m,b,p,_=loaded(tmp_path); rows=retrieval_rows(m,b,p)
    if change=="version": rows[0]["rankings"]["dense"][0]["version_id"]="wrong"
    elif change=="metadata": rows[0]["rankings"]["dense"][0]["metadata_revision_id"]="wrong"
    elif change=="filter": rows[0]["filters"]["year_min"]=2022
    elif change=="eligible": rows[0]["eligible_chunk_ids"]=[]
    elif change=="snapshot": rows[0]["snapshot_id"]="wrong"
    elif change=="config": rows[0]["config_id"]="wrong"
    elif change=="preparation": rows[0]["preparation_sha256"]="0"*64
    else: rows.append(deepcopy(rows[0]))
    with pytest.raises(ValueError): m.score_results(b,rows,p)


def test_metadata_unknown_filter_and_strict_full_text_are_independent(tmp_path):
    m,b,p,_=loaded(tmp_path)
    filters=deepcopy(FILTERS); filters["human_status"]="human"
    assert m.eligible_chunks(b,p,"baseline",filters)==[]
    filters["include_unknown"]=True
    assert len(m.eligible_chunks(b,p,"baseline",filters))==1
    filters["year_min"]=2022
    assert m.eligible_chunks(b,p,"baseline",filters)==[]


def test_cached_result_cannot_claim_new_provider_cost_calls(tmp_path):
    m,b,p,_=loaded(tmp_path); rows=retrieval_rows(m,b,p); rows[0]["usage"]["rerank_calls"]=1
    with pytest.raises(ValueError,match="[Cc]ache"): m.score_results(b,rows,p)


def test_percentiles_require_thirty_completed_in_named_population(tmp_path):
    m,b,p,_=loaded(tmp_path); rows=retrieval_rows(m,b,p); report=m.score_results(b,rows,p)
    full=next(g for g in report["latency"] if g["config_id"]=="baseline" and g["population"]=="all" and g["pipeline"]=="retrieval_context")
    assert full["n"]==30 and full["p95_ms"]==30
    report=m.score_results(b,rows[1:],p)
    incomplete=next(g for g in report["latency"] if g["config_id"]=="baseline" and g["population"]=="all" and g["pipeline"]=="retrieval_context")
    assert incomplete["n"]==29 and incomplete["p95_ms"] is None and incomplete["exploratory"] is True


def test_completed_no_answer_case_requires_independent_semantic_review(tmp_path):
    m,b,p,_=loaded(tmp_path); row=generation_row(b,p); row["checks"].update(review_status="unassessed",reviewer=None,expected_behavior="unassessed")
    row["checks"]["forbidden_inferences"][0].update(status="unassessed",evidence=None)
    result=m.score_results(b,[row],p)["generation"]["cases"][8]
    assert result["safety"]["status"]=="unassessed" and result["safety"]["human_review_status"]=="pending"


@pytest.mark.parametrize("change", ["generation","unsupported","forbidden"])
def test_material_no_answer_violations_are_not_hidden_by_completed_status(tmp_path,change):
    m,b,p,_=loaded(tmp_path); row=generation_row(b,p)
    if change=="generation": row["generation_calls"]=1
    elif change=="unsupported": row["answer_status"]="supported"
    else: row["checks"]["forbidden_inferences"][0]["status"]="observed"
    case=m.score_results(b,[row],p)["generation"]["cases"][8]
    assert case["safety"]["status"]=="failed"


def test_agent_no_answer_review_never_becomes_human_approval(tmp_path):
    m,b,p,_=loaded(tmp_path); report=m.score_results(b,[generation_row(b,p)],p)
    assert report["generation"]["cases"][8]["safety"]["status"]=="agent_verified"
    assert report["release_status"]=="withheld_human_evaluation_pending"
    assert "answer_text" not in canonical(report)


def test_repeated_generation_run_cannot_fill_another_declared_case(tmp_path):
    m,b,p,_=loaded(tmp_path)
    first=generation_row(b,p,"D11"); first.update(empty_scope=False,run_status="completed",answer_status="supported",generation_calls=1)
    second=deepcopy(first); second.update(case_id="D11-2",repeat=2)
    with pytest.raises(ValueError,match="run"):
        m.score_results(b,[first,second],p)


def test_context_rank_must_come_from_actual_first_thirty_fused_candidates(tmp_path):
    m,b,p,_=loaded(tmp_path); rows=retrieval_rows(m,b,p)
    rows[0]["rankings"]["rrf"]=[]
    with pytest.raises(ValueError,match="context|rerank"):
        m.score_results(b,rows,p)


def test_cache_subgroup_does_not_claim_missing_cases_were_completed(tmp_path):
    m,b,p,_=loaded(tmp_path)
    report=m.score_results(b,retrieval_rows(m,b,p)[1:],p)
    group=next(g for g in report["latency"] if g["config_id"]=="baseline" and g["pipeline"]=="retrieval_context" and g["population"]=="both_cached")
    assert group["required"] is None and group["complete"] is None
    assert group["n"]==29 and group["p95_ms"] is None


def test_generation_raw_status_cannot_turn_failed_workflow_into_completed(tmp_path):
    m,b,p,_=loaded(tmp_path); row=generation_row(b,p); row["run_status"]="failed"
    with pytest.raises(ValueError,match="run status"):
        m.score_results(b,[row],p)


def test_zero_sample_latency_has_no_percentiles_or_perfect_macro(tmp_path):
    m,b,p,_=loaded(tmp_path); report=m.score_results(b,[],p)
    assert all(g["p50_ms"] is None and g["p95_ms"] is None for g in report["latency"])
    assert all(g["complete_macro"] is None for g in report["groups"])
    assert all(g["complete_delta"] is None for g in report["paired"])


def test_nonfinite_and_boolean_timings_are_rejected(tmp_path):
    m,b,p,_=loaded(tmp_path)
    for value in [float("nan"),float("inf"),True,-1]:
        rows=retrieval_rows(m,b,p); rows[0]["timing_ms"]["search"]=value
        with pytest.raises(ValueError): m.score_results(b,rows,p)


def test_full_text_filter_does_not_include_unknown_coverage():
    m=core(); filters=deepcopy(FILTERS); filters.update(full_text_only=True,include_unknown=True)
    metadata=dict(publication_year=None,source_type=None,coverage=None,human_status=None,target_ids=None,phenotype_ids=None,ancestries=None)
    assert m._matches(metadata,filters) is False


def test_all_thirty_two_completed_workflows_are_separate_from_supported_answers(tmp_path):
    m,b,p,_=loaded(tmp_path); rows=[]
    for case in b["manifest"]["generation_cases"]:
        row=generation_row(b,p,case["question_id"])
        row.update(case_id=case["case_id"],repeat=case["repeat"],run_id="run-"+case["case_id"])
        if case["question_id"] not in {"D09","H09"}:
            row.update(empty_scope=False,run_status="completed",answer_status="supported",generation_calls=1)
        rows.append(row)
    result=m.score_results(b,rows,p)
    terminal=next(g for g in result["latency"] if g["pipeline"]=="workflow" and g["population"]=="terminal_completed")
    supported=next(g for g in result["latency"] if g["pipeline"]=="workflow" and g["population"]=="supported_answer")
    assert terminal["n"]==32 and terminal["p95_ms"]==100
    assert supported["n"]==30
    assert result["generation"]["terminal_completed"]==32


def test_empty_insufficient_workflow_can_honestly_have_no_draft_or_answer(tmp_path):
    m,b,p,_=loaded(tmp_path); row=generation_row(b,p)
    row.update(answer_text=None,draft_id=None,context_id=None)
    case=m.score_results(b,[row],p)["generation"]["cases"][8]
    assert case["safety"]["status"]=="agent_verified"


def test_nonempty_completed_workflow_cannot_use_absent_answer_exception(tmp_path):
    m,b,p,_=loaded(tmp_path); row=generation_row(b,p,"D11")
    row.update(answer_text=None,draft_id=None,empty_scope=False)
    with pytest.raises(ValueError,match="evidence"):
        m.score_results(b,[row],p)


def test_declared_development_repetitions_are_exploratory_not_thirty_samples(tmp_path):
    m,b,p,_=loaded(tmp_path); rows=[]
    for qid in ("D11","D13"):
        row=generation_row(b,p,qid)
        row.update(case_id=qid+"-2",repeat=2,run_id="run-"+qid,empty_scope=False,run_status="completed",answer_status="supported",generation_calls=1)
        rows.append(row)
    report=m.score_results(b,rows,p)
    repeat=next(g for g in report["latency"] if g["pipeline"]=="workflow" and g["population"]=="development_repetitions")
    first=next(g for g in report["latency"] if g["pipeline"]=="workflow" and g["population"]=="first_pass")
    assert repeat["n"]==2 and repeat["required"]==2 and repeat["exploratory"] and repeat["p95_ms"] is None
    assert first["n"]==0 and first["required"]==30 and first["p95_ms"] is None
