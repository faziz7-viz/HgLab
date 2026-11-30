"""M05 local boundary and opt-in real dense retrieval acceptance check.

Default: reject a wrong-dimension vector with a transport that forbids network.
--live --chunk-set UUID: explicitly prepare that real saved set and run two fixed
learning questions through the local web proxy. Never prints keys/provider bodies.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
from app.retrieval.providers import CONFIG, PineconeIndex, RetrievalError
from app.config import Settings
from app.observability import TraceRecorder

BASE = "http://127.0.0.1:3000"
QUESTIONS = (
    "HSD17B13 rs72613567 and severity of liver fibrosis in non-alcoholic fatty liver disease",
    "How is the HSD17B13 gene variant related to liver scarring in people with fatty liver disease?",
)


def mismatch_check():
    calls = []
    def forbidden(request):
        calls.append(request.url.path)
        raise AssertionError("Invalid vector reached transport")
    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        provider = PineconeIndex(SimpleNamespace(pinecone_api_key="placeholder",pinecone_index_name="illustrative"), client=client)
        try:
            provider.upsert("illustrative-local-only", [{"id":str(uuid4()),"values":[0.1]*1535,"metadata":{}}])
        except RetrievalError as error:
            assert error.code in {"vector_invalid", "VECTOR_INVALID"}
        else:
            raise AssertionError("Wrong-dimensional vector was accepted")
    assert not calls
    return {"dimensions_submitted":1535,"required_dimensions":1536,"rejected":True,"transport_calls":0,"provider_calls":0}


def exchange(client, path, body=None, *, expected=200):
    response = client.request("GET" if body is None else "POST", path, json=body,
        headers={"Idempotency-Key":str(uuid4())} if body is not None else {})
    if response.status_code != expected:
        raise RuntimeError(f"Local endpoint returned HTTP {response.status_code}; inspect the safe status in the app.")
    return response.json()


def verify_results(client, search, snapshot):
    assert search["snapshot_id"] == snapshot["id"]
    assert search["configuration_hash"] == snapshot["configuration_hash"]
    assert 0 < len(search["results"]) <= 40, "Live acceptance expects at least one real passage"
    members = {(m["document_id"], m["version_id"], m["chunk_set_id"]) for m in snapshot["members"]}
    ids = []
    for rank, result in enumerate(search["results"], 1):
        assert result["rank"] == rank
        assert (result["document_id"],result["version_id"],result["chunk_set_id"]) in members
        assert math.isfinite(result["score"]) and -1.00001 <= result["score"] <= 1.00001
        chunk = exchange(client, f'/api/chunks/{result["chunk_id"]}')["chunk"]
        assert chunk["id"] == result["chunk_id"] and chunk["text"] == result["text"]
        assert chunk["document_version_id"] == result["version_id"]
        assert chunk["section_path"] == result["section_path"]
        ids.append(result["chunk_id"])
    assert len(ids) == len(set(ids))
    return {"search_id":search["id"],"result_count":len(ids),"canonical_text_and_scope_verified":True,
        "cached":search["cached"],"rejected_count":search["rejected_count"],"warnings":search["warnings"],
        "usage":search["usage"],"trace_id":search["trace_id"],"trace_delivery_status":search["trace_delivery_status"],
        "stages":search["events"],"top_candidates":[{"chunk_id":r["chunk_id"],"rank":r["rank"],"score":r["score"],
            "section_path":r["section_path"],"text_hash":sha256(r["text"].encode()).hexdigest()} for r in search["results"][:5]]}


def check_cloud(records, snapshot_id):
    settings = Settings()
    assert settings.langsmith_enabled, "Live M05 verification requires the existing tracing connection"
    recorder = TraceRecorder(settings)
    checked = []
    try:
        for record in records:
            assert record["trace_delivery_status"] == "submitted", "Trace delivery is not submitted"
            root = None
            for attempt in range(3):
                try:
                    root = recorder.client.read_run(record["trace_id"], load_child_runs=True)
                    if root.end_time and len(root.child_runs or []) == len(record["events"]):
                        break
                except Exception:
                    if attempt == 2:
                        raise
                time.sleep(0.5)
            assert root and root.end_time and not root.error and str(root.id) == record["trace_id"]
            children = root.child_runs or []
            expected = {event["id"]:event for event in record["events"]}
            assert {str(child.id) for child in children} == set(expected)
            for run in [root, *children]:
                assert run.end_time and not run.inputs and not run.outputs
                metadata = (run.extra or {}).get("metadata", {})
                assert metadata.get("snapshot_id") == snapshot_id
                assert metadata.get("model") == "text-embedding-3-small" and metadata.get("dimensions") == 1536
                encoded = run.model_dump_json()
                for secret in (settings.openai_api_key, settings.pinecone_api_key, settings.langsmith_api_key):
                    if secret and secret.get_secret_value():
                        assert secret.get_secret_value() not in encoded
                assert "HSD17B13" not in encoded and "FAKE_SECRET" not in encoded
                if run is not root:
                    event = expected[str(run.id)]
                    assert str(run.parent_run_id) == record["trace_id"] and run.name == event["stage"]
                    assert bool(run.error) == (event["status"] != "succeeded")
            checked.append({"trace_id":str(root.id),"child_count":len(children),"url":recorder.client.get_run_url(run=root),
                "empty_inputs_outputs":True,"safe_metadata_checked":True})
    finally:
        recorder.close()
    return {"status":"passed","traces":checked}


def live_check(chunk_set_id):
    with httpx.Client(base_url=BASE, headers={"Origin":BASE}, timeout=60, follow_redirects=False, trust_env=False) as client:
        options = exchange(client, "/api/dense/options")
        assert all(options["configured"].values()), "Configure the existing provider accounts locally first"
        assert options["config"] == CONFIG
        selected = next((item for item in options["chunk_sets"] if item["chunk_set_id"] == chunk_set_id), None)
        assert selected, "Choose an eligible saved chunk set displayed in the app"
        submitted = exchange(client, "/api/corpus-snapshots", {"chunk_set_ids":[chunk_set_id]}, expected=202)
        snapshot = submitted["snapshot"]
        deadline = time.monotonic() + 240
        # Dense readiness is published before trace delivery finishes. Wait for
        # the durable delivery outcome too, rather than retaining a stale
        # pending snapshot while later query traces complete.
        while (snapshot["status"] == "indexing" or snapshot["status"] == "dense_ready" and snapshot["trace_delivery_status"] == "pending") and time.monotonic() < deadline:
            time.sleep(1)
            snapshot = exchange(client, f'/api/corpus-snapshots/{snapshot["id"]}')
        assert snapshot["status"] == "dense_ready", "Indexing is not dense_ready; inspect worker and safe stage status"
        assert snapshot["config"] == CONFIG
        repeated = exchange(client, "/api/corpus-snapshots", {"chunk_set_ids":[chunk_set_id]}, expected=202)
        assert repeated["reused"] and repeated["snapshot"]["id"] == snapshot["id"]
        assert repeated["snapshot"]["usage"] == snapshot["usage"], "Snapshot reuse unexpectedly changed usage"
        checks = []
        originals = []
        for question in QUESTIONS:
            search = exchange(client, "/api/dense/search", {"snapshot_id":snapshot["id"],"question":question})
            checks.append(verify_results(client, search, snapshot))
            originals.append(search)
        cached = exchange(client, "/api/dense/search", {"snapshot_id":snapshot["id"],"question":QUESTIONS[0]})
        assert cached["cached"] and cached["results"] == originals[0]["results"]
        cached_check = verify_results(client, cached, snapshot)
        return {"snapshot":snapshot,"source_option":selected,"initial_snapshot_reused":submitted["reused"],
            "repeat_snapshot_reused":True,"repeat_snapshot_usage_unchanged":True,
            "exact_topic":checks[0],"paraphrase":checks[1],"repeat_query":cached_check,
            "live_trace_readback":check_cloud([snapshot,*originals],snapshot["id"]),
            "human_relevance_assessment":"pending; similarity and exact-source checks are not scientific support"}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--chunk-set",type=UUID)
    parser.add_argument("--output",type=Path,default=ROOT/".local"/"m05-smoke.json")
    args=parser.parse_args()
    if args.live and args.chunk_set is None:
        parser.error("--live requires an explicit --chunk-set UUID")
    report={"milestone":"M05","checked_at":datetime.now(timezone.utc).isoformat(),"dimension_mismatch":mismatch_check(),
        "live_status":"not_run","generation_calls":0}
    if args.live:
        report["live"]=live_check(str(args.chunk_set))
        report["live_status"]="passed"
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps({"dimension_mismatch":"passed","live_status":report["live_status"],"report":str(args.output)},indent=2))


if __name__=="__main__":
    try:
        main()
    except Exception:
        raise SystemExit("M05 acceptance check did not complete. No passing live result is recorded; inspect the app's safe status and local configuration.") from None
