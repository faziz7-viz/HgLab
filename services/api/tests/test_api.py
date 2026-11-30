from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.observability import FAKE_SECRET


class MemoryStore:
    def __init__(self):
        self.rows = {}
        self.available = True

    def ping(self):
        if not self.available:
            raise RuntimeError(FAKE_SECRET)

    def save(self, record):
        self.ping()
        self.rows[record.request_id] = record.model_copy(deep=True)

    def get(self, request_id):
        self.ping()
        return self.rows.get(request_id)

    def set_trace_delivery(self, request_id, status):
        self.ping()
        self.rows[request_id].trace_delivery_status = status


class StubTracer:
    def __init__(self, status="disabled"):
        self.status = status

    def record(self, record, diagnostics):
        return self.status


@pytest.fixture
def setup():
    config = Settings(_env_file=None, database_url="postgresql://u:p@127.0.0.1/test")
    store = MemoryStore()
    return TestClient(create_app(config, store, StubTracer())), store


@pytest.mark.parametrize("mode,http_status,status", [("success",201,"succeeded"),("failure",500,"failed")])
def test_both_outcomes_are_saved_and_inspectable(setup, mode, http_status, status, caplog):
    client, store = setup
    response = client.post("/api/v1/diagnostics", json={"mode":mode})
    assert response.status_code == http_status
    body = response.json()
    UUID(body["trace_id"])
    assert body["status"] == status
    assert body["trace_delivery_status"] == "disabled"
    saved = client.get(f'/api/v1/diagnostics/{body["request_id"]}')
    assert saved.json() == body
    assert len(store.rows) == 1
    assert FAKE_SECRET not in response.text + saved.text + caplog.text
    assert body["request_id"] in caplog.text


def test_database_outage_is_safe_and_health_is_independent(setup):
    client, store = setup
    store.available = False
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/ready").status_code == 503
    response = client.post("/api/v1/diagnostics", json={"mode":"success"})
    assert response.status_code == 503
    assert response.json()["code"] == "DATABASE_UNAVAILABLE"
    assert FAKE_SECRET not in response.text


def test_validation_never_echoes_untrusted_input(setup):
    client, store = setup
    for body in ({"mode":FAKE_SECRET}, {"mode":"success", "api_key":FAKE_SECRET}):
        response = client.post("/api/v1/diagnostics", json=body)
        assert response.status_code == 422
        assert FAKE_SECRET not in response.text
    malformed = client.post("/api/v1/diagnostics", content=FAKE_SECRET, headers={"Content-Type":"application/json"})
    assert malformed.status_code == 422 and FAKE_SECRET not in malformed.text
    assert not store.rows


def test_missing_record_returns_safe_404(setup):
    client, _ = setup
    assert client.get(f"/api/v1/diagnostics/{uuid4()}").status_code == 404


def test_cloud_outage_preserves_record():
    store = MemoryStore()
    config = Settings(_env_file=None, database_url="postgresql://u:p@127.0.0.1/test")
    client = TestClient(create_app(config, store, StubTracer("failed")))
    response = client.post("/api/v1/diagnostics", json={"mode":"success"})
    assert response.status_code == 201
    assert response.json()["trace_delivery_status"] == "failed"
    assert len(store.rows) == 1


def test_cloud_delivery_then_database_write_failure_remains_truthful(caplog):
    class FailingStatusStore(MemoryStore):
        def set_trace_delivery(self, request_id, status):
            raise RuntimeError(FAKE_SECRET)

    store = FailingStatusStore()
    config = Settings(_env_file=None, database_url="postgresql://u:p@127.0.0.1/test", langsmith_enabled=True, langsmith_api_key="test-placeholder")
    client = TestClient(create_app(config, store, StubTracer("submitted")))
    response = client.post("/api/v1/diagnostics", json={"mode":"success"})
    assert response.status_code == 503
    item = client.get(f'/api/v1/diagnostics/{response.json()["request_id"]}').json()
    assert item["trace_delivery_status"] == "pending"
    assert "trace_delivery_status=submitted" in caplog.text
    assert item["request_id"] in caplog.text
    assert FAKE_SECRET not in caplog.text + response.text
