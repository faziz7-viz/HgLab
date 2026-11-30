"""The acceptance helper batches trace reads and never retries a rate limit."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest


def helper():
    path = Path(__file__).resolve().parents[3] / "scripts" / "m06_smoke.py"
    spec = importlib.util.spec_from_file_location("m06_smoke_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_trace_readback_uses_one_bounded_batch_for_all_roots_and_children(monkeypatch):
    module = helper()
    snapshot = str(uuid4())
    records, runs, calls, closed = [], [], [], []
    for _ in range(2):
        root_id, child_id = str(uuid4()), str(uuid4())
        records.append({"trace_id": root_id, "trace_delivery_status": "submitted",
                        "events": [{"id": child_id, "stage": "finalize", "status": "succeeded"}]})
        for identity, parent, name in [(root_id, None, "m06_hybrid_search"), (child_id, root_id, "finalize")]:
            data = {"id": identity, "parent_run_id": parent, "name": name, "end_time": "complete",
                    "error": None, "inputs": {}, "outputs": {},
                    "extra": {"metadata": {"snapshot_id": snapshot, "milestone": "M06"}}}
            runs.append(SimpleNamespace(**data, model_dump_json=lambda data=data: json.dumps(data)))
    def list_runs(**kwargs):
        calls.append(kwargs)
        return iter(reversed(runs))
    monkeypatch.setattr(module, "TraceRecorder", lambda _: SimpleNamespace(
        client=SimpleNamespace(list_runs=list_runs), close=lambda: closed.append(True)))
    settings = SimpleNamespace(langsmith_enabled=True, openai_api_key=None, pinecone_api_key=None, langsmith_api_key=None)
    result = module.check_cloud(settings, records, snapshot)
    assert result["status"] == "passed" and result["records_checked"] == 4
    assert len(calls) == 1 and calls[0]["limit"] == 4
    assert set(calls[0]["run_ids"]) == {str(run.id) for run in runs}
    assert closed == [True]


def test_trace_rate_limit_fails_without_retrying_or_claiming_success(monkeypatch):
    module = helper()
    calls, closed = [], []
    def limited(**kwargs):
        calls.append(kwargs)
        raise RuntimeError("illustrative rate limit")
    monkeypatch.setattr(module, "TraceRecorder", lambda _: SimpleNamespace(
        client=SimpleNamespace(list_runs=limited), close=lambda: closed.append(True)))
    settings = SimpleNamespace(langsmith_enabled=True)
    records = [{"trace_id": str(uuid4()), "trace_delivery_status": "submitted", "events": []}]
    with pytest.raises(RuntimeError, match="illustrative rate limit"):
        module.check_cloud(settings, records, str(uuid4()))
    assert len(calls) == 1 and closed == [True]
