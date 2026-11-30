import pytest
from pydantic import ValidationError


def models():
    from app.ingestion.contracts import ImportInput, SourceMetadata
    return ImportInput, SourceMetadata


def test_identifiers_normalize_without_inventing_missing_metadata():
    _, Metadata = models()
    value = Metadata(doi="https://doi.org/10.1007/S12072-021-10200-Y", pmcid="pmc8382644")
    assert value.doi == "10.1007/s12072-021-10200-y"
    assert value.pmcid == "PMC8382644"
    assert value.title is None and value.publication_year is None


def test_acquisition_requires_public_confirmation_and_rights():
    Input, _ = models()
    with pytest.raises(ValidationError):
        Input(kind="url", source_url="https://www.ebi.ac.uk/paper.xml")
    value = Input(kind="url", source_url="https://www.ebi.ac.uk/paper.xml", public_confirmed=True,
                  rights={"license_label":"CC-BY-4.0", "license_url":"https://creativecommons.org/licenses/by/4.0/", "evidence_url":"https://www.ebi.ac.uk/paper.xml", "reuse_permitted":True})
    assert value.kind == "url"


def test_identifier_and_abstract_intake_cannot_silently_become_full_text():
    Input, _ = models()
    assert Input(kind="identifier", metadata={"doi":"10.1007/s12072-021-10200-y"}).kind == "identifier"
    with pytest.raises(ValidationError):
        Input(kind="identifier", metadata={})
    with pytest.raises(ValidationError):
        Input(kind="abstract", abstract_text="", public_confirmed=True)


def test_unknown_fields_and_secret_looking_values_are_rejected():
    Input, Metadata = models()
    with pytest.raises(ValidationError):
        Input(kind="identifier", metadata={"doi":"10.1234/a"}, workspace_id="foreign")
    with pytest.raises(ValidationError):
        Metadata(title="A paper sk-proj-" + "A" * 40)


def test_correction_is_a_complete_explicit_replacement_and_import_cannot_assign_reviewed_scope():
    from uuid import uuid4
    from app.ingestion import contracts
    assert hasattr(contracts, "MetadataCorrection")
    metadata = contracts.CurrentMetadata(title="Fixture", variant_ids=["rsExample"]).model_dump(mode="json")
    correction = dict(expected_metadata_revision_id=str(uuid4()), reason="Checked source", metadata=metadata)
    assert contracts.MetadataCorrection.model_validate(correction).metadata.variant_ids == ["rsExample"]
    for invalid in ({"variant_ids":["test"]*21}, {"ancestries":["a\nb"]}, {"study_types":[" "]},
                    {"human_status": "unknown"}, {"target_ids":["sk-"+"A"*30]}):
        with pytest.raises(ValidationError):
            contracts.MetadataCorrection.model_validate({**correction, "metadata":{**metadata, **invalid}})
    with pytest.raises(ValidationError):
        contracts.MetadataCorrection.model_validate({**correction, "metadata":{"title":"Only this field"}})
    with pytest.raises(ValidationError):
        contracts.SourceMetadata(variant_ids=["rsExample"])


def test_metadata_correction_route_rejects_unsafe_or_incomplete_input_before_storage():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.ingestion.routes import router_for, import_error
    from app.ingestion.contracts import IngestionError
    from uuid import uuid4

    app = FastAPI()
    app.include_router(router_for(None))

    @app.exception_handler(IngestionError)
    def handle(_request, error):
        return import_error(error.code)

    client = TestClient(app)
    url = f"/api/v1/documents/{uuid4()}"
    key = {"Idempotency-Key": str(uuid4())}
    assert client.patch(url, json={}, headers={**key, "Origin":"https://elsewhere.example"}).status_code == 403
    result = client.patch(url, json={"reason":"M03_FAKE_SECRET_DO_NOT_SEND"}, headers=key)
    assert result.status_code == 422 and result.json()["code"] == "INVALID_REQUEST"
    assert "M03_FAKE_SECRET_DO_NOT_SEND" not in result.text
