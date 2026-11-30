"""Hybrid traces carry ranks and bounded settings, never research content."""
import json
from uuid import uuid4

import pytest

from app.observability import FAKE_SECRET, TraceRecorder
from test_dense_observability import dense_record
from test_observability import CapturingClient, settings


def hybrid_record():
    record = dense_record()
    record.update(
        filter_hash="b" * 64,
        parameters={"dense_top_k": 40, "lexical_top_k": 40, "fused_top_k": 80, "rrf_k": 60},
        dense_ranks=[1, None],
        lexical_ranks=[2, 1],
        filters={"ancestries": [FAKE_SECRET]},
    )
    record["events"][0].update(stage="fuse", counts={"dense_candidates": 1, "lexical_candidates": 2, "fused_candidates": 2, "private": FAKE_SECRET})
    return record


def test_hybrid_trace_preserves_branch_ranks_without_raw_filter_values():
    record, client = hybrid_record(), CapturingClient()
    assert TraceRecorder(settings(True), client).record_hybrid(record) == "submitted"
    created = [call for kind, call in client.calls if kind == "create"]
    assert created[0]["name"] == "m06_hybrid_search"
    metadata = created[0]["extra"]["metadata"]
    assert metadata["milestone"] == "M06"
    assert metadata["dense_ranks"] == [1, None]
    assert metadata["lexical_ranks"] == [2, 1]
    assert metadata["rrf_k"] == 60 and metadata["fused_top_k"] == 80
    assert metadata["filter_hash"] == "b" * 64
    assert created[1]["name"] == "fuse"
    assert created[1]["parent_run_id"] == created[0]["id"]
    assert created[1]["extra"]["metadata"]["fused_candidates"] == 2
    assert FAKE_SECRET not in json.dumps(client.calls, default=str)
    assert all(call["inputs"] == {} for call in created)
    assert all(call["outputs"] == {} for kind, call in client.calls if kind == "update")


def test_hybrid_ready_index_is_success_and_supports_80_fused_candidates():
    record, client = hybrid_record(), CapturingClient()
    record.update(operation="index", status="ready")
    for key in ("filter_hash", "parameters", "dense_ranks", "lexical_ranks", "candidate_ids", "candidate_ranks"):
        record.pop(key, None)
    record["events"][0]["stage"] = "reconcile_lexical"
    assert TraceRecorder(settings(True), client).record_hybrid(record) == "submitted"
    assert client.calls[-1][1]["error"] is None
    record = hybrid_record()
    record.update(candidate_count=80, candidate_ids=[str(uuid4()) for _ in range(80)], candidate_ranks=list(range(1, 81)),
                  dense_ranks=list(range(1, 41)) + [None] * 40, lexical_ranks=[None] * 40 + list(range(1, 41)))
    assert TraceRecorder(settings(True), CapturingClient()).record_hybrid(record) == "submitted"


@pytest.mark.parametrize("field,value", [
    ("filter_hash", FAKE_SECRET),
    ("parameters", {"dense_top_k": True, "lexical_top_k": 40, "fused_top_k": 80, "rrf_k": 60}),
    ("parameters", {"dense_top_k": 41, "lexical_top_k": 40, "fused_top_k": 80, "rrf_k": 60}),
    ("dense_ranks", [1, FAKE_SECRET]),
    ("lexical_ranks", [1]),
    ("lexical_ranks", [0, 1]),
])
def test_invalid_hybrid_diagnostics_are_rejected_before_any_cloud_call(field, value):
    record, client = hybrid_record(), CapturingClient()
    record[field] = value
    assert TraceRecorder(settings(True), client).record_hybrid(record) == "failed"
    assert client.calls == []


def test_hybrid_disabled_and_failures_remain_safe(caplog):
    record, client = hybrid_record(), CapturingClient()
    assert TraceRecorder(settings(False), client).record_hybrid(record) == "disabled"
    assert client.calls == []
    record.update(status="failed", error_code=FAKE_SECRET)
    record["events"][0]["status"] = "failed"
    assert TraceRecorder(settings(True), client).record_hybrid(record) == "submitted"
    assert client.calls[-1][1]["error"] == "HYBRID_STAGE_INCOMPLETE"
    assert client.calls[-2][1]["error"] == "HYBRID_STAGE_INCOMPLETE"
    for failure in ("create", "update"):
        assert TraceRecorder(settings(True), CapturingClient(failure)).record_hybrid(record) == "failed"
    assert FAKE_SECRET not in caplog.text


def test_real_sdk_hybrid_wire_discards_environment_injected_metadata(monkeypatch):
    import requests
    calls = []

    def capture(self, method, url, **kwargs):
        calls.append((method, kwargs.get("data"), kwargs.get("json")))
        response = requests.Response()
        response.status_code, response._content, response.url = 200, b"{}", url
        return response

    monkeypatch.setattr(requests.Session, "request", capture)
    monkeypatch.setenv("LANGCHAIN_METADATA", json.dumps({"filter_hash": FAKE_SECRET, "dense_ranks": [FAKE_SECRET], "private": FAKE_SECRET}))
    recorder = TraceRecorder(settings(True))
    try:
        assert recorder.record_hybrid(hybrid_record()) == "submitted"
    finally:
        recorder.close()
    assert FAKE_SECRET not in repr(calls)
    assert "m06_hybrid_search" in repr(calls) and "rrf_k" in repr(calls)
    assert [method for method, *_ in calls] == ["POST", "POST", "PATCH", "PATCH"]
