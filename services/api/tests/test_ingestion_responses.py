"""Public response serialization must preserve asserted and observed rights separately."""
import pytest
from pydantic import ValidationError
from app.ingestion.contracts import SourceMetadata
from app.ingestion.responses import Provenance


def provenance():
    return {
        "submitted": SourceMetadata().model_dump(),
        "extracted": SourceMetadata().model_dump(),
        "conflicts": [],
        "rights": {
            "asserted": {
                "license_label": "CC BY 4.0",
                "license_url": "https://creativecommons.org/licenses/by/4.0/",
                "evidence_url": "https://example.org/permission",
                "statement": "Recorded by submitter",
                "reuse_permitted": True,
            },
            "observed_license_label": "All rights reserved",
            "observed_license_url": "https://example.org/restrictive-license",
            "status": "review_required",
            "private_extra": "not a public response field",
        },
    }


def test_public_provenance_keeps_assertion_observation_and_review_status():
    payload = Provenance.model_validate(provenance()).model_dump(mode="json")
    assert payload["rights"] == {
        "asserted": {
            "license_label": "CC BY 4.0",
            "license_url": "https://creativecommons.org/licenses/by/4.0/",
            "evidence_url": "https://example.org/permission",
            "statement": "Recorded by submitter",
            "reuse_permitted": True,
        },
        "observed_license_label": "All rights reserved",
        "observed_license_url": "https://example.org/restrictive-license",
        "status": "review_required",
    }


def test_old_source_versions_do_not_invent_observed_rights():
    source = provenance()
    del source["rights"]
    assert Provenance.model_validate(source).model_dump(mode="json")["rights"] is None


def test_rights_provenance_rejects_unrecognized_review_status():
    source = provenance()
    source["rights"]["status"] = "verified"
    with pytest.raises(ValidationError):
        Provenance.model_validate(source)


def test_accepted_response_preserves_reused_request_notice():
    from app.ingestion.responses import Accepted
    payload = Accepted.model_validate({
        "document_id": "14b85ca1-4e4a-4e88-b979-a5213d03b583",
        "job_id": "14b85ca1-4e4a-4e88-b979-a5213d03b583",
        "status": "received",
        "status_url": "/api/v1/jobs/14b85ca1-4e4a-4e88-b979-a5213d03b583",
        "reused_request": True,
    }).model_dump(mode="json")
    assert payload["reused_request"] is True


def test_document_summary_preserves_latest_job_for_reopening_status():
    from app.ingestion.responses import DocumentSummary
    payload = DocumentSummary.model_validate({
        "id": "14b85ca1-4e4a-4e88-b979-a5213d03b583",
        "workspace_id": "14b85ca1-4e4a-4e88-b979-a5213d03b583",
        "metadata": SourceMetadata().model_dump(),
        "identity_status": "unverified", "state": "failed", "warnings": [],
        "created_at": "2026-10-31T00:00:00Z", "indexing_status": "not_started",
        "latest_version_id": None, "metadata_revision_id": None,
        "latest_job_id": "25b85ca1-4e4a-4e88-b979-a5213d03b583",
    }).model_dump(mode="json")
    assert payload["latest_job_id"] == "25b85ca1-4e4a-4e88-b979-a5213d03b583"


def test_library_summary_exposes_recorded_index_version_and_access_level():
    from app.ingestion.responses import DocumentSummary
    from uuid import uuid4
    doc, version, revision = uuid4(), uuid4(), uuid4()
    base = dict(id=doc,workspace_id=uuid4(),metadata={},identity_status="unverified",state="parsed",
                warnings=[],created_at="2026-10-31T00:00:00Z",latest_version_id=version,metadata_revision_id=revision)
    response = DocumentSummary.model_validate({**base,"indexing_status":"indexed",
        "last_indexed_version_id":version,"latest_version_access_level":"abstract_only"}).model_dump(mode="json")
    assert response["last_indexed_version_id"] == str(version)
    assert response["latest_version_access_level"] == "abstract_only"


def test_library_route_validates_and_forwards_citation_filters():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from app.ingestion.routes import router_for
    class Store:
        def list_documents(self,cursor,limit,q,status,*,publication_year=None,source_type=None,human_status=None):
            self.scope = (q,status,publication_year,source_type,human_status)
            return {"items":[],"next_cursor":None}
    store = Store()
    app = FastAPI()
    app.include_router(router_for(SimpleNamespace(store=store)))
    with TestClient(app) as client:
        args = dict(q="title",status="parsed",publication_year="2022",source_type="review",human_status="unknown")
        assert client.get("/api/v1/documents",params=args).status_code == 200
        assert store.scope == ("title","parsed",2022,"review","unknown")
        for field, value in (("publication_year","1599"),("source_type","paper"),("human_status","yes")):
            assert client.get("/api/v1/documents", params={**args,field:value}).status_code == 422
