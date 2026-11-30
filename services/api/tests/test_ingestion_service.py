from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from app.config import Settings
from app.ingestion.contracts import ImportInput, IngestionError

# Original synthetic parser test data, not a scientific paper.
XML = b'''<article><front><article-meta><article-id pub-id-type="doi">10.1234/example</article-id><title-group><article-title>Illustrative parser fixture</article-title></title-group><permissions><license><license-p>CC BY 4.0</license-p></license></permissions><abstract><p>Illustrative abstract, not research evidence.</p></abstract></article-meta></front><body><sec id="s1"><title>Methods</title><p id="p1">Original teaching text only, with no scientific claim or numerical result.</p></sec></body></article>'''


def body(url="https://www.ebi.ac.uk/example.xml", **changes):
    data = dict(kind="url",source_url=url,public_confirmed=True,rights={"license_label":"CC-BY-4.0","license_url":"https://creativecommons.org/licenses/by/4.0/","evidence_url":url,"reuse_permitted":True})
    data.update(changes)
    return ImportInput(**data)


@pytest.fixture
def service(tmp_path):
    from app.ingestion.service import IngestionService
    config = Settings(workspace_id=uuid4(),langsmith_enabled=False,artifact_dir=tmp_path)
    value = IngestionService(config,fetcher=lambda url,hosts:(XML,"application/xml",url))
    value.store.initialize()
    yield value
    with value.store.connect() as connection:
        connection.execute("DELETE FROM ingestion_workspaces WHERE id=%s",(config.workspace_id,))


def test_idempotency_and_concurrent_acceptance_do_not_duplicate_jobs(service):
    request = body()
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs=list(pool.map(lambda _:service.submit(request,str(uuid4())),range(2)))
    assert jobs[0]["job_id"]==jobs[1]["job_id"]
    key=str(uuid4())
    service.submit(request,key)
    with pytest.raises(IngestionError,match="IDEMPOTENCY_CONFLICT"):
        service.submit(body("https://www.ebi.ac.uk/different.xml"),key)


def test_duplicate_bytes_keep_one_document_version_and_exact_spans(service):
    first=service.submit(body(),str(uuid4()))
    assert service.process_next()
    one=service.store.job(first["job_id"])
    assert one["status"]=="succeeded"
    second=service.submit(body("https://www.ebi.ac.uk/copy.xml"),str(uuid4()))
    assert service.process_next()
    two=service.store.job(second["job_id"])
    assert two["duplicate"] and two["document_id"]==one["document_id"] and two["version_id"]==one["version_id"]
    detail=service.store.detail(one["document_id"])
    assert len(detail["versions"])==1
    assert len(service.store.list_documents()["items"])==1
    spans=service.store.spans(one["document_id"],one["version_id"])["items"]
    raw=service.artifacts.read(detail["versions"][0]["parsed_artifact_hash"]).decode()
    assert spans and all(raw[s["char_start"]:s["char_end"]]==s["raw_text"] for s in spans)


def test_restart_after_acquisition_reuses_checkpoint(service):
    from app.ingestion.parse_worker import parse_isolated
    class Interrupted(BaseException):
        pass
    calls=[]
    service.fetcher=lambda url,hosts:(calls.append(url) or XML,"application/xml",url)
    service.parser=lambda path,kind:(_ for _ in ()).throw(Interrupted())
    queued=service.submit(body(),str(uuid4()))
    with pytest.raises(Interrupted):
        service.process_next()
    assert service.store.job(queued["job_id"])["stage"]=="acquired"
    service.parser=parse_isolated
    assert service.process_next()
    assert calls==["https://www.ebi.ac.uk/example.xml"]
    assert service.store.job(queued["job_id"])["status"]=="succeeded"


def test_transient_failure_has_bounded_retry_and_no_raw_error(service):
    queued=service.submit(body(),str(uuid4()))
    service.fetcher=lambda url,hosts:(_ for _ in ()).throw(IngestionError("FETCH_FAILED",True))
    for attempt in range(1,4):
        assert service.process_next()
        job=service.store.job(queued["job_id"])
        assert job["status"]=="failed" and job["attempt"]==attempt
        if attempt<3:
            service.store.retry(job["id"])
    with pytest.raises(IngestionError,match="RETRY_NOT_ALLOWED"):
        service.store.retry(queued["job_id"])


def test_abstract_and_identifier_only_are_not_full_text(service):
    from hashlib import sha256
    abstract=body(kind="abstract",abstract_text="An original illustrative abstract with no scientific result.",metadata={"doi":"10.1234/abstract"})
    queued=service.submit(abstract,str(uuid4()))
    assert service.process_next()
    job=service.store.job(queued["job_id"])
    version=service.store.detail(job["document_id"])["versions"][0]
    assert version["access_level"]=="abstract_only"
    queued=service.submit(ImportInput(kind="identifier",metadata={"doi":"10.1234/metadata"}),str(uuid4()))
    assert service.process_next()
    job=service.store.job(queued["job_id"])
    version=service.store.detail(job["document_id"])["versions"][0]
    assert version["access_level"]=="metadata_only" and job["status"]=="needs_review"
    assert service.store.spans(job["document_id"],job["version_id"])["items"]==[]


def test_conflicting_identifier_is_review_required_and_does_not_change_prior_source(service):
    first=service.submit(body(),str(uuid4())); service.process_next()
    prior=service.store.detail(service.store.job(first["job_id"])["document_id"])
    conflict=service.submit(body(metadata={"doi":"10.1234/conflicting"}),str(uuid4())); service.process_next()
    job=service.store.job(conflict["job_id"])
    assert job["status"]=="needs_review" and job["error_code"]=="METADATA_CONFLICT"
    detail=service.store.detail(job["document_id"])
    assert "doi" in detail["versions"][0]["metadata_provenance"]["conflicts"]
    assert service.store.detail(prior["document"]["id"])==prior


def test_scanned_pdf_is_quarantined_without_usable_spans(service):
    from io import BytesIO
    from pypdf import PdfWriter
    output=BytesIO(); writer=PdfWriter(); writer.add_blank_page(100,100); writer.write(output)
    queued=service.submit(body(kind="upload"),str(uuid4()),output.getvalue())
    assert service.process_next()
    job=service.store.job(queued["job_id"])
    assert job["status"]=="quarantined" and not job["retryable"]
    assert service.store.spans(job["document_id"],job["version_id"])["items"]==[]


def test_workspace_scope_applies_to_documents_jobs_and_spans(service,tmp_path):
    from app.ingestion.store import IngestionStore
    queued=service.submit(body(),str(uuid4())); service.process_next()
    job=service.store.job(queued["job_id"])
    foreign=IngestionStore(Settings(workspace_id=uuid4(),langsmith_enabled=False,artifact_dir=tmp_path))
    assert foreign.job(job["id"]) is None and foreign.detail(job["document_id"]) is None
    span=service.store.spans(job["document_id"],job["version_id"])["items"][0]
    assert foreign.span(span["id"]) is None


@pytest.mark.parametrize("identifier_first", [True, False])
def test_identifier_and_full_text_share_identity_without_downgrading_coverage(service, identifier_first):
    requests = [ImportInput(kind="identifier", metadata={"doi":"10.1234/example"}), body()]
    if not identifier_first:
        requests.reverse()
    jobs=[]
    for request in requests:
        queued=service.submit(request,str(uuid4()))
        assert service.process_next()
        jobs.append(service.store.job(queued["job_id"]))
    assert jobs[0]["document_id"]==jobs[1]["document_id"]
    assert len(service.store.list_documents()["items"])==1
    detail=service.store.detail(jobs[0]["document_id"])
    current=next(v for v in detail["versions"] if v["id"]==detail["document"]["latest_version_id"])
    assert current["access_level"]=="full_text" and detail["document"]["state"]=="parsed"
    assert {v["access_level"] for v in detail["versions"]}=={"metadata_only","full_text"}


def test_clean_parse_replaces_quarantine_without_reusing_an_unusable_version(service):
    from app.ingestion.parse_worker import parse_isolated
    service.parser=lambda path,kind:(_ for _ in ()).throw(IngestionError("UNREADABLE_SOURCE"))
    first=service.submit(body(),str(uuid4())); service.process_next()
    quarantined=service.store.job(first["job_id"])
    service.parser=parse_isolated
    second=service.submit(body("https://www.ebi.ac.uk/readable-copy.xml"),str(uuid4())); service.process_next()
    clean=service.store.job(second["job_id"])
    assert clean["status"]=="succeeded" and not clean["duplicate"]
    assert clean["document_id"]==quarantined["document_id"]
    assert clean["version_id"]!=quarantined["version_id"]
    assert service.store.spans(clean["document_id"],clean["version_id"])["items"]
    assert len(service.store.list_documents()["items"])==1


def test_rights_review_then_permitted_repeat_publishes_a_new_immutable_result(service):
    wrong=body().model_dump(mode="json")
    wrong["rights"]["license_label"]="CC-BY-3.0"
    first=service.submit(ImportInput(**wrong),str(uuid4())); service.process_next()
    reviewed=service.store.job(first["job_id"])
    assert reviewed["status"]=="needs_review"
    prior=service.store.detail(reviewed["document_id"])["versions"][0]
    second=service.submit(body(),str(uuid4())); service.process_next()
    clean=service.store.job(second["job_id"])
    assert clean["status"]=="succeeded" and not clean["duplicate"]
    assert clean["document_id"]==reviewed["document_id"] and clean["version_id"]!=reviewed["version_id"]
    versions=service.store.detail(clean["document_id"])["versions"]
    assert next(v for v in versions if v["id"]==prior["id"])==prior


def test_repeat_quarantine_does_not_create_another_document_or_version(service):
    service.parser=lambda path,kind:(_ for _ in ()).throw(IngestionError("UNREADABLE_SOURCE"))
    jobs=[]
    for url in ("https://www.ebi.ac.uk/one.xml","https://www.ebi.ac.uk/two.xml"):
        queued=service.submit(body(url),str(uuid4())); service.process_next()
        jobs.append(service.store.job(queued["job_id"]))
    assert jobs[1]["status"]=="quarantined" and jobs[1]["duplicate"]
    assert jobs[0]["version_id"]==jobs[1]["version_id"]
    assert len(service.store.list_documents()["items"])==1


def test_changed_content_with_the_same_canonical_url_is_a_new_version(service):
    from app.ingestion.contracts import ParsedSource
    metadata={"title":"Illustrative public document", "canonical_url":"https://www.ebi.ac.uk/paper"}
    service.parser=lambda path,kind:ParsedSource(coverage="full_text",raw_text=path.read_text(),normalized_text=path.read_text())
    jobs=[]
    for number in (1,2):
        service.fetcher=lambda url,hosts,n=number:(f"Illustrative original source revision {n}".encode(),"application/xml",url)
        # The synthetic parser has no extracted license; both versions need rights review.
        queued=service.submit(body(f"https://www.ebi.ac.uk/version-{number}.xml",metadata=metadata),str(uuid4()))
        service.process_next(); jobs.append(service.store.job(queued["job_id"]))
    assert jobs[0]["document_id"]==jobs[1]["document_id"]
    assert jobs[0]["version_id"]!=jobs[1]["version_id"]
    assert len(service.store.detail(jobs[0]["document_id"])["versions"])==2


def test_same_canonical_url_cannot_merge_conflicting_identifiers(service):
    from app.ingestion.contracts import ParsedSource
    canonical="https://www.ebi.ac.uk/paper"
    service.parser=lambda path,kind:ParsedSource(coverage="full_text",raw_text="Illustrative original text",normalized_text="Illustrative original text",license_label="CC BY 4.0")
    jobs=[]
    for number in (1,2):
        service.fetcher=lambda url,hosts,n=number:(f"source revision {n}".encode(),"application/xml",url)
        queued=service.submit(body(f"https://www.ebi.ac.uk/version-{number}.xml",metadata={"canonical_url":canonical,"doi":f"10.1234/paper{number}"}),str(uuid4()))
        service.process_next(); jobs.append(service.store.job(queued["job_id"]))
    assert jobs[1]["status"]=="needs_review" and jobs[1]["error_code"]=="METADATA_CONFLICT"
    assert jobs[0]["document_id"]!=jobs[1]["document_id"]


def test_exact_duplicate_uses_immutable_version_metadata_not_the_current_view(service):
    first=service.submit(body(),str(uuid4())); service.process_next()
    original=service.store.job(first["job_id"])
    with service.store.connect() as connection:
        connection.execute("UPDATE documents SET metadata=jsonb_set(metadata,'{doi}','\"10.1234/current-view\"'::jsonb) WHERE id=%s",(original["document_id"],))
    second=service.submit(body("https://www.ebi.ac.uk/historical-copy.xml"),str(uuid4())); service.process_next()
    duplicate=service.store.job(second["job_id"])
    assert duplicate["status"]=="succeeded" and duplicate["duplicate"]
    assert duplicate["version_id"]==original["version_id"]


def test_library_timestamps_are_utc_and_preserve_source_unicode():
    from datetime import datetime, timedelta, timezone
    from app.ingestion.store import wire
    result=wire({"title":"Illustrative β source", "created_at":datetime(2026,10,31,1,30,tzinfo=timezone(timedelta(hours=-4)))})
    assert result=={"title":"Illustrative β source", "created_at":"2026-10-31T05:30:00Z"}


def test_same_bytes_with_conflicting_submitted_pdf_metadata_require_review(service):
    from app.ingestion.contracts import ParsedSource
    service.parser=lambda path,kind:ParsedSource(coverage="full_text",raw_text="Illustrative original text",normalized_text="Illustrative original text")
    service.fetcher=lambda url,hosts:(b"%PDF-Illustrative original bytes", "application/pdf",url)
    jobs=[]
    for number in (1,2):
        queued=service.submit(body(f"https://www.ebi.ac.uk/paper-{number}.pdf",metadata={"title":f"Illustrative title {number}","publication_year":2020+number}),str(uuid4()))
        service.process_next(); jobs.append(service.store.job(queued["job_id"]))
    assert jobs[1]["status"]=="needs_review" and jobs[1]["error_code"]=="METADATA_CONFLICT"
    assert not jobs[1]["duplicate"]
    conflicts=service.store.detail(jobs[1]["document_id"])["versions"][0]["metadata_provenance"]["conflicts"]
    assert set(conflicts)=={"title","publication_year"}


def test_rights_mismatch_remains_visible_when_metadata_also_conflicts(service):
    request=body(metadata={"doi":"10.1234/conflicting"}).model_dump(mode="json")
    request["rights"]["license_label"]="CC-BY-3.0"
    queued=service.submit(ImportInput(**request),str(uuid4())); service.process_next()
    job=service.store.job(queued["job_id"])
    assert job["error_code"]=="METADATA_CONFLICT"
    version=service.store.detail(job["document_id"])["versions"][0]
    assert version["rights_status"]=="review_required"
    rights=version["metadata_provenance"]["rights"]
    assert rights["observed_license_label"]=="CC BY 4.0"
    assert rights["asserted"]["license_label"]=="CC-BY-3.0"


def test_unpermitted_repeat_cannot_reuse_or_downgrade_a_permitted_parse(service):
    first=service.submit(body(),str(uuid4())); service.process_next()
    clean=service.store.job(first["job_id"])
    request=body("https://www.ebi.ac.uk/unconfirmed-copy.xml").model_dump(mode="json")
    request["rights"]["license_label"]="CC-BY-3.0"
    second=service.submit(ImportInput(**request),str(uuid4())); service.process_next()
    reviewed=service.store.job(second["job_id"])
    assert reviewed["status"]=="needs_review" and not reviewed["duplicate"]
    assert reviewed["document_id"]==clean["document_id"] and reviewed["version_id"]!=clean["version_id"]
    detail=service.store.detail(clean["document_id"])
    assert detail["document"]["latest_version_id"]==clean["version_id"]
    assert detail["document"]["state"]=="parsed"


@pytest.mark.parametrize('kind',['identifier','abstract'])
def test_submitted_identifiers_do_not_verify_identity(service,kind):
    request=ImportInput(kind='identifier',metadata={'doi':'10.1234/unresolved'}) if kind=='identifier' else body(kind='abstract',abstract_text='Illustrative — not research evidence.',metadata={'doi':'10.1234/unresolved'})
    accepted=service.submit(request,str(uuid4())); service.process_next()
    job=service.store.job(accepted['job_id'])
    assert service.store.detail(job['document_id'])['document']['identity_status']=='unverified'


def test_old_failed_job_remains_reachable_and_request_reuse_is_explicit(service):
    first=service.submit(body(),str(uuid4()))
    service.fetcher=lambda *args:(_ for _ in ()).throw(IngestionError('FETCH_FAILED',True))
    service.process_next()
    second=service.submit(body('https://www.ebi.ac.uk/another.xml'),str(uuid4()))
    service.process_next()
    repeat=service.submit(body(),str(uuid4()))
    assert not first['reused_request'] and repeat['reused_request']
    summaries={item['id']:item for item in service.store.list_documents()['items']}
    assert summaries[first['document_id']]['latest_job_id']==first['job_id']
    assert service.store.detail(second['document_id'])['document']['latest_job_id']==second['job_id']
    service.store.retry(first['job_id'])
    service.fetcher=lambda url,hosts:(XML,'application/xml',url)
    service.process_next()
    recovered=service.store.job(first['job_id'])
    assert recovered['status']=='succeeded' and recovered['attempt']==2


def test_three_worker_interruptions_end_with_visible_failure_and_trace_attempt(service):
    class Interrupted(BaseException):pass
    class Recorder:
        recorded=[]
        def record_import(self,job):self.recorded.append(job);return 'submitted'
    recorder=Recorder();service.tracer=recorder
    service.parser=lambda *args:(_ for _ in ()).throw(Interrupted())
    accepted=service.submit(body(),str(uuid4()))
    for _ in range(3):
        with pytest.raises(Interrupted):service.process_next()
    assert service.process_next()
    job=service.store.job(accepted['job_id'])
    assert job['status']=='failed' and not job['retryable'] and job['attempt']==3
    assert service.store.detail(job['document_id'])['document']['state']=='failed'
    assert job['trace_delivery_status']=='submitted' and recorder.recorded[0]['id']==job['id']


def test_distinct_version_reimport_preserves_reviewed_head_and_affected_publication_gate(service):
    from app.ingestion.contracts import CurrentMetadata, MetadataCorrection
    from app.chunking.service import ChunkingService
    from test_chunking_service import config
    queued = service.submit(body(), str(uuid4()))
    assert service.process_next()
    doc = queued["document_id"]
    original = service.store.detail(doc)
    current = CurrentMetadata.model_validate(original["document"]["metadata"]).model_dump(mode="json")
    current.update(publication_status="retraction_notice", status_check_note="Illustrative notice", status_checked_at="2026-01-01T00:00:00Z",
                   human_status="human", target_ids=["Synthetic target"], variant_ids=["rs123"])
    receipt = service.store.correct_metadata(doc, MetadataCorrection(metadata=current, reason="Checked source",
        expected_metadata_revision_id=original["document"]["metadata_revision_id"]), uuid4())
    service.fetcher = lambda url,hosts:(XML.replace(b"Original teaching text",b"Updated teaching text"),"application/xml",url)
    new_job = service.submit(body("https://www.ebi.ac.uk/revised.xml"), str(uuid4()))
    assert service.process_next()
    assert service.store.job(new_job["job_id"])["document_id"] == doc
    after = service.store.detail(doc)
    assert len(after["versions"]) == 2 and after["versions"][1] == original["versions"][0]
    assert after["versions"][0]["metadata"]["publication_status"] == "not_checked"
    assert after["document"]["latest_version_id"] == after["versions"][0]["id"]
    assert after["document"]["metadata_revision_id"] == str(receipt["metadata_revision_id"])
    assert after["document"]["metadata"] == current
    chunks = ChunkingService(service.settings)
    chunks.store.initialize()
    for version in after["versions"]:
        with pytest.raises(IngestionError, match="CHUNK_NOT_ELIGIBLE"):
            chunks.build(doc, version["id"], config())


def test_newly_reported_notice_is_pinned_without_losing_previous_reviewed_annotations(service):
    from app.ingestion.contracts import CurrentMetadata, MetadataCorrection
    queued = service.submit(body(), str(uuid4()))
    assert service.process_next()
    doc = queued["document_id"]
    current = service.store.detail(doc)["document"]
    reviewed = {**CurrentMetadata.model_validate(current["metadata"]).model_dump(mode="json"), "ancestries":["Illustrative"]}
    receipt = service.store.correct_metadata(doc,MetadataCorrection(metadata=reviewed,reason="Explicit indication",
        expected_metadata_revision_id=current["metadata_revision_id"]),uuid4())
    service.fetcher = lambda url,hosts:(XML.replace(b"Original teaching text",b"Revised illustrative text"),"application/xml",url)
    service.submit(body("https://www.ebi.ac.uk/revision.xml",metadata={"publication_status":"expression_of_concern",
                        "status_checked_at":"2026-01-01T00:00:00Z","status_check_note":"Recorded illustrative notice"}),str(uuid4()))
    assert service.process_next()
    after = service.store.detail(doc)
    assert after["document"]["metadata"]["ancestries"] == ["Illustrative"]
    assert after["document"]["metadata"]["publication_status"] == "expression_of_concern"
    assert "ancestries" not in after["versions"][0]["metadata"]
    with service.store.connect() as c:
        revision = c.execute("SELECT provenance FROM document_metadata_revisions WHERE id=%s",
                             (after["document"]["metadata_revision_id"],)).fetchone()["provenance"]
    assert revision == {"kind":"observed_notice_on_correction","previous_metadata_revision_id":str(receipt["metadata_revision_id"]),
                        "source_revision_id":after["versions"][0]["metadata_revision_id"]}


@pytest.mark.parametrize("incoming_kind", ["duplicate", "lower_coverage"])
@pytest.mark.parametrize("prior_status", ["not_checked","correction_notice"])
def test_adverse_notice_updates_existing_document_independently_of_new_or_preferred_text(service, incoming_kind, prior_status):
    from app.chunking.service import ChunkingService
    from test_chunking_service import config
    from app.retrieval.service import RetrievalService
    from test_retrieval_service import Embeddings, Index

    first = service.submit(body(metadata={"publication_status":prior_status}), str(uuid4()))
    assert service.process_next()
    doc = first["document_id"]
    original = service.store.detail(doc)
    full = original["versions"][0]
    dense = RetrievalService(service.settings, embeddings=Embeddings(), index=Index(), reconcile_wait=lambda _: None)
    dense.store.initialize()
    snapshot = None
    if prior_status == "not_checked":
        chunks = dense.chunks.build(doc,full["id"],config())["chunk_set"]
        snapshot = dense.submit([chunks["id"]], uuid4())["snapshot"]
        assert dense.process_next()
        assert dense.get_snapshot(snapshot["id"])["status"] == "dense_ready"
    notice = {"doi":"10.1234/example","publication_status":"retraction_notice",
              "status_checked_at":"2026-01-01T12:00:00Z","status_check_note":"Checked illustrative notice"}
    request = body("https://www.ebi.ac.uk/updated-notice.xml", metadata=notice)
    if incoming_kind == "lower_coverage":
        request = body("https://www.ebi.ac.uk/abstract",kind="abstract",metadata=notice,
                       abstract_text="Illustrative abstract for the previously acquired full text.")
    job = service.submit(request, str(uuid4()))
    assert service.process_next()
    completed = service.store.job(job["job_id"])
    assert completed["document_id"] == doc
    assert completed["duplicate"] is (incoming_kind == "duplicate")
    current = service.store.detail(doc)
    assert current["document"]["metadata"]["publication_status"] == "retraction_notice"
    assert current["document"]["metadata"]["status_check_note"] == notice["status_check_note"]
    assert current["document"]["metadata_revision_id"] != original["document"]["metadata_revision_id"]
    assert current["document"]["latest_version_id"] == full["id"]
    assert full in current["versions"]
    assert len(current["versions"]) == (1 if incoming_kind == "duplicate" else 2)
    with pytest.raises(IngestionError, match="CHUNK_NOT_ELIGIBLE"):
        ChunkingService(service.settings).build(doc, full["id"], config())
    if snapshot:
        assert dense.get_snapshot(snapshot["id"])["status"] == "revoked"


@pytest.mark.parametrize("version_change", ["duplicate","higher","equal","lower"])
@pytest.mark.parametrize("corrected", [False,True])
@pytest.mark.parametrize("before_status,after_status,expected", [
    ("not_checked","expression_of_concern","expression_of_concern"),
    ("correction_notice","retraction_notice","retraction_notice"),
    ("retraction_notice","not_checked","retraction_notice"),
    ("retraction_notice","correction_notice","retraction_notice"),
])
def test_notice_precedence_across_version_publication_paths(service,version_change,corrected,before_status,after_status,expected):
    from app.ingestion.contracts import CurrentMetadata, MetadataCorrection

    def source(name, abstract, status):
        metadata = {"doi":"10.1234/example", "publication_status":status}
        if status != "not_checked":
            metadata.update(status_checked_at="2026-01-01T00:00:00Z", status_check_note="Illustrative notice "+name)
        options = {"kind":"abstract","abstract_text":"Illustrative abstract text."} if abstract else {}
        return body("https://www.ebi.ac.uk/"+name, metadata=metadata, **options)

    first = service.submit(source("original", version_change == "higher", before_status), str(uuid4()))
    assert service.process_next()
    doc = first["document_id"]
    initial = service.store.detail(doc)
    head = initial["document"]
    if corrected:
        reviewed = CurrentMetadata.model_validate(head["metadata"]).model_dump(mode="json")
        reviewed.update(target_ids=["Retained annotation"], title="Explicitly corrected title")
        service.store.correct_metadata(doc, MetadataCorrection(expected_metadata_revision_id=head["metadata_revision_id"],
                               reason="Illustrative source check", metadata=reviewed), uuid4())
    if version_change == "equal":
        service.fetcher = lambda url,hosts:(XML.replace(b"Original teaching text",b"Revised illustrative text"),"application/xml",url)
    incoming = service.submit(source("new-check", version_change == "lower",after_status), str(uuid4()))
    assert service.process_next()
    published = service.store.job(incoming["job_id"])
    assert published["document_id"] == doc and published["status"] == "succeeded"
    assert published["duplicate"] is (version_change == "duplicate")
    final = service.store.detail(doc)
    assert initial["versions"][0] in final["versions"]
    assert len(final["versions"]) == (1 if version_change == "duplicate" else 2)
    assert final["document"]["latest_version_id"] == (head["latest_version_id"] if version_change == "lower" else published["version_id"])
    effective = final["document"]["metadata"]
    assert effective["publication_status"] == expected
    if corrected:
        assert effective["title"] == "Explicitly corrected title"
        assert effective["target_ids"] == ["Retained annotation"]
