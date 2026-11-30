from contextlib import nullcontext
import hashlib
import json
import logging
from datetime import datetime, timezone
from uuid import UUID

from .acquire import acquire_url
from .artifacts import ArtifactStore
from .catalog import first_source
from .contracts import ImportInput, IngestionError, MAX_BYTES, ParsedSource, ParsedSpan, SourceMetadata, SECRET
from .parse_worker import parse_isolated
from .lookup import lookup_paper, metadata_conflicts
from .store import IngestionStore
from app.observability import TraceRecorder

audit=logging.getLogger("evidence_lab.audit")


class IngestionService:
    def __init__(self, settings, fetcher=acquire_url, parser=parse_isolated, tracer=None, lookup_fetcher=acquire_url):
        self.settings=settings
        self.store=IngestionStore(settings)
        self.artifacts=ArtifactStore(settings.artifact_dir)
        self.fetcher=fetcher
        self.lookup_fetcher=lookup_fetcher
        self.parser=parser
        self.tracer=tracer or TraceRecorder(settings)

    def lookup(self, url):
        preview=lookup_paper(url,fetcher=self.lookup_fetcher)
        self.store.save_lookup(preview)
        return preview

    def _bind_lookup(self, body):
        preview=self.store.lookup(body.lookup_id)
        if body.kind not in {"url","identifier"}:
            raise IngestionError("LOOKUP_MISMATCH")
        for key in ("doi","pmid","pmcid","canonical_url","publication_status","status_checked_at","status_check_note","source_type"):
            if getattr(body.metadata,key)!=getattr(preview.metadata,key):
                raise IngestionError("LOOKUP_MISMATCH")
        if body.kind=="url" and (preview.availability!="full_text_candidate" or not preview.source_url or body.source_url!=preview.source_url):
            raise IngestionError("LOOKUP_MISMATCH")
        if body.kind=="identifier" and body.source_url not in (None,preview.source_url):
            raise IngestionError("LOOKUP_MISMATCH")
        if body.rights.model_dump(exclude={"reuse_permitted"})!=preview.rights.model_dump(exclude={"reuse_permitted"}):
            raise IngestionError("LOOKUP_MISMATCH")
        if body.kind=="identifier" and body.rights.reuse_permitted:
            raise IngestionError("LOOKUP_MISMATCH")
        return preview.model_dump(mode="json")

    def submit(self, body:ImportInput, key:str, upload:bytes|None=None):
        try: UUID(key)
        except (ValueError,TypeError): raise IngestionError("INVALID_REQUEST") from None
        lookup=self._bind_lookup(body) if body.lookup_id else None
        if body.kind=="preset": body=first_source()
        payload={"input":body.model_dump(mode="json")}
        if lookup: payload["lookup"]=lookup
        with self.store.artifact_publication() if body.kind=="upload" else nullcontext():
            if body.kind=="upload":
                if upload is None: raise IngestionError("INVALID_REQUEST")
                if len(upload)>MAX_BYTES: raise IngestionError("TOO_LARGE")
                if not upload.startswith(b"%PDF-"): raise IngestionError("UNSUPPORTED_TYPE")
                if SECRET.search(upload.decode("latin1")): raise IngestionError("SECRET_CONTENT")
                payload["upload_hash"]=self.artifacts.put(upload)
            elif upload is not None: raise IngestionError("INVALID_REQUEST")
            fingerprint=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
            return self.store.accept(payload,fingerprint,key,self.settings.langsmith_enabled)

    def _stage(self,job,stage,operation):
        event=self.store.event_start(job["id"],stage)
        try:
            result=operation()
        except Exception as error:
            self.store.event_end(event,error.code if isinstance(error,IngestionError) else "WORKER_FAILED")
            raise
        self.store.event_end(event)
        return result

    def _acquire(self,job,body,checkpoint):
        if body.kind=="url":
            data,media,url=self.fetcher(body.source_url,tuple(x.strip() for x in self.settings.import_allowed_hosts.split(",") if x.strip()))
        elif body.kind=="upload":
            data=self.artifacts.read(job["payload"]["upload_hash"]); media="application/pdf"; url=body.source_url
        else:
            data=(body.abstract_text or json.dumps(body.metadata.model_dump(mode="json"),sort_keys=True)).encode(); media="text/plain"; url=body.source_url
        if len(data)>MAX_BYTES: raise IngestionError("TOO_LARGE")
        if SECRET.search(data.decode("utf-8",errors="ignore")): raise IngestionError("SECRET_CONTENT")
        with self.store.artifact_publication(job["id"]):
            checkpoint.update(content_hash=self.artifacts.put(data),media_type=media,source_url=url,acquired_at=datetime.now(timezone.utc).isoformat())
            self.store.checkpoint(job["id"],"acquired",checkpoint)

    def _parse(self,job,body,checkpoint):
        if body.kind in {"abstract","identifier"}:
            text=body.abstract_text or ""
            normalized=" ".join(text.split())
            spans=[ParsedSpan(section_path=["Abstract"],kind="abstract",paragraph_id="abstract-1",char_start=0,char_end=len(text),raw_text=text,normalized_text=normalized,normalized_text_hash=hashlib.sha256(normalized.encode()).hexdigest(),locator_quality="abstract")] if text else []
            parsed=ParsedSource(metadata=SourceMetadata() if body.lookup_id else body.metadata,coverage="abstract_only" if text else "metadata_only",raw_text=text,normalized_text=normalized,spans=spans,warnings=["Abstract only: methods and full-text coverage are unavailable." if text else "Identifier metadata only: no paper text was acquired or resolved."])
        else:
            # read() validates checkpoint integrity before a child opens its path.
            self.artifacts.read(checkpoint["content_hash"])
            parsed=self.parser(self.artifacts.path(checkpoint["content_hash"]),checkpoint["media_type"])
        if body.lookup_id and body.kind=="identifier":
            parsed.warnings=["Citation metadata came from a paper lookup. No article text was acquired or parsed."]
        with self.store.artifact_publication(job["id"]):
            checkpoint.update(parsed_result_hash=self.artifacts.put(parsed.model_dump_json().encode()),raw_text_hash=self.artifacts.put(parsed.raw_text.encode()),normalized_text_hash=self.artifacts.put(parsed.normalized_text.encode()))
            self.store.checkpoint(job["id"],"parsed",checkpoint)
        return parsed

    def _publish(self,job,body,parsed,checkpoint):
        submitted=body.metadata.model_dump(mode="json"); extracted=parsed.metadata.model_dump(mode="json")
        conflicts=metadata_conflicts(submitted,extracted)
        lookup=job["payload"].get("lookup")
        if lookup:
            conflicts=sorted(set(conflicts+metadata_conflicts(submitted,lookup["metadata"])+metadata_conflicts(lookup["metadata"],extracted)))
            if body.kind=="url" and not any(lookup["metadata"].get(k) and lookup["metadata"][k]==extracted.get(k) for k in ("doi","pmid","pmcid")):
                conflicts.append("lookup_identity_missing")
        metadata={**submitted,**{k:v for k,v in extracted.items() if v not in (None,[],"unknown","not_checked")}}
        review="METADATA_CONFLICT" if conflicts else None
        rights_review=body.kind=="identifier"
        if body.kind=="identifier": review=review or "RIGHTS_REVIEW_REQUIRED"
        if checkpoint["media_type"]=="application/xml":
            observed=(parsed.license_label or "").lower().replace("-","").replace(" ","")
            asserted=body.rights.license_label.lower().replace("-","").replace(" ","")
            license_changed=lookup and (parsed.license_url or "").replace("http://creativecommons.org/","https://creativecommons.org/")!=(body.rights.license_url or "")
            if not observed or observed!=asserted or license_changed:
                rights_review=True
                review=review or "RIGHTS_REVIEW_REQUIRED"
        rights=body.rights.model_dump(mode="json")
        provenance={"submitted":submitted,"extracted":extracted,"conflicts":conflicts,
            "rights":{"asserted":rights,"observed_license_label":parsed.license_label,"observed_license_url":parsed.license_url,"status":"review_required" if rights_review else "recorded"}}
        if lookup: provenance["lookup"]=lookup
        self.store.publish(job,parsed,checkpoint,metadata,provenance,rights,review)

    def process_next(self):
        # Connection-scoped advisory ownership permits exactly one local worker;
        # process death releases it so a replacement reclaims durable checkpoints.
        with self.store.connect() as lock:
            owns=lock.execute("SELECT pg_try_advisory_lock(730031) AS owned").fetchone()["owned"]
            if not owns: return False
            try:
                job=self.store.claim()
                if not job: return False
                if job["status"]=="failed":
                    public_job=self.store.job(job["id"])
                    delivery=self.tracer.record_import(public_job)
                    self.store.trace_delivery(job["id"],delivery)
                    audit.info("import_recovery_exhausted job_id=%s trace_id=%s trace_delivery_status=%s",public_job["id"],public_job["trace_id"],delivery)
                    return True
                body=ImportInput.model_validate(job["payload"]["input"])
                checkpoint=dict(job["checkpoint"])
                try:
                    self._stage(job,"validate",lambda:ImportInput.model_validate(job["payload"]["input"]))
                    if "content_hash" not in checkpoint:
                        self._stage(job,"acquire",lambda:self._acquire(job,body,checkpoint))
                    parsed=ParsedSource.model_validate_json(self.artifacts.read(checkpoint["parsed_result_hash"])) if checkpoint.get("parsed_result_hash") else self._stage(job,"parse",lambda:self._parse(job,body,checkpoint))
                    self._stage(job,"publish",lambda:self._publish(job,body,parsed,checkpoint))
                except Exception as error:
                    code=error.code if isinstance(error,IngestionError) else "WORKER_FAILED"
                    retryable=error.retryable if isinstance(error,IngestionError) else True
                    quarantine=code in {"UNREADABLE_SOURCE","PARSE_FAILED","UNSUPPORTED_TYPE","SECRET_CONTENT","ARTIFACT_CORRUPT"}
                    if quarantine and checkpoint.get("content_hash"):
                        parsed=ParsedSource(metadata=SourceMetadata() if body.lookup_id else body.metadata,coverage="metadata_only",raw_text="",normalized_text="",warnings=["No usable source text is available. This artifact is quarantined."])
                        job["quarantine_code"]=code
                        self.store.publish(job,parsed,checkpoint,body.metadata.model_dump(mode="json"),{"submitted":body.metadata.model_dump(mode="json"),"extracted":SourceMetadata().model_dump(mode="json"),"conflicts":[],"lookup":job["payload"].get("lookup")},body.rights.model_dump(mode="json"),quarantined=True)
                    else:
                        self.store.fail(job["id"],code,retryable,"quarantined" if quarantine else "failed")
                public_job=self.store.job(job["id"])
                delivery=self.tracer.record_import(public_job)
                audit.info("import_complete job_id=%s trace_id=%s status=%s trace_delivery_status=%s",public_job["id"],public_job["trace_id"],public_job["status"],delivery)
                self.store.trace_delivery(job["id"],delivery)
                return True
            finally:
                lock.execute("SELECT pg_advisory_unlock(730031)")
