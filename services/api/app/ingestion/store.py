"""Workspace-scoped durable records; source publication is one transaction."""
import json
from hashlib import sha256
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from psycopg.types.json import Jsonb

from app.persistence import PostgresStore
from app.ingestion.contracts import CurrentMetadata, IngestionError, MetadataCorrection, PARSER_VERSION, PUBLICATION_NOTICES
from app.ingestion.responses import LookupPreview

MESSAGES = {
    "METADATA_REVISION_CONFLICT":"Source metadata changed. Refresh the document and review the current revision.",
    "METADATA_IDENTITY_CONFLICT":"This identifier belongs to another source in this workspace.",
    "REMOVAL_CONFLICT":"The displayed source version has changed. Reopen its details before confirming removal.",
    "CHUNK_NOT_ELIGIBLE":"This source version needs parsed text, recorded reuse rights, and no known affected publication status before chunking.",
    "CHUNK_SOURCE_INVALID":"The saved source text or its provenance could not be verified. Review the source version before chunking.",
    "CHUNK_LIMIT_EXCEEDED":"This source exceeds the local chunk-preview limits.",
    "CHUNK_UNAVAILABLE":"The chunk preview is unavailable. Retry the request.",
    "LOOKUP_UNSUPPORTED":"Paste a DOI, PubMed, PMC, Europe PMC, or Springer article link.",
    "LOOKUP_NOT_FOUND":"No exact paper record was found. Check the identifier or use manual intake.",
    "LOOKUP_AMBIGUOUS":"More than one matching paper record was found. Try its PubMed or PMC link.",
    "LOOKUP_UNAVAILABLE":"The paper metadata provider is unavailable. Retry lookup or use manual intake.",
    "LOOKUP_EXPIRED":"This paper preview expired or is unavailable. Look up the link again before importing.",
    "LOOKUP_MISMATCH":"The submitted source, identifiers, or rights differ from the paper preview. Look up the link again.",
    "INVALID_REQUEST":"Check the import fields and public-source information.",
    "INVALID_ORIGIN":"Submit imports from this local application.",
    "IDEMPOTENCY_CONFLICT":"This request key was already used for different import content.",
    "NOT_FOUND":"The requested source or job is unavailable in this workspace.",
    "RETRY_NOT_ALLOWED":"This job cannot be retried. Check its warnings or submit a corrected source.",
    "DATABASE_UNAVAILABLE":"The local database is unavailable.",
    "URL_NOT_ALLOWED":"Use an approved public HTTPS source address.",
    "FETCH_FAILED":"The public source could not be downloaded. You may retry this job.",
    "TOO_LARGE":"The source exceeds the 25 MB import limit.",
    "UNSUPPORTED_TYPE":"Only supported research XML and readable PDF sources can be parsed.",
    "UNREADABLE_SOURCE":"No usable text was extracted. The source is quarantined; OCR is not enabled.",
    "PARSE_FAILED":"The source could not be safely parsed and is quarantined.",
    "SECRET_CONTENT":"Secret-looking content was rejected. Use only public research material.",
    "METADATA_CONFLICT":"Source identifiers or metadata disagree. Review is required; earlier versions were preserved.",
    "RIGHTS_REVIEW_REQUIRED":"Reuse evidence and the source license require review.",
    "WORKER_FAILED":"Import processing stopped safely. Retry is available within the attempt limit.",
}


def wire(value):
    def encode(item):
        if isinstance(item,datetime):
            if item.tzinfo is None or item.utcoffset() is None:
                raise ValueError("A timezone-aware timestamp is required")
            return item.astimezone(timezone.utc).isoformat().replace("+00:00","Z")
        return str(item)
    return json.loads(json.dumps(value,default=encode))


class IngestionStore(PostgresStore):
    def __init__(self,settings):
        super().__init__(settings)
        self.artifact_dir=settings.artifact_dir
        self.index_name=settings.pinecone_index_name

    def initialize(self):
        with self.connect() as connection:
            connection.execute(Path(__file__).with_name("schema.sql").read_text())
            prior=connection.execute("SELECT 1 FROM ingestion_workspaces WHERE id=%s",(self._workspace,)).fetchone()
            connection.execute("INSERT INTO ingestion_workspaces(id,name) VALUES(%s,'Local research workspace') ON CONFLICT DO NOTHING",(self._workspace,))

            # Bind the root on first ownership only. Pre-M16 workspace rows may
            # have used an unknown earlier root and remain conservative.
            from .artifacts import ArtifactStore
            if prior and not connection.execute("SELECT 1 FROM source_artifact_roots WHERE workspace_id=%s",(self._workspace,)).fetchone():
                connection.execute("INSERT INTO source_artifact_roots VALUES (%s,'unknown') ON CONFLICT DO NOTHING",(self._workspace,))
            root=ArtifactStore(self.artifact_dir).root_hash()
            connection.execute("INSERT INTO source_artifact_roots(workspace_id,root_hash) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                               (self._workspace,root))

    def artifact_root_hash(self):
        from .artifacts import ArtifactStore
        return ArtifactStore(self.artifact_dir).root_hash()

    def _lock(self, connection):
        connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",(str(self._workspace),))

    @contextmanager
    def artifact_publication(self, job_id=None):
        # A new reference must become durable before last-reference cleanup runs.
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m16-artifact-publication'))")
            if job_id and not c.execute("SELECT d.id FROM documents d JOIN ingestion_jobs j ON "
                    "(j.workspace_id,j.document_id)=(d.workspace_id,d.id) WHERE j.workspace_id=%s AND j.id=%s "
                    "AND d.state<>'removed' AND (j.artifact_root_hash IS NULL OR j.artifact_root_hash=%s) FOR SHARE OF d", (self._workspace,job_id,self.artifact_root_hash())).fetchone():
                raise IngestionError("NOT_FOUND")
            yield

    def save_lookup(self, preview):
        with self.connect() as c:
            c.execute("INSERT INTO source_lookups(id,workspace_id,expires_at,payload) VALUES(%s,%s,%s,%s)",
                (preview.lookup_id,self._workspace,preview.expires_at,Jsonb(preview.model_dump(mode="json"))))

    def lookup(self, lookup_id):
        with self.connect() as c:
            row=c.execute("SELECT payload FROM source_lookups WHERE id=%s AND workspace_id=%s AND expires_at>now()",(lookup_id,self._workspace)).fetchone()
            if not row: raise IngestionError("LOOKUP_EXPIRED")
            return LookupPreview.model_validate(row["payload"])

    def accept(self, payload, input_hash, key, enabled):
        with self.connect() as c:
            self._lock(c)
            old=c.execute("SELECT * FROM ingestion_request_keys WHERE workspace_id=%s AND key=%s",(self._workspace,key)).fetchone()
            if old and old["input_hash"]!=input_hash:
                raise IngestionError("IDEMPOTENCY_CONFLICT")
            if old and not c.execute("SELECT 1 FROM ingestion_jobs j JOIN documents d ON (d.workspace_id,d.id)=(j.workspace_id,j.document_id) "
                    "WHERE j.workspace_id=%s AND j.id=%s AND d.state<>'removed'",(self._workspace,old["job_id"])).fetchone():
                raise IngestionError("NOT_FOUND")
            row=c.execute("SELECT * FROM ingestion_jobs WHERE workspace_id=%s AND input_hash=%s",(self._workspace,input_hash)).fetchone()
            reused_request = row is not None
            if not row:
                doc_id,job_id=uuid4(),uuid4()
                c.execute("INSERT INTO documents(id,workspace_id,metadata,identity_status,state) VALUES(%s,%s,%s,'unverified','received')",(doc_id,self._workspace,Jsonb(payload["input"]["metadata"])))
                row=c.execute("INSERT INTO ingestion_jobs(id,workspace_id,document_id,input_hash,payload,trace_id,trace_delivery_status,artifact_root_hash) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",(job_id,self._workspace,doc_id,input_hash,Jsonb(payload),uuid4(),"pending" if enabled else "disabled",self.artifact_root_hash())).fetchone()
            c.execute("INSERT INTO ingestion_request_keys(workspace_id,key,input_hash,job_id) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",(self._workspace,key,input_hash,row["id"]))
            return {"document_id":str(row["document_id"]),"job_id":str(row["id"]),"status":row["status"],"status_url":f'/api/v1/jobs/{row["id"]}',"reused_request":reused_request}

    def claim(self):
        with self.connect() as c:
            row=c.execute("SELECT * FROM ingestion_jobs WHERE workspace_id=%s AND status IN ('received','running') ORDER BY created_at,id LIMIT 1 FOR UPDATE",(self._workspace,)).fetchone()
            if not row:
                return None
            c.execute("UPDATE ingestion_events SET status='interrupted',ended_at=now() WHERE job_id=%s AND workspace_id=%s AND status='running'",(row["id"],self._workspace))
            if row["attempt"]>=3:
                terminal=c.execute("UPDATE ingestion_jobs SET status='failed',retryable=false,error_code='WORKER_FAILED',completed_at=now() WHERE id=%s AND workspace_id=%s RETURNING *",(row["id"],self._workspace)).fetchone()
                c.execute("UPDATE documents SET state='failed',warnings=%s WHERE id=%s AND workspace_id=%s AND latest_version_id IS NULL AND state<>'removed'",(Jsonb([MESSAGES["WORKER_FAILED"]]),row["document_id"],self._workspace))
                return terminal
            return c.execute("UPDATE ingestion_jobs SET status='running',attempt=attempt+1,retryable=false,error_code=NULL WHERE id=%s AND workspace_id=%s RETURNING *",(row["id"],self._workspace)).fetchone()

    def checkpoint(self, job_id, stage, checkpoint):
        with self.connect() as c:
            c.execute("UPDATE ingestion_jobs SET stage=%s,checkpoint=%s WHERE id=%s AND workspace_id=%s",(stage,Jsonb(checkpoint),job_id,self._workspace))

    def event_start(self, job_id, stage):
        event=uuid4()
        with self.connect() as c:
            c.execute("INSERT INTO ingestion_events(id,workspace_id,job_id,stage,status) VALUES(%s,%s,%s,%s,'running')",(event,self._workspace,job_id,stage))
        return event

    def event_end(self, event, error=None):
        with self.connect() as c:
            c.execute("UPDATE ingestion_events SET status=%s,error_code=%s,ended_at=now(),elapsed_ms=GREATEST(0,(EXTRACT(EPOCH FROM(now()-started_at))*1000)::integer) WHERE id=%s AND workspace_id=%s",("failed" if error else "succeeded",error,event,self._workspace))

    def fail(self, job_id, code, retryable, status="failed"):
        with self.connect() as c:
            row=c.execute("UPDATE ingestion_jobs SET status=%s,error_code=%s,retryable=%s AND attempt<3,completed_at=now() WHERE id=%s AND workspace_id=%s AND EXISTS (SELECT 1 FROM documents d WHERE (d.workspace_id,d.id)=(ingestion_jobs.workspace_id,ingestion_jobs.document_id) AND d.state<>'removed') RETURNING document_id",(status,code,retryable,job_id,self._workspace)).fetchone()
            if not row: return
            c.execute("UPDATE documents SET state=%s,warnings=%s WHERE id=%s AND workspace_id=%s AND latest_version_id IS NULL AND state<>'removed'",(status,Jsonb([MESSAGES.get(code,MESSAGES['WORKER_FAILED'])]),row["document_id"],self._workspace))

    def _retain_head_with_notice(self, c, document_id, current, incoming, revision, origin):
        """Retain the existing citation and annotations, applying any stronger publication notice."""
        previous = current["metadata"]
        previous_id = current["metadata_revision_id"]
        severity = PUBLICATION_NOTICES.get(incoming.get("publication_status"), 0)
        if severity <= PUBLICATION_NOTICES.get(previous.get("publication_status"), 0):
            return previous, previous_id

        effective = {**previous, **{field: incoming.get(field) for field in
                     ("publication_status", "status_checked_at", "status_check_note")}}
        effective_id = uuid4()
        kind = "observed_notice_on_correction" if current["kind"] in {
            "local_metadata_correction", "observed_notice_on_correction"} else "observed_publication_notice"
        provenance = {"kind": kind, "previous_metadata_revision_id": str(previous_id), **origin}
        c.execute("INSERT INTO document_metadata_revisions(id,workspace_id,document_id,revision,metadata,provenance) "
                  "VALUES(%s,%s,%s,%s,%s,%s)", (effective_id,self._workspace,document_id,revision,Jsonb(effective),Jsonb(provenance)))
        c.execute("UPDATE documents SET metadata=%s,metadata_revision_id=%s WHERE workspace_id=%s AND id=%s",
                  (Jsonb(effective),effective_id,self._workspace,document_id))
        return effective, effective_id

    def publish(self, job, parsed, checkpoint, metadata, provenance, rights, review_code=None, quarantined=False):
        status="quarantined" if quarantined else "needs_review" if review_code else "succeeded"
        doc_state="parsed" if status=="succeeded" else status
        with self.connect() as c:
            self._lock(c)
            doc_id=job["document_id"]
            if not c.execute("SELECT id FROM documents WHERE workspace_id=%s AND id=%s AND state<>'removed' FOR UPDATE",
                             (self._workspace,doc_id)).fetchone():
                raise IngestionError("NOT_FOUND")
            def conflicts_with(other, exact_artifact=False):
                conflicts=[key for key in ("doi","pmid","pmcid") if metadata.get(key) and other.get(key) and metadata[key]!=other[key]]
                if exact_artifact:
                    if metadata.get("publication_year") and other.get("publication_year") and metadata["publication_year"]!=other["publication_year"]:
                        conflicts.append("publication_year")
                    if metadata.get("title") and other.get("title") and " ".join(metadata["title"].lower().split())!=" ".join(other["title"].lower().split()):
                        conflicts.append("title")
                return conflicts

            def link_document(target):
                nonlocal doc_id
                if target==doc_id:
                    return
                c.execute("UPDATE ingestion_jobs SET document_id=%s WHERE id=%s AND workspace_id=%s",(target,job["id"],self._workspace))
                c.execute("DELETE FROM documents WHERE id=%s AND workspace_id=%s AND latest_version_id IS NULL AND state<>'removed'",(doc_id,self._workspace))
                doc_id=target

            # Compare identity with the pinned version, never its mutable current view.
            same_bytes=c.execute("SELECT * FROM document_versions WHERE workspace_id=%s AND content_hash=%s AND parser_version=%s AND EXISTS (SELECT 1 FROM documents d WHERE (d.workspace_id,d.id)=(document_versions.workspace_id,document_versions.document_id) AND d.state<>'removed') ORDER BY (payload->>'parse_status'='parsed') DESC,created_at,id",(self._workspace,checkpoint["content_hash"],PARSER_VERSION)).fetchall()
            compatible=[version for version in same_bytes if not conflicts_with(version["payload"]["metadata"],exact_artifact=True)]
            reusable=None
            associated=False
            if same_bytes and review_code!="METADATA_CONFLICT":
                if not compatible or len({version["document_id"] for version in compatible})>1:
                    provenance["conflicts"].extend(sorted({key for version in same_bytes for key in conflicts_with(version["payload"]["metadata"],exact_artifact=True)} or {"multiple_documents"}))
                    review_code="METADATA_CONFLICT"; status=doc_state="needs_review" if not quarantined else "quarantined"
                else:
                    existing=compatible[0]
                    link_document(existing["document_id"])
                    associated=True
                    # Review/quarantine outcomes can never satisfy a successful import.
                    reusable=next((version for version in compatible if
                        (doc_state=="parsed" and version["payload"]["parse_status"]=="parsed") or
                        (quarantined and version["payload"]["parse_status"]=="quarantined")),None)
            # Rights review and missing text do not create a second publication.
            # Conflicting IDs always block association, including canonical-URL matches.
            if not associated and review_code!="METADATA_CONFLICT":
                matches=c.execute("SELECT * FROM documents WHERE workspace_id=%s AND id<>%s AND state<>'removed' AND latest_version_id IS NOT NULL AND ((%s::text IS NOT NULL AND metadata->>'doi'=%s) OR (%s::text IS NOT NULL AND metadata->>'pmid'=%s) OR (%s::text IS NOT NULL AND metadata->>'pmcid'=%s) OR (%s::text IS NOT NULL AND metadata->>'canonical_url'=%s))",(self._workspace,doc_id,metadata.get("doi"),metadata.get("doi"),metadata.get("pmid"),metadata.get("pmid"),metadata.get("pmcid"),metadata.get("pmcid"),metadata.get("canonical_url"),metadata.get("canonical_url"))).fetchall()
                if matches:
                    candidate=matches[0]
                    conflicts=conflicts_with(candidate["metadata"])
                    if len(matches)>1 or conflicts:
                        provenance["conflicts"].extend(conflicts or ["multiple_documents"])
                        review_code="METADATA_CONFLICT"; status=doc_state="needs_review" if not quarantined else "quarantined"
                    else:
                        link_document(candidate["id"])
            revision=c.execute("SELECT COALESCE(MAX(revision),0)+1 AS n FROM document_metadata_revisions WHERE document_id=%s AND workspace_id=%s",(doc_id,self._workspace)).fetchone()["n"]
            current = c.execute("SELECT v.payload,d.metadata,d.metadata_revision_id,d.identity_status,m.provenance->>'kind' AS kind "
                                "FROM documents d LEFT JOIN document_versions v ON v.id=d.latest_version_id "
                                "LEFT JOIN document_metadata_revisions m ON m.id=d.metadata_revision_id "
                                "WHERE d.id=%s AND d.workspace_id=%s", (doc_id,self._workspace)).fetchone()
            if reusable:
                # Byte reuse never suppresses a later publication-status check.
                self._retain_head_with_notice(c,doc_id,current,metadata,revision,
                    {"ingestion_job_id":str(job["id"]), "reused_version_id":str(reusable["id"])})
                error=job.get("quarantine_code") if quarantined else review_code
                c.execute("UPDATE ingestion_jobs SET version_id=%s,duplicate=true,status=%s,stage='published',error_code=%s,"
                          "retryable=false,completed_at=now() WHERE id=%s AND workspace_id=%s",
                          (reusable["id"],status,error,job["id"],self._workspace))
                return
            meta_id,version_id=uuid4(),uuid4()
            warnings=list(parsed.warnings)
            if review_code: warnings.append(MESSAGES[review_code])
            if quarantined: warnings.append(MESSAGES.get(job.get("quarantine_code"),MESSAGES['UNREADABLE_SOURCE']))
            rights_status=provenance.get("rights",{}).get("status") or ("review_required" if review_code=="RIGHTS_REVIEW_REQUIRED" else "recorded")
            version={"id":str(version_id),"workspace_id":str(self._workspace),"document_id":str(doc_id),"content_hash":checkpoint["content_hash"],"artifact_uri":"sha256:"+checkpoint["content_hash"],"acquired_at":checkpoint["acquired_at"],"source_url":checkpoint.get("source_url"),"access_level":parsed.coverage,"rights":rights,"rights_status":rights_status,"parser_version":PARSER_VERSION,"parse_status":doc_state,"warnings":warnings,"supplements":[s.model_dump() for s in parsed.supplements],"metadata_revision_id":str(meta_id),"metadata":metadata,"metadata_provenance":provenance,"parsed_artifact_hash":checkpoint.get("raw_text_hash"),"raw_text_hash":checkpoint.get("raw_text_hash"),"normalized_artifact_hash":checkpoint.get("normalized_text_hash")}
            c.execute("INSERT INTO document_metadata_revisions(id,workspace_id,document_id,revision,metadata,provenance) VALUES(%s,%s,%s,%s,%s,%s)",(meta_id,self._workspace,doc_id,revision,Jsonb(metadata),Jsonb(provenance)))
            c.execute("INSERT INTO document_versions(id,workspace_id,document_id,metadata_revision_id,content_hash,parser_version,payload,artifact_root_hash) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",(version_id,self._workspace,doc_id,meta_id,checkpoint["content_hash"],PARSER_VERSION,Jsonb(version),job.get("artifact_root_hash")))
            for ordinal,span in enumerate(parsed.spans if not quarantined else []):
                span_id=uuid4(); payload=span.model_dump()
                payload.update(id=str(span_id),workspace_id=str(self._workspace),document_version_id=str(version_id),parsed_artifact_hash=checkpoint["raw_text_hash"])
                c.execute("INSERT INTO source_spans(id,workspace_id,document_version_id,ordinal,payload) VALUES(%s,%s,%s,%s,%s)",(span_id,self._workspace,version_id,ordinal,Jsonb(payload)))
            def quality(version):
                return {"full_text":3,"abstract_only":2,"metadata_only":1}[version["access_level"]] if version["parse_status"]=="parsed" else 0
            retain_best=current and current["payload"] and quality(current["payload"])>quality(version)
            current_notice = current["metadata_revision_id"] is not None and current["metadata"].get("publication_status") in PUBLICATION_NOTICES
            corrected = current["kind"] in {"local_metadata_correction", "observed_notice_on_correction"}
            if retain_best or corrected or current_notice:
                # The new version keeps its observed citation, even when the preferred
                # text or reviewed metadata head remains the previous one.
                metadata,meta_id = self._retain_head_with_notice(c,doc_id,current,metadata,revision+1,
                    {"source_revision_id":str(meta_id)})
            if not retain_best:
                extracted_identity = job["payload"]["input"]["kind"] in {"url","upload"} and not quarantined and bool(parsed.metadata.doi or parsed.metadata.pmid or parsed.metadata.pmcid)
                identity="needs_review" if review_code=="METADATA_CONFLICT" else "verified" if extracted_identity else "unverified"
                if corrected or current_notice:
                    identity = current["identity_status"]
                c.execute("UPDATE documents SET metadata=%s,identity_status=%s,state=%s,warnings=%s,latest_version_id=%s,metadata_revision_id=%s WHERE id=%s AND workspace_id=%s",(Jsonb(metadata),identity,doc_state,Jsonb(warnings),version_id,meta_id,doc_id,self._workspace))
            error=job.get("quarantine_code") if quarantined else review_code
            c.execute("UPDATE ingestion_jobs SET version_id=%s,status=%s,stage='published',error_code=%s,retryable=false,completed_at=now() WHERE id=%s AND workspace_id=%s",(version_id,status,error,job["id"],self._workspace))

    def correct_metadata(self, document_id, correction: MetadataCorrection, key):
        workspace = self._workspace
        request = {"document_id": str(document_id), **correction.model_dump(mode="json")}
        request_hash = sha256(json.dumps(request, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        expected = correction.expected_metadata_revision_id
        metadata = correction.metadata.model_dump(mode="json")
        with self.connect() as c:
            # Same ordering as ingest publication and withdrawal. Serializing the
            # workspace also protects against concurrent identifier/key collisions.
            self._lock(c)
            document = c.execute(
                "SELECT metadata,metadata_revision_id,identity_status FROM documents "
                "WHERE workspace_id=%s AND id=%s AND state<>'removed' FOR UPDATE",
                (workspace, document_id),
            ).fetchone()
            if not document:
                raise IngestionError("NOT_FOUND")
            previous = c.execute(
                "SELECT id, correction_hash FROM document_metadata_revisions WHERE workspace_id=%s AND correction_key=%s",
                (workspace, key),
            ).fetchone()
            if previous:
                if previous["correction_hash"] != request_hash:
                    raise IngestionError("IDEMPOTENCY_CONFLICT")
                return {"document_id":document_id, "previous_metadata_revision_id":expected,
                        "metadata_revision_id":previous["id"]}
            if document["metadata_revision_id"] != expected:
                raise IngestionError("METADATA_REVISION_CONFLICT")

            old = CurrentMetadata.model_validate(document["metadata"]).model_dump(mode="json")
            if old == metadata:
                raise IngestionError("INVALID_REQUEST")
            check_fields = ("publication_status", "status_checked_at", "status_check_note")
            if any(metadata[field] != old[field] for field in check_fields):
                checked = correction.metadata.status_checked_at
                note = correction.metadata.status_check_note
                if correction.metadata.publication_status == "not_checked":
                    if checked is not None or note is not None:
                        raise IngestionError("INVALID_REQUEST")
                elif checked is None or checked.utcoffset() is None or not note:
                    raise IngestionError("INVALID_REQUEST")

            identity_fields = ("doi", "pmid", "pmcid", "canonical_url")
            changed = [field for field in identity_fields if metadata[field] != old[field]]
            for field in changed:
                if metadata[field] and c.execute(
                    "SELECT 1 FROM documents WHERE workspace_id=%s AND id<>%s AND state<>'removed' "
                    "AND metadata->>%s=%s LIMIT 1", (workspace, document_id, field, metadata[field]),
                ).fetchone():
                    raise IngestionError("METADATA_IDENTITY_CONFLICT")
            revision_id = uuid4()
            provenance = {"kind":"local_metadata_correction", "reason":correction.reason,
                          "previous_metadata_revision_id":str(expected)}
            c.execute(
                "INSERT INTO document_metadata_revisions(id, workspace_id, document_id, revision, metadata, provenance, "
                "correction_key, correction_hash) SELECT %s,%s,%s,COALESCE(MAX(revision),0)+1,%s,%s,%s,%s "
                "FROM document_metadata_revisions WHERE workspace_id=%s AND document_id=%s",
                (revision_id, workspace, document_id, Jsonb(metadata), Jsonb(provenance), key, request_hash,
                 workspace, document_id),
            )
            identity_status = "unverified" if changed and document["identity_status"] == "verified" else document["identity_status"]
            c.execute("UPDATE documents SET metadata=%s,metadata_revision_id=%s,identity_status=%s "
                      "WHERE workspace_id=%s AND id=%s", (Jsonb(metadata), revision_id, identity_status, workspace, document_id))
            return {"document_id":document_id, "previous_metadata_revision_id":expected,
                    "metadata_revision_id":revision_id}

    def _document_rows(self, c, predicates, parameters, limit):
        # Standalone ingestion and dense-only installations are supported before
        # the next indexing schema is installed. Inspect schema names, never providers.
        installed = c.execute("SELECT to_regclass('dense_snapshot_states') IS NOT NULL AS dense, "
                              "to_regclass('hybrid_snapshot_states') IS NOT NULL AS hybrid").fetchone()
        page = """SELECT d.*, v.payload->>'access_level' AS latest_version_access_level,
                    (SELECT j.id FROM ingestion_jobs j WHERE (j.workspace_id,j.document_id)=(d.workspace_id,d.id)
                     ORDER BY j.created_at DESC,j.id DESC LIMIT 1) AS latest_job_id
                  FROM documents d LEFT JOIN document_versions v
                    ON (v.workspace_id,v.document_id,v.id)=(d.workspace_id,d.id,d.latest_version_id)
                  WHERE d.workspace_id=%s AND d.state<>'removed' AND """
        page += " AND ".join(predicates) + " ORDER BY d.id LIMIT %s"
        params = [self._workspace, *parameters, limit]
        if not installed['dense']:
            return c.execute("SELECT page.*, 'not_started' AS indexing_status, NULL::uuid AS last_indexed_version_id "
                             "FROM (" + page + ") AS page ORDER BY page.id", params).fetchall()

        from app.retrieval.providers import CONFIG
        from app.retrieval.lexical import LEXICAL_CONFIG_HASH
        if installed['hybrid']:
            hybrid = """SELECT h.workspace_id,h.dense_snapshot_id,h.id,hs.status,h.frozen->>'lexical_config_hash' AS lexical_hash,
                            COALESCE((SELECT max((event->>'ended_at')::timestamptz)
                                      FROM jsonb_array_elements(hs.payload->'events') event
                                      WHERE event->>'stage'='finalize' AND event->>'status'='succeeded'),
                                     CASE WHEN hs.status='ready' THEN h.created_at END) AS completed_at
                         FROM hybrid_snapshots h JOIN hybrid_snapshot_states hs
                           ON (hs.workspace_id,hs.snapshot_id)=(h.workspace_id,h.id)"""
        else:
            hybrid = """SELECT NULL::uuid AS workspace_id,NULL::uuid AS dense_snapshot_id,NULL::uuid AS id,
                               NULL::text AS status,NULL::text AS lexical_hash,NULL::timestamptz AS completed_at WHERE false"""
        # The page and its index receipts are read in one PostgreSQL snapshot.
        # A successful historical finalization remains visible after revocation.
        return c.execute("""
            WITH page AS MATERIALIZED (""" + page + """), hybrid AS (""" + hybrid + """),
            attempts AS (
              SELECT m.document_id,m.version_id,s.id AS dense_id,h.id AS hybrid_id,
                     ds.status AS dense_status,h.status AS hybrid_status,h.completed_at,
                     (m.version_id=d.latest_version_id AND m.metadata_revision_id=d.metadata_revision_id
                      AND d.state='parsed' AND s.index_name IS NOT DISTINCT FROM %s AND s.frozen->'config'=%s
                      AND (h.id IS NULL OR h.lexical_hash=%s)
                      AND NOT EXISTS (
                        SELECT 1 FROM dense_members peer JOIN documents source
                          ON (source.workspace_id,source.id)=(peer.workspace_id,peer.document_id)
                        JOIN document_versions pv ON (pv.workspace_id,pv.document_id,pv.id)=
                          (peer.workspace_id,peer.document_id,peer.version_id)
                        WHERE (peer.workspace_id,peer.snapshot_id)=(s.workspace_id,s.id)
                          AND (source.state<>'parsed' OR source.metadata_revision_id IS DISTINCT FROM peer.metadata_revision_id
                            OR source.metadata->>'publication_status'=ANY(%s)
                            OR pv.payload#>>'{metadata,publication_status}'=ANY(%s)))) AS current_pin
              FROM page d JOIN dense_members m ON (m.workspace_id,m.document_id)=(d.workspace_id,d.id)
              JOIN dense_snapshots s ON (s.workspace_id,s.id)=(m.workspace_id,m.snapshot_id)
              JOIN dense_snapshot_states ds ON (ds.workspace_id,ds.snapshot_id)=(s.workspace_id,s.id)
              LEFT JOIN hybrid h ON (h.workspace_id,h.dense_snapshot_id)=(s.workspace_id,s.id)
            ), readiness AS (
              SELECT document_id,
                CASE WHEN bool_or(current_pin AND dense_status='dense_ready' AND hybrid_status='ready') THEN 'indexed'
                     WHEN bool_or(current_pin AND (dense_status='indexing' OR
                          (dense_status='dense_ready' AND COALESCE(hybrid_status,'indexing')='indexing'))) THEN 'sync_pending'
                     WHEN bool_or(current_pin AND (dense_status='failed' OR
                          (dense_status='dense_ready' AND hybrid_status='failed'))) THEN 'failed'
                     ELSE 'sync_pending' END AS indexing_status,
                (array_agg(version_id ORDER BY completed_at DESC,dense_id DESC,hybrid_id DESC)
                   FILTER (WHERE completed_at IS NOT NULL))[1] AS last_indexed_version_id
              FROM attempts GROUP BY document_id
            )
            SELECT d.*,COALESCE(r.indexing_status,'not_started') AS indexing_status,r.last_indexed_version_id
            FROM page d LEFT JOIN readiness r ON r.document_id=d.id ORDER BY d.id
            """, [*params,self.index_name,Jsonb(CONFIG),LEXICAL_CONFIG_HASH,list(PUBLICATION_NOTICES),list(PUBLICATION_NOTICES)]).fetchall()

    def list_documents(self, cursor=None, limit=20, q="", status=None, *, publication_year=None, source_type=None, human_status=None):
        limit=max(1,min(limit,100))
        predicates, parameters = [], []
        if cursor is not None:
            predicates.append("d.id>%s")
            parameters.append(cursor)
        if q:
            predicates.append("(d.metadata->>'title' ILIKE %s OR d.metadata->>'doi' ILIKE %s)")
            parameters.extend(["%"+q+"%"] * 2)
        if status is not None:
            predicates.append("d.state=%s")
            parameters.append(status)
        if publication_year is not None:
            predicates.append("d.metadata->'publication_year'=%s")
            parameters.append(Jsonb(publication_year))
        for field, value in (("source_type",source_type), ("human_status",human_status)):
            if value is not None:
                predicates.append("COALESCE(d.metadata->>'"+field+"','unknown')=%s")
                parameters.append(value)
        with self.connect() as c:
            rows = self._document_rows(c, predicates or ["TRUE"], parameters, limit+1)
            return {"items":wire(rows[:limit]),"next_cursor":str(rows[limit-1]["id"]) if len(rows)>limit else None}

    def detail(self, document_id):
        with self.connect() as c:
            rows = self._document_rows(c, ["d.id=%s"], [document_id], 1)
            if not rows: return None
            versions=c.execute("SELECT payload FROM document_versions WHERE document_id=%s AND workspace_id=%s ORDER BY created_at DESC,id",(document_id,self._workspace)).fetchall()
            return {"document":wire(rows[0]),"versions":[v["payload"] for v in versions]}

    def spans(self, document_id, version_id, cursor=None, limit=20):
        limit=max(1,min(limit,100))
        with self.connect() as c:
            version=c.execute("SELECT v.id FROM document_versions v JOIN documents d ON (d.workspace_id,d.id)=(v.workspace_id,v.document_id) WHERE v.id=%s AND v.document_id=%s AND v.workspace_id=%s AND d.state<>'removed' ",(version_id,document_id,self._workspace)).fetchone()
            if not version: raise IngestionError("NOT_FOUND")
            rows=c.execute("SELECT ordinal,payload FROM source_spans WHERE document_version_id=%s AND workspace_id=%s AND ordinal>%s ORDER BY ordinal LIMIT %s",(version_id,self._workspace,int(cursor) if cursor is not None else -1,limit+1)).fetchall()
            return {"items":[r["payload"] for r in rows[:limit]],"next_cursor":str(rows[limit-1]["ordinal"]) if len(rows)>limit else None}

    def span(self, span_id):
        with self.connect() as c:
            row=c.execute("SELECT s.payload FROM source_spans s JOIN document_versions v ON v.id=s.document_version_id JOIN documents d ON (d.workspace_id,d.id)=(s.workspace_id,v.document_id) WHERE s.id=%s AND s.workspace_id=%s AND d.state<>'removed' ",(span_id,self._workspace)).fetchone()
            return row["payload"] if row else None

    def job(self, job_id, private=False):
        with self.connect() as c:
            row=c.execute("SELECT * FROM ingestion_jobs WHERE id=%s AND workspace_id=%s",(job_id,self._workspace)).fetchone()
            if not row: return None
            if private: return row
            events=c.execute("SELECT id,stage,status,started_at,ended_at,elapsed_ms,error_code FROM ingestion_events WHERE job_id=%s AND workspace_id=%s ORDER BY started_at,id",(job_id,self._workspace)).fetchall()
            result={key:row[key] for key in ("id","document_id","status","stage","attempt","retryable","error_code","trace_id","trace_delivery_status","duplicate","version_id")}
            result.update(max_attempts=3,error_message=MESSAGES.get(row["error_code"]),events=events)
            return wire(result)

    def retry(self, job_id):
        with self.connect() as c:
            row=c.execute("UPDATE ingestion_jobs SET status='received',error_code=NULL,retryable=false,completed_at=NULL WHERE id=%s AND workspace_id=%s AND status='failed' AND retryable=true AND attempt<3 RETURNING id",(job_id,self._workspace)).fetchone()
            if not row:
                raise IngestionError("RETRY_NOT_ALLOWED" if self.job(job_id) else "NOT_FOUND")
        return self.job(job_id)

    def trace_delivery(self,job_id,delivery):
        with self.connect() as c:
            c.execute("UPDATE ingestion_jobs SET trace_delivery_status=%s WHERE id=%s AND workspace_id=%s",(delivery,job_id,self._workspace))
