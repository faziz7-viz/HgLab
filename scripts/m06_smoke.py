"""Offline M06 rank/filter checks; opt-in bounded live read acceptance.

--live --dense-snapshot UUID reuses an existing 46-chunk M05 snapshot and
two already-cached question vectors. It prepares a local lexical projection,
reconciles the existing Pinecone records, and makes at most three new logical
Pinecone searches. It creates no index and performs no embedding preparation.
"""
import argparse
from datetime import datetime, timezone
from fractions import Fraction
import json
import math
from pathlib import Path
import sys
import time
from uuid import UUID, uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
from app.config import Settings
from app.persistence import PostgresStore
from app.observability import TraceRecorder
from app.retrieval.filters import FilterSpec, matches_metadata
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.providers import CONFIG_HASH, input_hash, validate_vector
from app.retrieval.service import fingerprint

BASE = "http://127.0.0.1:3000"
QUESTIONS = (
    "HSD17B13 rs72613567 and severity of liver fibrosis in non-alcoholic fatty liver disease",
    "How is the HSD17B13 gene variant related to liver scarring in people with fatty liver disease?",
)
PARAMETERS = {"dense_top_k": 40, "lexical_top_k": 40, "fused_top_k": 80, "rrf_k": 60}


def offline_check():
    hits = reciprocal_rank_fusion(["A", "B", "A"], ["B", "A", "C"])
    assert [hit["chunk_id"] for hit in hits] == ["A", "B", "C"]
    assert hits[0]["score"] == hits[1]["score"] == float(Fraction(123, 3782))
    assert hits[2]["score"] == 1 / 63 and hits[2]["dense_rank"] is None
    unknown = {"publication_year": None, "source_type": "primary_research", "coverage": "full_text"}
    assert not matches_metadata(unknown, FilterSpec(year_min=2021))
    assert matches_metadata(unknown, FilterSpec(year_min=2021, include_unknown=True))
    assert not matches_metadata({**unknown, "publication_year": 2020}, FilterSpec(year_min=2021, include_unknown=True))
    return {"hand_computed_rrf": "passed", "stable_tie_and_dedup": "passed",
            "missing_branch_zero": "passed", "unknown_filter_rules": "passed", "network_calls": 0}


def exchange(client, path, body=None, expected=200):
    response = client.request("GET" if body is None else "POST", path, json=body,
        headers={"Idempotency-Key": str(uuid4())} if body is not None else {})
    if response.status_code != expected:
        raise RuntimeError(f"Local acceptance endpoint returned HTTP {response.status_code}.")
    return response.json()


def cached_vectors_and_ledger(settings):
    store = PostgresStore(settings)
    with store.connect() as connection:
        vectors = connection.execute("SELECT input_hash,vector,fingerprint FROM dense_vectors WHERE workspace_id=%s AND config_hash=%s AND input_hash=ANY(%s)",
            (settings.workspace_id, CONFIG_HASH, [input_hash(q) for q in QUESTIONS])).fetchall()
        assert len(vectors) == 2, "Both original question vectors must already be cached before this bounded check."
        for row in vectors:
            assert fingerprint(validate_vector(row["vector"])) == row["fingerprint"]
        ledger = connection.execute("""SELECT count(*) AS calls, COALESCE(sum(input_tokens),0) AS tokens,
            COALESCE(sum(actual_usd),0) AS estimated_embedding_usd,
            count(*) FILTER (WHERE state='uncertain') AS uncertain
            FROM dense_reservations WHERE workspace_id=%s""", (settings.workspace_id,)).fetchone()
    return ledger


def verify_result(client, search, snapshot, question, filters, *, expect_empty=False):
    assert search["snapshot_id"] == snapshot["id"] and search["configuration_hash"] == snapshot["configuration_hash"]
    assert search["query_hash"] == input_hash(question)
    assert search["filters"] == filters and search["parameters"] == PARAMETERS and search["retrieval_mode"] == "hybrid"
    assert len(search["results"]) <= 80
    assert bool(search["results"]) != expect_empty
    members = {(m["document_id"], m["version_id"], m["chunk_set_id"]) for m in snapshot["members"]}
    branch_maps = {}
    for name in ("dense", "lexical"):
        branch = search["branches"][name]
        hits = branch["hits"]
        assert [hit["rank"] for hit in hits] == list(range(1, len(hits) + 1))
        assert len({hit["chunk_id"] for hit in hits}) == len(hits) <= 40
        assert branch["status"] == ("skipped_empty_scope" if expect_empty else "succeeded")
        branch_maps[name] = {hit["chunk_id"]: hit for hit in hits}
    all_ids = branch_maps["dense"].keys() | branch_maps["lexical"].keys()
    expected = []
    for chunk_id in all_ids:
        dense = branch_maps["dense"].get(chunk_id)
        lexical = branch_maps["lexical"].get(chunk_id)
        score = (Fraction(1, 60 + dense["rank"]) if dense else 0) + (Fraction(1, 60 + lexical["rank"]) if lexical else 0)
        expected.append((chunk_id, score))
    expected.sort(key=lambda pair: (-pair[1], pair[0]))
    assert search["candidate_count"] == len(all_ids)
    assert [r["chunk_id"] for r in search["results"]] == [pair[0] for pair in expected]
    for rank, (result, (_, score)) in enumerate(zip(search["results"], expected), 1):
        assert result["rank"] == rank and math.isclose(result["score"], score, rel_tol=1e-12)
        assert (result["document_id"], result["version_id"], result["chunk_set_id"]) in members
        for name in ("dense", "lexical"):
            hit = branch_maps[name].get(result["chunk_id"])
            assert result[f"{name}_rank"] == (hit["rank"] if hit else None)
            assert result[f"{name}_score"] == (hit["score"] if hit else None)
        chunk = exchange(client, f'/api/chunks/{result["chunk_id"]}')["chunk"]
        assert chunk["id"] == result["chunk_id"] and chunk["text"] == result["text"]
        assert chunk["document_version_id"] == result["version_id"] and chunk["section_path"] == result["section_path"]
    if expect_empty:
        assert search["scope_counts"]["eligible_chunks"] == 0
        assert not all_ids and search["usage"]["embedding_calls"] == search["usage"]["read_units"] == 0
        assert not {"embed", "retrieve_dense", "retrieve_lexical"} & {e["stage"] for e in search["events"]}
    return {"search_id": search["id"], "cached": search["cached"], "scope_counts": search["scope_counts"],
        "filters": filters, "candidate_count": search["candidate_count"], "result_count": len(search["results"]),
        "branch_counts": {name: len(branch_maps[name]) for name in branch_maps}, "usage": search["usage"],
        "canonical_text_scope_and_rrf_verified": True, "trace_id": search["trace_id"],
        "top_candidates": [{key: hit[key] for key in ("chunk_id", "rank", "dense_rank", "lexical_rank", "score", "section_path")}
            for hit in search["results"][:5]]}


def check_cloud(settings, records, snapshot_id):
    assert settings.langsmith_enabled, "Live acceptance requires the configured tracing connection."
    recorder = TraceRecorder(settings)
    checked = []
    try:
        # One bounded query avoids a separate child-run search for each root.
        # Do not immediately retry rate limits or repeat the underlying searches.
        identities = [identity for record in records for identity in
                      [record["trace_id"], *[event["id"] for event in record["events"]]]]
        assert len(identities) == len(set(identities)) <= 100
        runs = {str(run.id): run for run in recorder.client.list_runs(run_ids=identities, limit=len(identities))}
        assert set(runs) == set(identities), "Not all submitted trace records are visible yet."
        for record in records:
            assert record["trace_delivery_status"] == "submitted"
            root = runs[record["trace_id"]]
            assert root and root.end_time and not root.error
            expected = {event["id"]: event for event in record["events"]}
            children = [runs[identity] for identity in expected]
            for run in [root, *children]:
                assert run.end_time and not run.inputs and not run.outputs
                metadata = (run.extra or {}).get("metadata", {})
                assert metadata.get("snapshot_id") == snapshot_id and metadata.get("milestone") == "M06"
                encoded = run.model_dump_json()
                for secret in (settings.openai_api_key, settings.pinecone_api_key, settings.langsmith_api_key):
                    if secret and secret.get_secret_value():
                        assert secret.get_secret_value() not in encoded
                assert "HSD17B13" not in encoded and "FAKE_SECRET" not in encoded
                if run is not root:
                    event = expected[str(run.id)]
                    assert str(run.parent_run_id) == record["trace_id"] and run.name == event["stage"]
                    assert bool(run.error) == (event["status"] != "succeeded")
            checked.append({"trace_id": str(root.id), "child_count": len(children),
                "empty_inputs_outputs": True, "safe_metadata_checked": True})
    finally:
        recorder.close()
    return {"status": "passed", "query_batches": 1, "records_checked": len(runs), "traces": checked}


def live_check(dense_snapshot_id):
    settings = Settings()
    before = cached_vectors_and_ledger(settings)
    assert before["uncertain"] == 0
    with httpx.Client(base_url=BASE, headers={"Origin": BASE}, timeout=70, follow_redirects=False, trust_env=False) as client:
        options = exchange(client, "/api/hybrid/options")
        parent = next((s for s in options["dense_snapshots"] if s["id"] == dense_snapshot_id), None)
        assert parent and parent["status"] == "dense_ready" and parent["chunk_count"] == 46
        submitted = exchange(client, "/api/hybrid/snapshots", {"dense_snapshot_id": dense_snapshot_id}, expected=202)
        snapshot = submitted["snapshot"]
        deadline = time.monotonic() + 160
        while (snapshot["status"] == "indexing" or snapshot["status"] == "ready" and snapshot["trace_delivery_status"] == "pending") and time.monotonic() < deadline:
            time.sleep(1)
            snapshot = exchange(client, f'/api/hybrid/snapshots/{snapshot["id"]}')
        assert snapshot["status"] == "ready" and snapshot["chunk_count"] == 46
        assert snapshot["usage"]["embedding_calls"] == 0
        repeated = exchange(client, "/api/hybrid/snapshots", {"dense_snapshot_id": dense_snapshot_id}, expected=202)
        assert repeated["reused"] and repeated["snapshot"]["id"] == snapshot["id"]
        assert repeated["snapshot"]["usage"] == snapshot["usage"]
        cases = [
            ("exact_topic", QUESTIONS[0], FilterSpec(), False),
            ("paraphrase", QUESTIONS[1], FilterSpec(), False),
            ("year_full_text", QUESTIONS[0], FilterSpec(year_min=2021, year_max=2021, full_text_only=True), False),
            ("zero_scope", QUESTIONS[0], FilterSpec(year_min=2022, full_text_only=True), True),
        ]
        summaries, originals = {}, []
        for name, question, spec, empty in cases:
            filters = spec.model_dump()
            result = exchange(client, "/api/hybrid/search", {"snapshot_id": snapshot["id"], "question": question,
                "filters": filters, "parameters": PARAMETERS})
            summaries[name] = verify_result(client, result, snapshot, question, filters, expect_empty=empty)
            assert result["usage"]["embedding_calls"] == 0
            originals.append(result)
        cached = exchange(client, "/api/hybrid/search", {"snapshot_id": snapshot["id"], "question": QUESTIONS[0],
            "filters": FilterSpec().model_dump(), "parameters": PARAMETERS})
        assert cached["cached"] and cached["id"] == originals[0]["id"] and cached["results"] == originals[0]["results"]
        after = cached_vectors_and_ledger(settings)
        assert before == after, "The bounded read check must not create new embedding reservations."
        return {"dense_snapshot_id": dense_snapshot_id, "snapshot": snapshot, **summaries,
            "repeat_snapshot_reused": True, "repeat_query_cached": True,
            "embedding_ledger_before": before, "embedding_ledger_after": after, "new_embedding_calls": 0,
            "live_trace_readback": check_cloud(settings, [snapshot, *originals], snapshot["id"]),
            "human_relevance_assessment": "separate manual review required; not a benchmark or scientific conclusion"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--dense-snapshot", type=UUID)
    parser.add_argument("--output", type=Path, default=ROOT / ".local" / "m06-smoke.json")
    args = parser.parse_args()
    if args.live and args.dense_snapshot is None:
        parser.error("--live requires an explicit --dense-snapshot UUID")
    report = {"milestone": "M06", "checked_at": datetime.now(timezone.utc).isoformat(),
        "offline": offline_check(), "live_status": "not_run", "generation_calls": 0}
    if args.live:
        report["live"] = live_check(str(args.dense_snapshot))
        report["live_status"] = "passed"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"offline": "passed", "live_status": report["live_status"], "report": str(args.output)}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("M06 acceptance did not complete. No new passing report was written; inspect safe local status.") from None
