import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.ingestion.service import IngestionService


@pytest.fixture
def api(tmp_path):
    settings=Settings(workspace_id=uuid4(),langsmith_enabled=False,artifact_dir=tmp_path)
    service=IngestionService(settings); service.store.initialize()
    with TestClient(create_app(settings,ingestion=service)) as client:
        yield client,service
    with service.store.connect() as connection:
        connection.execute("DELETE FROM ingestion_workspaces WHERE id=%s",(settings.workspace_id,))


def test_import_returns_durable_202_and_scoped_job(api):
    client,service=api
    key=str(uuid4()); data={"kind":"identifier","metadata":{"doi":"10.1234/source"}}
    result=client.post('/api/v1/documents',json=data,headers={'Idempotency-Key':key})
    assert result.status_code==202
    job=client.get(result.json()['status_url'])
    assert job.status_code==200 and job.json()['id']==result.json()['job_id']
    assert 'payload' not in job.json() and 'checkpoint' not in job.json()
    duplicate=client.post('/api/v1/documents',json=data,headers={'Idempotency-Key':key})
    assert duplicate.json()['job_id']==result.json()['job_id']
    conflict=client.post('/api/v1/documents',json={"kind":"identifier","metadata":{"doi":"10.1234/other"}},headers={'Idempotency-Key':key})
    assert conflict.status_code==409


def test_origin_validation_and_safe_input_errors(api):
    client,service=api
    headers={'Idempotency-Key':str(uuid4()),'Origin':'https://evil.example'}
    assert client.post('/api/v1/documents',json={'kind':'preset','preset_id':'hsd17b13-first'},headers=headers).status_code==403
    marker='M03_FAKE_SECRET_DO_NOT_SEND'
    result=client.post('/api/v1/documents',json={'kind':'identifier','metadata':{'doi':marker}},headers={'Idempotency-Key':str(uuid4())})
    assert result.status_code==422 and marker not in result.text
    assert client.post('/api/v1/documents',json={'kind':'identifier','metadata':{'doi':'10.1234/a'}}).status_code==422
    assert not service.store.list_documents()['items']


def test_upload_stream_limit_and_unsupported_content(api):
    client,service=api
    headers={'Idempotency-Key':str(uuid4()),'Content-Length':str(30*1024*1024),'Content-Type':'application/pdf'}
    assert client.post('/api/v1/documents',content=b'x',headers=headers).status_code==413
    data={'kind':'upload','source_url':'https://www.ebi.ac.uk/public.pdf','public_confirmed':True,'rights':{'reuse_permitted':True,'license_label':'CC-BY-4.0','evidence_url':'https://www.ebi.ac.uk/public.pdf'}}
    result=client.post('/api/v1/documents',data={'metadata':json.dumps(data)},files={'file':('paper.pdf',b'not a PDF','application/pdf')},headers={'Idempotency-Key':str(uuid4())})
    assert result.status_code==415


def test_list_pagination_and_missing_records_are_explicit(api):
    client,service=api
    for i in range(3):
        response=client.post('/api/v1/documents',json={'kind':'identifier','metadata':{'doi':f'10.1234/{i}'}},headers={'Idempotency-Key':str(uuid4())})
        assert response.status_code==202
    first=client.get('/api/v1/documents?limit=2').json()
    second=client.get('/api/v1/documents',params={'limit':2,'cursor':first['next_cursor']}).json()
    assert len(first['items'])==2 and len(second['items'])==1
    assert not ({x['id'] for x in first['items']} & {x['id'] for x in second['items']})
    assert client.get('/api/v1/documents?limit=101').status_code==422
    assert client.get(f'/api/v1/documents/{uuid4()}').status_code==404
    assert client.get(f'/api/v1/sources/spans/{uuid4()}').status_code==404
    assert client.post(f'/api/v1/jobs/{uuid4()}/retry').status_code==404


def test_openapi_import_request_references_resolve_from_the_document_root(api):
    client,_=api
    document=client.get('/openapi.json').json()
    request=document['paths']['/api/v1/documents']['post']['requestBody']['content']
    assert {'application/json','multipart/form-data'}<=set(request)
    def inspect(value):
        if isinstance(value,dict):
            if '$ref' in value:
                reference=value['$ref']
                assert reference.startswith('#/'),reference
                target=document
                for part in reference[2:].split('/'):
                    token=part.replace('~1','/').replace('~0','~')
                    assert token in target,f'Unresolved OpenAPI reference: {reference}'
                    target=target[token]
            for item in value.values(): inspect(item)
        elif isinstance(value,list):
            for item in value: inspect(item)
    inspect(document)


def test_malformed_multipart_uses_the_safe_error_contract(api):
    client,service=api
    result=client.post('/api/v1/documents',content=b'not a multipart request',headers={
        'Idempotency-Key':str(uuid4()),'Content-Type':'multipart/form-data'})
    assert result.status_code==422
    payload=result.json()
    assert set(payload)=={'code','message','request_id','retryable'}
    assert payload['code']=='INVALID_REQUEST' and not payload['retryable']
    assert not service.store.list_documents()['items']


def test_retry_body_timeout_is_a_safe_invalid_request(api,monkeypatch):
    import asyncio
    import httpx
    import app.ingestion.routes as routes
    client,_=api
    original_timeout=asyncio.timeout
    monkeypatch.setattr(routes.asyncio,'timeout',lambda seconds:original_timeout(0.001))
    async def request():
        async def body():
            await asyncio.sleep(0.02)
            yield b'M03_FAKE_SECRET_DO_NOT_SEND'
        transport=httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport,base_url='http://testserver') as connection:
            return await connection.post(f'/api/v1/jobs/{uuid4()}/retry',content=body())
    response=asyncio.run(request())
    assert response.status_code==422
    assert response.json()['code']=='INVALID_REQUEST'
    assert set(response.json())=={'code','message','request_id','retryable'}
    assert 'M03_FAKE_SECRET_DO_NOT_SEND' not in response.text


def test_correction_appends_one_revision_preserves_version_and_replays_original_receipt(api):
    from concurrent.futures import ThreadPoolExecutor
    from test_chunking_service import seed_source
    client, service = api
    doc, _, _, _ = seed_source(service.settings)
    url = f"/api/v1/documents/{doc}"
    original = client.get(url).json()
    current = original["document"]
    metadata = {**current["metadata"], "study_types":["Illustrative design"], "human_status":"human"}
    request = {"expected_metadata_revision_id":current["metadata_revision_id"], "reason":"Checked fixture", "metadata":metadata}
    headers = {"Idempotency-Key":str(uuid4())}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.patch(url, json=request, headers=headers), range(2)))
    assert all(r.status_code == 200 for r in results)
    receipt = results[0].json()
    assert receipt == results[1].json()
    assert receipt["previous_metadata_revision_id"] == current["metadata_revision_id"]
    assert receipt["metadata_revision_id"] != current["metadata_revision_id"]
    assert client.get(url).json()["versions"] == original["versions"]
    assert client.get(url).json()["document"]["metadata"] == metadata
    different = {**request, "reason":"Different note"}
    assert client.patch(url, json=different, headers=headers).json()["code"] == "IDEMPOTENCY_CONFLICT"
    assert client.patch(url, json=request, headers={"Idempotency-Key":str(uuid4())}).json()["code"] == "METADATA_REVISION_CONFLICT"
    next_request = {**request,"expected_metadata_revision_id":receipt["metadata_revision_id"]}
    def change_title(title):
        return client.patch(url, json={**next_request, "metadata":{**metadata,"title":title}},
                            headers={"Idempotency-Key":str(uuid4())}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(change_title, ["First","Second"])) == [200,409]
    assert client.patch(url, json=request, headers=headers).json() == receipt
    with service.store.connect() as c:
        revisions = c.execute("SELECT revision,provenance FROM document_metadata_revisions WHERE document_id=%s ORDER BY revision",(doc,)).fetchall()
    assert [r["revision"] for r in revisions] == [1,2,3]
    assert revisions[1]["provenance"]["reason"] == "Checked fixture"
    assert revisions[1]["provenance"]["previous_metadata_revision_id"] == current["metadata_revision_id"]


def test_correction_requires_available_scoped_document_and_complete_publication_check(api):
    from test_chunking_service import seed_source
    client, service = api
    doc, _, _, _ = seed_source(service.settings)
    url = f"/api/v1/documents/{doc}"
    data = client.get(url).json()["document"]
    metadata = {**data["metadata"], "publication_status":"retraction_notice"}
    req = {"metadata":metadata, "expected_metadata_revision_id":data["metadata_revision_id"], "reason":"Checked fixture"}
    def patch(body, path=url):
        return client.patch(path, json=body, headers={"Idempotency-Key":str(uuid4())})
    assert patch(req).status_code == 422
    assert patch({**req, "metadata":data["metadata"]}).status_code == 422
    checked = {**req, "metadata":{**metadata,"status_checked_at":"2026-01-02T09:00:00Z","status_check_note":"Observed linked notice."}}
    assert patch(checked, f"/api/v1/documents/{uuid4()}").status_code == 404
    assert patch(checked).status_code == 200


def test_correction_checks_identifier_collision_foreign_scope_and_removal_on_replay(api):
    from app.ingestion.contracts import IngestionError, MetadataCorrection
    from app.ingestion.store import IngestionStore
    from test_chunking_service import seed_source
    client, service = api
    doc, _, _, _ = seed_source(service.settings)
    seed_source(service.settings, metadata_changes={"pmid":"98765"})
    url = f"/api/v1/documents/{doc}"
    current = client.get(url).json()["document"]
    body = {"expected_metadata_revision_id":current["metadata_revision_id"], "reason":"Checked citation",
            "metadata":{**current["metadata"], "pmid":"98765"}}
    headers = {"Idempotency-Key":str(uuid4())}
    collision = client.patch(url, json=body, headers=headers)
    assert collision.status_code == 409 and collision.json()["code"] == "METADATA_IDENTITY_CONFLICT"
    assert client.get(url).json()["document"]["metadata_revision_id"] == current["metadata_revision_id"]
    body["metadata"]["pmid"] = "12345"
    foreign = IngestionStore(service.settings.model_copy(update={"workspace_id":uuid4()}))
    with pytest.raises(IngestionError, match="NOT_FOUND"):
        foreign.correct_metadata(doc, MetadataCorrection.model_validate(body), uuid4())
    assert client.patch(url, json=body, headers=headers).status_code == 200
    with service.store.connect() as c:
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(service.settings.workspace_id, doc))
    replay = client.patch(url, json=body, headers=headers)
    assert replay.status_code == 404 and replay.json()["code"] == "NOT_FOUND"


def test_library_filters_current_metadata_before_cursor_pagination(api):
    from test_chunking_service import seed_source
    from app.ingestion.contracts import CurrentMetadata, MetadataCorrection
    client, service = api
    scope = {"publication_year":2021,"source_type":"review","human_status":"unknown","q":"Matching","status":"parsed"}
    docs = [seed_source(service.settings, metadata_changes={"title":"Matching "+str(i),"publication_year":2021,
                     "source_type":"review"})[0] for i in range(3)]
    for changed in ({"publication_year":2020},{"source_type":"abstract"},{"title":"Different"}):
        seed_source(service.settings, metadata_changes={"title":"Matching","publication_year":2021,"source_type":"review",**changed})
    current = client.get(f"/api/v1/documents/{docs[0]}").json()["document"]
    service.store.correct_metadata(docs[0], MetadataCorrection(expected_metadata_revision_id=current["metadata_revision_id"],
        reason="Explicit fixture annotation", metadata={**CurrentMetadata.model_validate(current["metadata"]).model_dump(mode="json"),
        "human_status":"human"}), uuid4())
    list_url = "/api/v1/documents"
    first = client.get(list_url, params={**scope,"limit":1}).json()
    second = client.get(list_url, params={**scope,"limit":1,"cursor":first["next_cursor"]}).json()
    assert second["next_cursor"] is None
    assert {first["items"][0]["id"],second["items"][0]["id"]} == set(map(str,docs[1:]))
    assert first["items"][0]["latest_version_access_level"] == "full_text"
    humans = client.get(list_url, params={**scope,"human_status":"human"}).json()["items"]
    assert [r["id"] for r in humans] == [str(docs[0])]
    untyped = seed_source(service.settings)[0]
    missing = client.get(list_url, params={"source_type":"unknown","human_status":"unknown"}).json()["items"]
    assert [r["id"] for r in missing] == [str(untyped)]
