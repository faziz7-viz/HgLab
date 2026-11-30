"""HTTP tests use a disposable workspace; all text is illustrative."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.ingestion.service import IngestionService
from app.main import create_app


@pytest.fixture
def api(tmp_path):
    settings = Settings(workspace_id=uuid4(), langsmith_enabled=False, artifact_dir=tmp_path)
    ingestion = IngestionService(settings)
    ingestion.store.initialize()
    with TestClient(create_app(settings, ingestion=ingestion)) as client:
        yield client, ingestion, settings
    with ingestion.store.connect() as connection:
        connection.execute("DELETE FROM ingestion_workspaces WHERE id=%s", (settings.workspace_id,))


def test_chunk_set_routes_exist_and_preserve_safe_errors(api):
    client, _, _ = api
    response = client.get(f"/api/v1/documents/{uuid4()}/chunk-sets", params={"version_id":str(uuid4())})
    assert response.status_code == 404
    assert response.json().get("code") == "NOT_FOUND"
    assert set(response.json()) == {"code", "message", "request_id", "retryable"}


@pytest.mark.parametrize("path", [
    "/api/v1/documents/not-a-uuid/chunk-sets?version_id=bad",
    "/api/v1/chunk-sets/00000000-0000-4000-8000-000000000001/chunks?limit=101",
    "/api/v1/chunk-sets/00000000-0000-4000-8000-000000000001/chunks?cursor=-1",
    "/api/v1/chunk-sets/00000000-0000-4000-8000-000000000001/chunks?cursor=1.5",
])
def test_chunk_query_bounds_have_safe_validation_errors(api, path):
    response = api[0].get(path)
    assert response.status_code == 422
    assert response.json()["code"] == "INVALID_REQUEST"


def test_chunk_build_rejects_origin_extra_fields_and_oversized_body(api):
    client, _, _ = api
    path = f"/api/v1/documents/{uuid4()}/chunk-sets"
    valid = {"version_id":str(uuid4()), "config":{"max_tokens":500,"overlap_tokens":75}}
    assert client.post(path,json=valid,headers={"Origin":"https://evil.example"}).status_code == 403
    for body in [dict(valid, secret="M04_FAKE_SECRET_DO_NOT_SEND"), dict(valid,config={"max_tokens":100,"overlap_tokens":100}), dict(valid,config={"max_tokens":True}), dict(valid,config={"max_tokens":"500"})]:
        response = client.post(path,json=body)
        assert response.status_code == 422
        assert "M04_FAKE_SECRET_DO_NOT_SEND" not in response.text
    assert client.post(path,content=b" "*9000,headers={"Content-Type":"application/json"}).status_code == 422


def test_build_list_inspect_and_reuse_through_http(api):
    from test_chunking_service import seed_source
    client, _, settings = api
    document,version,_,_=seed_source(settings)
    path=f"/api/v1/documents/{document}/chunk-sets"
    body={"version_id":str(version),"config":{"max_tokens":500,"overlap_tokens":75}}
    built=client.post(path,json=body)
    assert built.status_code==200
    saved=built.json()["chunk_set"]
    assert not built.json()["reused"] and saved["coverage"]=="full_text"
    assert client.post(path,json=body).json()=={"chunk_set":saved,"reused":True}
    assert client.get(path,params={"version_id":str(version)}).json()=={"items":[saved],"next_cursor":None}
    page=client.get(f"/api/v1/chunk-sets/{saved['id']}/chunks",params={"limit":2}).json()
    assert page["next_cursor"]=="2" and len(page["items"])==2
    assert "text" not in page["items"][0]
    detail=client.get(f"/api/v1/chunks/{page['items'][0]['id']}")
    assert detail.status_code==200
    assert detail.json()["source_excerpts"][0]["text"]==detail.json()["chunk"]["text"]
    assert client.get(f"/api/v1/documents/{document}").status_code==200


def test_unexpected_chunk_service_error_is_safe_and_retryable(api,monkeypatch):
    from app.chunking.service import ChunkingService
    client, _, _ = api
    def fail(*args):
        raise RuntimeError("M04_FAKE_SECRET_DO_NOT_SEND")
    monkeypatch.setattr(ChunkingService,"list_sets",fail)
    response=client.get(f"/api/v1/documents/{uuid4()}/chunk-sets",params={"version_id":str(uuid4())})
    assert response.status_code==503
    assert response.json()["code"]=="CHUNK_UNAVAILABLE" and response.json()["retryable"]
    assert "M04_FAKE_SECRET_DO_NOT_SEND" not in response.text


def test_chunk_build_stream_is_bounded_without_content_length(api):
    import asyncio
    import httpx
    client, _, _ = api
    async def request():
        async def body():
            for _ in range(10):
                yield b" "*1000
        transport=httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport,base_url="http://testserver") as connection:
            return await connection.post(f"/api/v1/documents/{uuid4()}/chunk-sets",content=body(),headers={"Content-Type":"application/json"})
    response=asyncio.run(request())
    assert response.status_code==422 and response.json()["code"]=="INVALID_REQUEST"


def test_invalid_stored_response_uses_safe_error_contract(api,monkeypatch):
    from app.chunking.service import ChunkingService
    client, _, _ = api
    monkeypatch.setattr(ChunkingService,"list_sets",lambda *args:{"items":[{"private":"M04_FAKE_SECRET_DO_NOT_SEND"}],"next_cursor":None})
    response=client.get(f"/api/v1/documents/{uuid4()}/chunk-sets",params={"version_id":str(uuid4())})
    assert response.status_code==503
    assert response.json()["code"]=="CHUNK_UNAVAILABLE"
    assert "M04_FAKE_SECRET_DO_NOT_SEND" not in response.text
