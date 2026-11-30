"""Import the licensed first paper through the running local web/API/worker.

Adds immutable full-text and derived abstract versions; writes only sanitized
IDs/check results to .local/m03-smoke.json. Never calls a generation model.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
from uuid import uuid4

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
from app.config import Settings
from app.ingestion.artifacts import ArtifactStore
from app.ingestion.catalog import first_source
from app.observability import TraceRecorder

BASE = "http://127.0.0.1:3000"


def exchange(path, body=None):
    response = requests.request("GET" if body is None else "POST", BASE + path,
        json=body, headers={"Origin": BASE, "Idempotency-Key": str(uuid4())}, timeout=20)
    assert response.status_code in (200, 202), f"Local endpoint returned {response.status_code}"
    return response.json()


def finish(accepted):
    for _ in range(60):
        job = exchange("/api/jobs/" + accepted["job_id"])
        if job["status"] not in ("received", "running") and job["trace_delivery_status"] != "pending":
            return job
        time.sleep(1)
    raise AssertionError("Worker did not finish within the verification window")


def check_cloud(job, settings):
    recorder = TraceRecorder(settings)
    try:
        assert job["trace_delivery_status"] == "submitted", "Live trace was not submitted"
        root = recorder.client.read_run(job["trace_id"], load_child_runs=True)
        assert root.end_time and not root.error and str(root.id) == job["trace_id"]
        children = root.child_runs or []
        assert {child.name for child in children} == {"m03_validate", "m03_acquire", "m03_parse", "m03_publish"}
        for run in [root, *children]:
            assert run.end_time and not run.inputs and not run.outputs
            assert (run.extra or {}).get("metadata", {}).get("job_id") == job["id"]
            encoded = run.model_dump_json()
            assert settings.langsmith_api_key.get_secret_value() not in encoded
            assert "M03_FAKE_SECRET" not in encoded and "HSD17B13" not in encoded
            if run is not root:
                assert str(run.parent_run_id) == job["trace_id"] and not run.error
        return {"status": "passed", "root_id": job["trace_id"], "child_count": len(children), "url": recorder.client.get_run_url(run=root), "empty_inputs_outputs": True}
    finally:
        recorder.close()


def main():
    settings = Settings()
    first = finish(exchange("/api/documents", {"kind": "preset", "preset_id": "hsd17b13-first"}))
    assert first["status"] == "succeeded"
    repeated = finish(exchange("/api/documents", {"kind": "preset", "preset_id": "hsd17b13-first"}))
    assert repeated["id"] == first["id"] and repeated["version_id"] == first["version_id"]
    repeat_body = first_source().model_dump(mode="json", exclude_none=True)
    repeat_body["rights"]["statement"] += " Repeat-import verification of the same public artifact."
    duplicate = finish(exchange("/api/documents", repeat_body))
    assert duplicate["duplicate"] and duplicate["document_id"] == first["document_id"] and duplicate["version_id"] == first["version_id"]
    detail = exchange("/api/documents/" + first["document_id"])
    version = next(v for v in detail["versions"] if v["id"] == first["version_id"])
    assert version["access_level"] == "full_text" and version["rights_status"] == "recorded"
    assert version["content_hash"] == "b0681cc25ea9ba5af032801ad0cedd14b96a584624a849508f6095ced39b5b42"
    spans = exchange(f'/api/documents/{first["document_id"]}/spans?version_id={first["version_id"]}&limit=100')["items"]
    raw = ArtifactStore(settings.artifact_dir).read(version["parsed_artifact_hash"]).decode()
    assert spans and all(raw[s["char_start"]:s["char_end"]] == s["raw_text"] for s in spans)
    for span in spans:
        assert hashlib.sha256(span["normalized_text"].encode()).hexdigest() == span["normalized_text_hash"]
    abstract = first_source().model_dump(mode="json", exclude_none=True)
    abstract.update(kind="abstract", abstract_text="\n\n".join(s["raw_text"] for s in spans if s["kind"] == "abstract"))
    assert abstract["abstract_text"]
    abstract["rights"]["statement"] += " Abstract-only derivative extracted from this licensed XML; formatting normalized by the M03 parser."
    abstract_job = finish(exchange("/api/documents", abstract))
    assert abstract_job["status"] == "succeeded" and abstract_job["document_id"] == first["document_id"]
    detail = exchange("/api/documents/" + first["document_id"])
    assert detail["document"]["latest_version_id"] == first["version_id"]
    assert next(v for v in detail["versions"] if v["id"] == abstract_job["version_id"])["access_level"] == "abstract_only"
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "status": "passed", "first_job": first, "repeat_request_same_job": repeated["id"], "duplicate_job": duplicate, "abstract_job": abstract_job, "document_id": first["document_id"], "full_text_version": first["version_id"], "content_hash": version["content_hash"], "span_count": len(spans), "exact_offsets_and_normalized_hashes": "passed", "full_text_retained_as_current": True, "live_trace": check_cloud(first, settings)}
    destination = ROOT / ".local" / "m03-smoke.json"
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "document_id", "span_count", "live_trace")}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"M03 verification did not pass ({type(error).__name__}); raw provider details suppressed.")
        sys.exit(1)
