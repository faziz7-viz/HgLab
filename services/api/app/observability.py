"""Send only explicitly safe fields; raw diagnostics never cross the boundary."""
import logging
import math
import re
from datetime import datetime, timezone
from uuid import UUID, uuid4

from langsmith import Client
from urllib3.util.retry import Retry

from app.config import Settings
from app.contracts import DiagnosticRecord, Delivery

FAKE_SECRET = "M01_FAKE_SECRET_DO_NOT_SEND"
logger = logging.getLogger("evidence_lab.audit")
SAFE_METADATA = {"request_id", "workspace_id", "status", "milestone", "diagnostics_redacted", "job_id", "stage", "attempt"}
SAFE_METADATA |= {"operation", "snapshot_id", "configuration_hash", "model", "dimensions", "chunk_count",
    "candidate_count", "rejected_count", "candidate_ids", "candidate_ranks", "input_tokens", "embedding_calls",
    "cache_hits", "estimated_embedding_usd", "reserved_embedding_usd", "cost_status", "uncertain", "read_units",
    "write_units", "elapsed_ms", "vector_count", "expected_count", "upserted_count", "cache_misses", "returned_count",
    "chunks", "inputs", "candidates", "rejected", "expected", "actual"}
DENSE_STAGES = {"validate_scope", "normalize_query", "embed", "upsert", "reconcile", "retrieve_dense", "finalize"}
DENSE_COUNTS = {"chunk_count", "candidate_count", "rejected_count", "input_tokens", "embedding_calls", "cache_hits",
    "read_units", "write_units", "vector_count", "expected_count", "upserted_count", "cache_misses", "returned_count",
    "chunks", "inputs", "candidates", "rejected", "attempt", "expected", "actual"}
HYBRID_STAGES = DENSE_STAGES | {"index_lexical", "reconcile_dense", "reconcile_lexical", "retrieve_lexical", "fuse"}
HYBRID_COUNTS = DENSE_COUNTS | {"eligible", "excluded_unknown", "dense_candidates", "lexical_candidates", "fused_candidates"}
HYBRID_PARAMETERS = {"dense_top_k": 40, "lexical_top_k": 40, "fused_top_k": 80, "rrf_k": 200}
SAFE_METADATA |= HYBRID_COUNTS | set(HYBRID_PARAMETERS) | {"filter_hash", "dense_ranks", "lexical_ranks", "search_id", "context_count", "mode", "rerank_calls", "rerank_units", "estimated_rerank_usd", "reserved_rerank_usd"}


def _dense_number(value, *, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1_000_000_000:
        raise ValueError("Invalid safe diagnostic")
    if integer and type(value) is not int:
        raise ValueError("Invalid safe diagnostic")
    return value


def _dense_time(value):
    value = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError("Invalid safe timestamp")
    return value.astimezone(timezone.utc)


def _dense_projection(record, workspace_id, *, hybrid=False):
    """Validate the complete projection before the first cloud call."""
    root = UUID(str(record["trace_id"]))
    operation = record["operation"]
    status = record["status"]
    statuses = {"indexing", "ready" if hybrid else "dense_ready", "failed", "revoked", "succeeded"}
    limit = 80 if hybrid else 40
    if (UUID(str(record["workspace_id"])) != workspace_id or operation not in {"index", "search"}
        or status not in statuses
        or not isinstance(record["configuration_hash"], str)
        or not re.fullmatch(r"[a-f0-9]{64}", record["configuration_hash"])):
        raise ValueError("Invalid safe diagnostic")
    start = _dense_time(record["created_at"])
    metadata = {"request_id":str(UUID(str(record["id"]))), "workspace_id":str(workspace_id),
        "snapshot_id":str(UUID(str(record["snapshot_id"]))), "operation":operation, "status":status,
        "milestone":"M06" if hybrid else "M05", "diagnostics_redacted":True, "configuration_hash":record["configuration_hash"],
        "model":"text-embedding-3-small", "dimensions":1536}
    for field in ("chunk_count", "candidate_count", "rejected_count"):
        metadata[field] = _dense_number(record.get(field, 0), integer=True)
    ids = record.get("candidate_ids", [])
    ranks = record.get("candidate_ranks", [])
    if not isinstance(ids, list) or not isinstance(ranks, list) or len(ids) != len(ranks) or len(ids) > limit:
        raise ValueError("Invalid candidate diagnostics")
    metadata["candidate_ids"] = [str(UUID(str(identity))) for identity in ids]
    metadata["candidate_ranks"] = [_dense_number(rank, integer=True) for rank in ranks]
    if any(rank < 1 or rank > limit for rank in ranks):
        raise ValueError("Invalid candidate diagnostics")
    if hybrid:
        if len(set(metadata["candidate_ids"])) != len(ids) or ranks != list(range(1, len(ids) + 1)):
            raise ValueError("Invalid fused ranks")
        if "filter_hash" in record:
            if not isinstance(record["filter_hash"], str) or not re.fullmatch(r"[a-f0-9]{64}", record["filter_hash"]):
                raise ValueError("Invalid filter hash")
            metadata["filter_hash"] = record["filter_hash"]
        if "parameters" in record:
            parameters = record["parameters"]
            if not isinstance(parameters, dict) or set(parameters) != set(HYBRID_PARAMETERS):
                raise ValueError("Invalid retrieval parameters")
            for key, maximum in HYBRID_PARAMETERS.items():
                value = _dense_number(parameters[key], integer=True)
                if not 1 <= value <= maximum:
                    raise ValueError("Invalid retrieval parameter")
                metadata[key] = value
        for key in ("dense_ranks", "lexical_ranks"):
            if key not in record:
                continue
            values = record[key]
            if not isinstance(values, list) or len(values) != len(ids):
                raise ValueError("Invalid branch diagnostics")
            for value in values:
                if value is not None and not 1 <= _dense_number(value, integer=True) <= 40:
                    raise ValueError("Invalid branch rank")
            metadata[key] = list(values)
    usage = record.get("usage", {})
    for field in ("input_tokens", "embedding_calls", "cache_hits"):
        metadata[field] = _dense_number(usage.get(field, 0), integer=True)
    for field in ("estimated_embedding_usd", "reserved_embedding_usd", "read_units", "write_units"):
        metadata[field] = _dense_number(usage.get(field, 0))
    if type(usage.get("uncertain", False)) is not bool:
        raise ValueError("Invalid usage diagnostic")
    metadata.update(cost_status="partial", uncertain=usage.get("uncertain", False))
    events = record.get("events", [])
    if not isinstance(events, list) or len(events) > 100:
        raise ValueError("Invalid stage diagnostics")
    stages = []
    for event in events:
        if event.get("stage") not in (HYBRID_STAGES if hybrid else DENSE_STAGES):
            continue
        started = _dense_time(event["started_at"])
        ended = _dense_time(event["ended_at"]) if event.get("ended_at") else started
        if ended < started:
            raise ValueError("Invalid stage timestamps")
        successful = event.get("status") in {"succeeded", "completed"}
        child = {**metadata, "stage":event["stage"], "status":"succeeded" if successful else "incomplete",
            "elapsed_ms":_dense_number(event.get("elapsed_ms") or 0)}
        for key, value in event.get("counts", {}).items():
            if key in (HYBRID_COUNTS if hybrid else DENSE_COUNTS):
                child[key] = _dense_number(value)
        stages.append((UUID(str(event["id"])), started, ended, child, successful))
    return root, start, metadata, stages


class TraceRecorder:
    def __init__(self, settings: Settings, client=None):
        self.settings = settings
        self.client = client
        # Manual Client calls ignore LANGSMITH_TRACING, so enforce our own gate.
        if settings.langsmith_enabled and self.client is None:
            self.client = Client(
                api_url="https://api.smith.langchain.com",
                api_key=settings.langsmith_api_key.get_secret_value(),
                auto_batch_tracing=False,
                hide_inputs=True,
                hide_outputs=True,
                hide_metadata=lambda values: {key: value for key, value in values.items() if key in SAFE_METADATA},
                omit_traced_runtime_info=True,
                tracing_mode="langsmith",
                tracing_sampling_rate=1.0,
                timeout_ms=(1000, 1500),
                retry_config=Retry(total=0),
                info={},
                disable_prompt_cache=True,
            )

    def record(self, record: DiagnosticRecord, diagnostics: object) -> Delivery:
        # Drop the entire raw diagnostic object, including nested keys/errors.
        # Redaction by allowlisting is safer than trying to recognize every key.
        del diagnostics
        if not self.settings.langsmith_enabled:
            return "disabled"
        metadata = {
            "request_id": str(record.request_id),
            "workspace_id": str(self.settings.workspace_id),
            "status": record.status,
            "milestone": "M01",
            "diagnostics_redacted": True,
        }
        # The live service requires dotted_order whenever trace_id is supplied,
        # including synchronous/non-batch root runs. Keep it identical on PATCH.
        dotted_order = record.created_at.strftime("%Y%m%dT%H%M%S%fZ") + str(record.trace_id)
        try:
            self.client.create_run(
                id=record.trace_id, trace_id=record.trace_id,
                dotted_order=dotted_order,
                name="m01_diagnostic", run_type="chain",
                project_name=self.settings.langsmith_project,
                start_time=record.created_at, inputs={},
                extra={"metadata": metadata},
            )
            self.client.update_run(
                run_id=record.trace_id, trace_id=record.trace_id,
                dotted_order=dotted_order, end_time=datetime.now(timezone.utc),
                outputs={}, extra={"metadata": metadata},
                error=record.code if record.status == "failed" else None,
            )
        except Exception:
            logger.warning("trace_delivery_failed request_id=%s trace_id=%s", record.request_id, record.trace_id)
            return "failed"
        return "submitted"  # Accepted requests are not a read-back verification.

    def record_import(self, job) -> Delivery:
        if not self.settings.langsmith_enabled:
            return "disabled"
        try:
            root=UUID(job["trace_id"])
            job_id=str(UUID(job["id"]))
            events=[event for event in job["events"] if event["stage"] in {"validate","acquire","parse","publish"}][:30]
            start=datetime.fromisoformat(events[0]["started_at"]).astimezone(timezone.utc) if events else datetime.now(timezone.utc)
            order=start.strftime("%Y%m%dT%H%M%S%fZ")+str(root)
            status=job["status"] if job["status"] in {"succeeded","needs_review","quarantined","failed"} else "unknown"
            metadata={"job_id":job_id,"workspace_id":str(self.settings.workspace_id),"milestone":"M03","status":status,"attempt":min(3,max(0,int(job["attempt"]))),"diagnostics_redacted":True}
            self.client.create_run(id=root,trace_id=root,dotted_order=order,name="m03_import",run_type="chain",project_name=self.settings.langsmith_project,start_time=start,inputs={},extra={"metadata":metadata})
            for event in events:
                identity=UUID(event["id"])
                started=datetime.fromisoformat(event["started_at"]).astimezone(timezone.utc)
                ended=datetime.fromisoformat(event["ended_at"]).astimezone(timezone.utc) if event["ended_at"] else started
                child_order=order+"."+started.strftime("%Y%m%dT%H%M%S%fZ")+str(identity)
                child_metadata={**metadata,"stage":event["stage"],"status":"succeeded" if event["status"]=="succeeded" else "incomplete"}
                self.client.create_run(id=identity,trace_id=root,parent_run_id=root,dotted_order=child_order,name="m03_"+event["stage"],run_type="tool",project_name=self.settings.langsmith_project,start_time=started,inputs={},extra={"metadata":child_metadata})
                self.client.update_run(run_id=identity,trace_id=root,parent_run_id=root,dotted_order=child_order,end_time=ended,outputs={},error=None if event["status"]=="succeeded" else "INGESTION_STAGE_INCOMPLETE",extra={"metadata":child_metadata})
            self.client.update_run(run_id=root,trace_id=root,dotted_order=order,end_time=datetime.now(timezone.utc),outputs={},error="INGESTION_FAILED" if status in {"failed","quarantined"} else None,extra={"metadata":metadata})
        except Exception:
            logger.warning("import_trace_delivery_failed")
            return "failed"
        return "submitted"

    def close(self):
        if self.settings.langsmith_enabled and self.client is not None:
            try:
                self.client.close(timeout=1)
            except Exception:
                logger.warning("trace_client_close_failed")

    def record_context(self, record, workspace_id, events) -> Delivery:
        if not self.settings.langsmith_enabled:
            return "disabled"
        try:
            if UUID(str(workspace_id)) != self.settings.workspace_id:
                raise ValueError("Invalid workspace")
            root = UUID(str(record["trace_id"]))
            start = _dense_time(record["created_at"])
            config = record["configuration_hash"]
            mode = record["mode"]
            if not re.fullmatch(r"[a-f0-9]{64}", config) or mode not in {"reranked", "fused_fallback", "empty"} or record["model"] != "bge-reranker-v2-m3":
                raise ValueError("Invalid context diagnostic")
            usage = record["usage"]
            units = usage["rerank_units"]
            metadata = {"request_id":str(UUID(str(record["id"]))), "workspace_id":str(workspace_id),
                "search_id":str(UUID(str(record["search_id"]))), "snapshot_id":str(UUID(str(record["snapshot_id"]))),
                "configuration_hash":config, "model":"bge-reranker-v2-m3", "milestone":"M07", "operation":"prepare",
                "status":"succeeded", "mode":mode, "diagnostics_redacted":True,
                "candidate_count":_dense_number(len(record["candidates"]), integer=True),
                "context_count":_dense_number(len(record["context_chunk_ids"]), integer=True),
                "rerank_calls":_dense_number(usage["rerank_calls"], integer=True),
                "estimated_rerank_usd":_dense_number(usage["estimated_rerank_usd"]),
                "reserved_rerank_usd":_dense_number(usage["reserved_rerank_usd"]),
                "uncertain":usage["uncertain"], "cost_status":"partial"}
            if type(metadata["uncertain"]) is not bool: raise ValueError("Invalid uncertainty")
            if units is not None: metadata["rerank_units"] = _dense_number(units, integer=True)
            order = start.strftime("%Y%m%dT%H%M%S%fZ") + str(root)
            self.client.create_run(id=root, trace_id=root, dotted_order=order, name="m07_context_prepare", run_type="chain",
                project_name=self.settings.langsmith_project, start_time=start, inputs={}, extra={"metadata":metadata})
            if not isinstance(events, list) or len(events) > 4: raise ValueError("Invalid stages")
            for event in events:
                stage, status = event["stage"], event["status"]
                if stage not in {"validate_scope", "rerank", "select_context", "finalize"} or status not in {"succeeded", "failed", "skipped"}:
                    raise ValueError("Invalid stage")
                started, ended = _dense_time(event["started_at"]), _dense_time(event["ended_at"])
                if ended < started: raise ValueError("Invalid time")
                child = uuid4()
                child_order = order + "." + started.strftime("%Y%m%dT%H%M%S%fZ") + str(child)
                child_metadata = {**metadata, "stage":stage, "status":status, "elapsed_ms":(ended-started).total_seconds()*1000}
                shared = {"trace_id":root, "parent_run_id":root, "dotted_order":child_order, "extra":{"metadata":child_metadata}}
                self.client.create_run(id=child, name=stage, run_type="tool", project_name=self.settings.langsmith_project, start_time=started, inputs={}, **shared)
                self.client.update_run(run_id=child, end_time=ended, outputs={}, error="CONTEXT_INCOMPLETE" if status == "failed" else None, **shared)
            self.client.update_run(run_id=root, trace_id=root, dotted_order=order, end_time=datetime.now(timezone.utc), outputs={}, extra={"metadata":metadata})
            return "submitted"
        except Exception:
            logger.warning("context_trace_delivery_failed")
            return "failed"

    def record_evidence(self, record, workspace_id, events) -> Delivery:
        if not self.settings.langsmith_enabled: return "disabled"
        try:
            if UUID(str(workspace_id)) != self.settings.workspace_id: raise ValueError()
            from app.evidence.provider import INSTRUCTIONS
            from app.retrieval.service import digest
            root=UUID(str(record['trace_id'])); start=_dense_time(record['created_at'])
            config=record['configuration_hash']; usage=record['usage']
            if not re.fullmatch(r'[a-f0-9]{64}',config) or record['model']!='gpt-5.4-mini-2026-03-17': raise ValueError()
            if record['status'] not in {'completed','failed'} or record['answer_status'] not in {'supported','partial','insufficient'}: raise ValueError()
            metadata={'draft_id':str(UUID(str(record['id']))),'context_id':str(UUID(str(record['context_id']))),
                'search_id':str(UUID(str(record['search_id']))),'snapshot_id':str(UUID(str(record['snapshot_id']))),
                'workspace_id':str(workspace_id),'configuration_hash':config,'prompt_hash':digest(INSTRUCTIONS),'model':record['model'],
                'milestone':'M08','status':record['status'],'answer_status':record['answer_status'],'diagnostics_redacted':True,
                'evidence_count':len(record['evidence']),'claim_count':len(record['claims']),'citation_count':len(record['citations']),
                'generation_calls':_dense_number(usage['generation_calls'],integer=True),'input_tokens':_dense_number(usage['input_tokens'],integer=True),
                'output_tokens':_dense_number(usage['output_tokens'],integer=True),'estimated_generation_usd':_dense_number(usage['estimated_generation_usd']),
                'reserved_generation_usd':_dense_number(usage['reserved_generation_usd']),'uncertain':usage['uncertain'],'cost_status':'partial'}
            if type(metadata['uncertain']) is not bool: raise ValueError()
            order=start.strftime('%Y%m%dT%H%M%S%fZ')+str(root)
            self.client.create_run(id=root,trace_id=root,dotted_order=order,name='m08_evidence_draft',run_type='chain',project_name=self.settings.langsmith_project,start_time=start,inputs={},extra={'metadata':metadata})
            if not isinstance(events,list) or len(events)>20: raise ValueError()
            for event in events:
                stage,status=event['stage'],event['status']
                if stage not in {'validate_scope','extract_evidence','draft_answer','verify_citations','repair','recheck','finalize'} or status not in {'succeeded','failed','skipped'}: raise ValueError()
                started=_dense_time(event['started_at']); ended=_dense_time(event['ended_at'])
                if ended<started: raise ValueError()
                child=uuid4();child_order=order+'.'+started.strftime('%Y%m%dT%H%M%S%fZ')+str(child)
                child_metadata={**metadata,'stage':stage,'stage_status':status}
                shared={'trace_id':root,'parent_run_id':root,'dotted_order':child_order,'extra':{'metadata':child_metadata}}
                self.client.create_run(id=child,name=stage,run_type='tool',project_name=self.settings.langsmith_project,start_time=started,inputs={},**shared)
                self.client.update_run(run_id=child,end_time=ended,outputs={},error='DRAFT_INCOMPLETE' if status=='failed' else None,**shared)
            self.client.update_run(run_id=root,trace_id=root,dotted_order=order,end_time=datetime.now(timezone.utc),outputs={},error='DRAFT_INCOMPLETE' if record['status']=='failed' else None,extra={'metadata':metadata})
            return 'submitted'
        except Exception:
            logger.warning('evidence_trace_delivery_failed')
            return 'failed'

    def record_dense(self, record) -> Delivery:
        return self._record_retrieval(record, hybrid=False)

    def record_hybrid(self, record) -> Delivery:
        return self._record_retrieval(record, hybrid=True)

    def _record_retrieval(self, record, *, hybrid) -> Delivery:
        if not self.settings.langsmith_enabled:
            return "disabled"
        prefix = "m06_hybrid_" if hybrid else "m05_dense_"
        incomplete = "HYBRID_STAGE_INCOMPLETE" if hybrid else "DENSE_STAGE_INCOMPLETE"
        try:
            root, start, metadata, stages = _dense_projection(record, self.settings.workspace_id, hybrid=hybrid)
            order = start.strftime("%Y%m%dT%H%M%S%fZ") + str(root)
            self.client.create_run(id=root, trace_id=root, dotted_order=order, name=prefix+metadata["operation"],
                run_type="chain", project_name=self.settings.langsmith_project, start_time=start, inputs={}, extra={"metadata":metadata})
            for identity, started, ended, child, successful in stages:
                child_order = order + "." + started.strftime("%Y%m%dT%H%M%S%fZ") + str(identity)
                shared = {"trace_id":root, "parent_run_id":root, "dotted_order":child_order, "extra":{"metadata":child}}
                self.client.create_run(id=identity, name=child["stage"], run_type="tool", project_name=self.settings.langsmith_project,
                    start_time=started, inputs={}, **shared)
                self.client.update_run(run_id=identity, end_time=ended, outputs={},
                    error=None if successful else incomplete, **shared)
            self.client.update_run(run_id=root, trace_id=root, dotted_order=order, end_time=datetime.now(timezone.utc), outputs={},
                extra={"metadata":metadata}, error=None if metadata["status"] in {"ready" if hybrid else "dense_ready", "succeeded"} else incomplete)
        except Exception:
            logger.warning("hybrid_trace_delivery_failed" if hybrid else "dense_trace_delivery_failed")
            return "failed"
        return "submitted"
