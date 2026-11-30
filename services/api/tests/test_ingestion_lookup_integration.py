from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.ingestion.contracts import ImportInput, IngestionError
from app.ingestion.service import IngestionService
from app.main import create_app
from test_ingestion_lookup import ARTICLE, RECORD, provider


@pytest.fixture
def service(tmp_path):
    settings=Settings(workspace_id=uuid4(),langsmith_enabled=False,artifact_dir=tmp_path)
    value=IngestionService(settings,fetcher=lambda url,hosts:(ARTICLE,'application/xml',url))
    value.lookup_fetcher=provider()
    value.store.initialize()
    yield value
    with value.store.connect() as connection:
        connection.execute('DELETE FROM ingestion_workspaces WHERE id=%s',(settings.workspace_id,))


def intake(preview,kind='url',**changes):
    data={'kind':kind,'lookup_id':str(preview.lookup_id),'metadata':preview.metadata.model_dump(mode='json'),'rights':preview.rights.model_dump(mode='json'),'public_confirmed':kind=='url','source_url':preview.source_url if kind=='url' else None}
    data['rights']['reuse_permitted']=kind=='url'
    data.update(changes)
    return ImportInput(**data)


def test_lookup_route_creates_no_document_and_has_safe_boundary(service):
    with TestClient(create_app(service.settings,ingestion=service)) as client:
        response=client.post('/api/v1/sources/lookup',json={'url':'https://doi.org/10.1234/example'})
        assert response.status_code==200
        preview=response.json()
        assert preview['rights']['reuse_permitted'] is False
        assert preview['availability']=='full_text_candidate'
        assert not service.store.list_documents()['items']
        assert client.post('/api/v1/sources/lookup',json={'url':'https://doi.org/10.1234/example'},headers={'Origin':'https://evil.example'}).status_code==403
        assert client.post('/api/v1/sources/lookup',json={'url':'https://doi.org/10.1234/example','extra':True}).status_code==422
        assert client.post('/api/v1/sources/lookup',content=b'{}',headers={'Content-Type':'application/json','Content-Length':'9000'}).status_code==413
        unsupported=client.post('/api/v1/sources/lookup',json={'url':'https://example.org/paper'})
        assert unsupported.status_code==422 and unsupported.json()['code']=='LOOKUP_UNSUPPORTED'


def test_snapshot_scope_expiry_and_immutability(service,tmp_path):
    from psycopg import Error
    from app.ingestion.lookup import lookup_paper
    preview=service.lookup('https://doi.org/10.1234/example')
    foreign=IngestionService(Settings(workspace_id=uuid4(),langsmith_enabled=False,artifact_dir=tmp_path))
    with pytest.raises(IngestionError,match='LOOKUP_EXPIRED'):
        foreign.submit(intake(preview),str(uuid4()))
    old=lookup_paper('https://doi.org/10.1234/example',fetcher=provider(),now=datetime.now(timezone.utc)-timedelta(hours=1))
    service.store.save_lookup(old)
    with pytest.raises(IngestionError,match='LOOKUP_EXPIRED'):
        service.submit(intake(old),str(uuid4()))
    with pytest.raises(Error):
        with service.store.connect() as connection:
            connection.execute("UPDATE source_lookups SET payload='{}' WHERE id=%s",(preview.lookup_id,))
    assert not service.store.list_documents()['items']


@pytest.mark.parametrize('field',['source','identity','rights','kind'])
def test_snapshot_tampering_rejected_before_job_creation(service,field):
    preview=service.lookup('https://doi.org/10.1234/example')
    body=intake(preview)
    if field=='source': body.source_url='https://www.ebi.ac.uk/other.xml'
    if field=='identity': body.metadata.doi='10.1234/other'
    if field=='rights': body.rights.statement='A different permission assertion'
    if field=='kind': body.kind='abstract'; body.abstract_text='Not the looked-up source'
    with pytest.raises(IngestionError,match='LOOKUP_MISMATCH'):
        service.submit(body,str(uuid4()))
    assert not service.store.list_documents()['items']


def test_preview_is_preserved_in_job_and_version_and_alt_links_deduplicate(service):
    preview=service.lookup('https://doi.org/10.1234/example')
    first=service.submit(intake(preview),str(uuid4()))
    again=service.submit(intake(preview),str(uuid4()))
    assert again['job_id']==first['job_id']
    assert service.process_next()
    job=service.store.job(first['job_id'])
    assert job['status']=='succeeded'
    detail=service.store.detail(job['document_id'])
    version=detail['versions'][0]
    assert version['metadata_provenance']['lookup']['lookup_id']==str(preview.lookup_id)
    assert version['metadata_provenance']['lookup']['rights']['reuse_permitted'] is False
    assert version['access_level']=='full_text' and version['metadata']['title']=='Illustrative paper'
    second_preview=service.lookup('https://pubmed.ncbi.nlm.nih.gov/12345678/')
    queued=service.submit(intake(second_preview),str(uuid4()))
    assert service.process_next()
    second=service.store.job(queued['job_id'])
    assert second['duplicate'] and second['document_id']==job['document_id']
    assert service.store.job(queued['job_id'],private=True)['payload']['lookup']['lookup_id']==str(second_preview.lookup_id)
    assert len(service.store.list_documents()['items'])==1


def test_citation_edits_remain_submitted_and_conflicting_title_needs_review(service):
    preview=service.lookup('https://doi.org/10.1234/example')
    body=intake(preview)
    body.metadata.title='User supplied different title'
    body.metadata.authors=['User supplied author']
    queued=service.submit(body,str(uuid4()))
    service.process_next()
    job=service.store.job(queued['job_id'])
    assert job['status']=='needs_review' and job['error_code']=='METADATA_CONFLICT'
    provenance=service.store.detail(job['document_id'])['versions'][0]['metadata_provenance']
    assert provenance['submitted']['title']=='User supplied different title'
    assert provenance['lookup']['metadata']['title']=='Illustrative paper.'
    assert 'title' in provenance['conflicts']


def test_citation_only_retains_lookup_context_without_claiming_text(service):
    service.lookup_fetcher=provider(record=RECORD.replace('<pmcid>PMC1234567</pmcid>',''))
    preview=service.lookup('https://doi.org/10.1234/example')
    queued=service.submit(intake(preview,kind='identifier'),str(uuid4()))
    service.process_next()
    job=service.store.job(queued['job_id'])
    detail=service.store.detail(job['document_id'])
    version=detail['versions'][0]
    assert version['access_level']=='metadata_only'
    assert detail['document']['identity_status']=='unverified'
    assert version['metadata_provenance']['extracted']['doi'] is None
    assert version['metadata_provenance']['lookup']['metadata']['doi']=='10.1234/example'
    assert any('lookup' in warning.lower() for warning in version['warnings'])
    assert not service.store.spans(job['document_id'],job['version_id'])['items']


def test_changed_acquired_rights_require_review_and_actual_coverage_is_retained(service):
    preview=service.lookup('https://doi.org/10.1234/example')
    changed=ARTICLE.replace(b'https://creativecommons.org/licenses/by/4.0/',b'https://example.org/restrictive').replace(b'<body>',b'<back>').replace(b'</body>',b'</back>').replace(b'</article-meta>',b'<abstract><p>Original synthetic abstract, not research evidence.</p></abstract></article-meta>')
    service.fetcher=lambda url,hosts:(changed,'application/xml',url)
    queued=service.submit(intake(preview),str(uuid4()))
    service.process_next()
    job=service.store.job(queued['job_id'])
    version=service.store.detail(job['document_id'])['versions'][0]
    assert version['access_level']=='abstract_only'
    assert job['status']=='needs_review' and version['rights_status']=='review_required'


def test_citation_edit_conflict_is_not_hidden_by_missing_reuse_rights(service):
    preview=service.lookup('https://doi.org/10.1234/example')
    body=intake(preview,kind='identifier')
    body.metadata.title='A different user supplied title'
    queued=service.submit(body,str(uuid4()))
    service.process_next()
    assert service.store.job(queued['job_id'])['error_code']=='METADATA_CONFLICT'
