import json
from datetime import datetime, timezone
from uuid import uuid4

from app.config import Settings
from app.contracts import DiagnosticRecord
from app.observability import FAKE_SECRET, TraceRecorder


class CapturingClient:
    def __init__(self, fail_at=None):
        self.calls = []
        self.fail_at = fail_at

    def create_run(self, **kwargs):
        self.calls.append(("create", kwargs))
        if self.fail_at == "create":
            raise RuntimeError(FAKE_SECRET)

    def update_run(self, **kwargs):
        self.calls.append(("update", kwargs))
        if self.fail_at == "update":
            raise RuntimeError(FAKE_SECRET)


def settings(enabled):
    return Settings(_env_file=None, database_url="postgresql://x:y@127.0.0.1:55432/test", langsmith_enabled=enabled, langsmith_api_key="test-placeholder")


def record(failed=False):
    return DiagnosticRecord(request_id=uuid4(), trace_id=uuid4(), status="failed" if failed else "succeeded", created_at=datetime.now(timezone.utc), trace_delivery_status="disabled", code="CONTROLLED_FAILURE" if failed else None, message="Controlled test failure." if failed else "Request saved.")


def test_disabled_tracing_never_contacts_client():
    client = CapturingClient()
    assert TraceRecorder(settings(False), client).record(record(), {"secret": FAKE_SECRET}) == "disabled"
    assert client.calls == []


def test_failure_trace_has_ids_completion_and_no_nested_secrets():
    client = CapturingClient()
    item = record(True)
    result = TraceRecorder(settings(True), client).record(item, {"nested": [{"provider_error": FAKE_SECRET, FAKE_SECRET: "value"}]})
    assert result == "submitted"
    assert [kind for kind, _ in client.calls] == ["create", "update"]
    payload = json.dumps(client.calls, default=str)
    assert FAKE_SECRET not in payload
    assert "provider_error" not in payload
    assert str(item.request_id) in payload and str(item.trace_id) in payload
    assert client.calls[1][1]["error"] == "CONTROLLED_FAILURE"
    assert client.calls[1][1]["end_time"] is not None


def test_success_trace_is_completed_without_error():
    client = CapturingClient()
    assert TraceRecorder(settings(True), client).record(record(), {}) == "submitted"
    assert client.calls[1][1].get("error") is None


def test_root_trace_order_and_identity_are_present_on_create_and_update():
    client = CapturingClient()
    item = record()
    assert TraceRecorder(settings(True), client).record(item, {}) == "submitted"
    expected_order = item.created_at.strftime("%Y%m%dT%H%M%S%fZ") + str(item.trace_id)
    for _, payload in client.calls:
        assert payload["trace_id"] == item.trace_id
        assert payload["dotted_order"] == expected_order


def test_create_and_update_outages_are_safe(caplog):
    for stage in ("create", "update"):
        client = CapturingClient(stage)
        assert TraceRecorder(settings(True), client).record(record(), {}) == "failed"
    assert FAKE_SECRET not in caplog.text


def test_real_sdk_wire_payload_excludes_secrets_and_environment(monkeypatch):
    import requests
    calls = []

    def capture(self, method, url, **kwargs):
        calls.append((method, url, kwargs.get("data"), kwargs.get("json")))
        response = requests.Response()
        response.status_code = 200
        response._content = b"{}"
        response.url = url
        return response

    monkeypatch.setattr(requests.Session, "request", capture)
    monkeypatch.setenv("LANGCHAIN_METADATA", json.dumps({"private": FAKE_SECRET}))
    tracer = TraceRecorder(settings(True))
    try:
        assert tracer.record(record(True), {"nested": {FAKE_SECRET: [FAKE_SECRET]}}) == "submitted"
    finally:
        tracer.close()
    wire = repr(calls)
    assert FAKE_SECRET not in wire
    assert "CONTROLLED_FAILURE" in wire
    assert [method for method, *_ in calls] == ["POST", "PATCH"]


def test_import_trace_keeps_stage_links_but_omits_source_text_and_errors():
    client=CapturingClient()
    now=datetime.now(timezone.utc).isoformat()
    job={"id":str(uuid4()),"trace_id":str(uuid4()),"status":"succeeded","attempt":1,
         "raw_source":FAKE_SECRET,"events":[{"id":str(uuid4()),"stage":"parse","status":"succeeded","started_at":now,"ended_at":now,"error_code":None,"nested":{"secret":FAKE_SECRET}}]}
    assert TraceRecorder(settings(True),client).record_import(job)=="submitted"
    created=[call for method,call in client.calls if method=="create"]
    assert len(created)==2 and created[1]["parent_run_id"]==created[0]["id"]
    assert all(call["trace_id"]==created[0]["id"] for call in created)
    assert job["id"] in json.dumps(client.calls,default=str)
    assert FAKE_SECRET not in json.dumps(client.calls,default=str)
