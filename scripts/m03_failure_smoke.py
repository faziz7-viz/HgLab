"""Exercise failure/retry HTTP routes against an isolated real-Postgres workspace.

Stop the continuous worker first. Network failure is deliberately injected once;
the successful retry then acquires the actual licensed P06 source. Blank PDF and
unsupported upload are original synthetic fixtures, never research evidence.
"""
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from app.config import Settings
from app.main import create_app
from app.ingestion.acquire import acquire_url
from app.ingestion.catalog import first_source
from app.ingestion.contracts import IngestionError
from app.ingestion.service import IngestionService


def main():
    with TemporaryDirectory(prefix="m03-acceptance-") as directory:
        settings = Settings(workspace_id=uuid4(), langsmith_enabled=False, artifact_dir=Path(directory))
        service = IngestionService(settings)
        service.store.initialize()
        report = {"checked_at": datetime.now(timezone.utc).isoformat(), "method": "FastAPI HTTP TestClient, real PostgreSQL, isolated disposable workspace; one deliberately injected fetch failure; successful retry uses real HTTPS source", "fixture_label": "Illustrative — not research evidence", "tracing": "disabled in this isolated check"}
        try:
            with TestClient(create_app(settings=settings, ingestion=service)) as client:
                def submit(body, data=None):
                    headers = {"Idempotency-Key": str(uuid4())}
                    if data is None:
                        return client.post("/api/v1/documents", json=body, headers=headers)
                    return client.post("/api/v1/documents", data={"metadata": json.dumps(body)}, files={"file": ("illustrative.pdf", data, "application/pdf")}, headers=headers)

                accepted = submit({"kind": "preset", "preset_id": "hsd17b13-first"})
                assert accepted.status_code == 202
                job_id = accepted.json()["job_id"]
                def unavailable(*args):
                    raise IngestionError("FETCH_FAILED", True)
                service.fetcher = unavailable
                assert service.process_next()
                failed = client.get(f"/api/v1/jobs/{job_id}").json()
                assert failed["status"] == "failed" and failed["retryable"] and failed["attempt"] == 1
                assert client.post(f"/api/v1/jobs/{job_id}/retry").status_code == 200
                service.fetcher = acquire_url
                assert service.process_next()
                recovered = client.get(f"/api/v1/jobs/{job_id}").json()
                assert recovered["status"] == "succeeded" and recovered["attempt"] == 2 and recovered["document_id"] == failed["document_id"]
                report["failed_retry_success"] = {"status": "passed", "job_id": job_id, "failed_attempt": 1, "successful_attempt": 2, "same_document": True}

                upload = first_source().model_dump(mode="json")
                upload.update(kind="upload", metadata={"title": "Illustrative — not research evidence: blank PDF acceptance fixture"}, source_url="https://example.org/illustrative-test-fixture")
                upload["rights"] = {"license_label": "Original test fixture", "evidence_url": "https://example.org/illustrative-test-fixture", "statement": "Original blank PDF generated only for isolated acceptance testing; not a public paper.", "reuse_permitted": True}
                rejected = submit(upload, b"unsupported file content")
                assert rejected.status_code == 415 and rejected.json()["code"] == "UNSUPPORTED_TYPE"
                pdf = BytesIO(); writer = PdfWriter(); writer.add_blank_page(100, 100); writer.write(pdf)
                accepted = submit(upload, pdf.getvalue())
                assert accepted.status_code == 202 and service.process_next()
                blank = client.get("/api/v1/jobs/" + accepted.json()["job_id"]).json()
                assert blank["status"] == "quarantined" and not blank["retryable"]
                spans = client.get(f'/api/v1/documents/{blank["document_id"]}/spans', params={"version_id": blank["version_id"]}).json()
                assert spans["items"] == []
                report["unsupported_and_blank_pdf"] = {"status": "passed", "unsupported_http": 415, "blank_state": "quarantined", "usable_spans": 0}

                identifier = submit({"kind": "identifier", "metadata": {"doi": "10.1234/illustrative-unresolved"}})
                assert identifier.status_code == 202 and service.process_next()
                job = client.get("/api/v1/jobs/" + identifier.json()["job_id"]).json()
                detail = client.get("/api/v1/documents/" + job["document_id"]).json()
                assert job["status"] == "needs_review" and detail["document"]["identity_status"] == "unverified"
                assert detail["versions"][0]["access_level"] == "metadata_only"
                report["identifier_only"] = {"status": "passed", "coverage": "metadata_only", "identity": "unverified"}
            report["status"] = "passed"
            (ROOT / ".local" / "m03-failure-smoke.json").write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report))
        finally:
            with service.store.connect() as connection:
                connection.execute("DELETE FROM ingestion_workspaces WHERE id=%s", (settings.workspace_id,))
            service.tracer.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"M03 failure verification did not pass ({type(error).__name__}); raw details suppressed.")
        sys.exit(1)
