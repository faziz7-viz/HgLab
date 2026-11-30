import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import Settings
from app.contracts import DiagnosticInput, DiagnosticRecord
from app.observability import FAKE_SECRET, TraceRecorder
from app.persistence import PostgresStore
from app.ingestion.contracts import ImportInput, IngestionError
from app.ingestion.routes import ImportBodyLimit, import_error, router_for
from app.ingestion.service import IngestionService
from app.chunking.service import ChunkingService
from app.chunking.routes import router_for as chunk_router_for
from app.chunking.responses import BuildInput
from app.retrieval.service import RetrievalService
from app.retrieval.routes import router_for as dense_router_for, retrieval_error
from app.retrieval.providers import RetrievalError
from app.retrieval.hybrid_service import HybridService
from app.retrieval.hybrid_contracts import SearchInput as HybridSearchInput
from app.retrieval.hybrid_routes import router_for as hybrid_router_for, hybrid_error
from app.context.service import ContextService
from app.context.routes import router_for as context_router_for, context_error
from app.evidence.service import EvidenceService
from app.evidence.routes import router_for as evidence_router_for, draft_error
from app.registry.service import RegistryService
from app.registry.routes import router_for as registry_router_for, registry_error
from app.graph.service import GraphService
from app.graph.routes import router_for as graph_router_for, graph_error
from app.workflows.execution import ExecutionService
from app.workflows.routes import router_for as workflow_router_for
from app.briefs.service import BriefService
from app.briefs.routes import router_for as brief_router_for
from psycopg import Error as DatabaseError

audit = logging.getLogger("evidence_lab.audit")
audit.setLevel(logging.INFO)
if not audit.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    audit.addHandler(handler)


def safe_error(code: str, message: str, status: int, request_id=None):
    identity = request_id or uuid4()
    audit.warning("request_error request_id=%s code=%s", identity, code)
    return JSONResponse(status_code=status, content={"code": code, "message": message, "request_id": str(identity), "retryable": status == 503})


def create_app(settings=None, store=None, tracer=None, ingestion=None, chunking=None, retrieval=None, hybrid=None, context=None, evidence=None, registry=None, reviews=None, briefs=None):
    try:
        settings = settings or Settings()
    except ValidationError:
        raise RuntimeError("Invalid local configuration. Check .env against .env.example; values are suppressed.") from None
    store = store or PostgresStore(settings)
    tracer = tracer or TraceRecorder(settings)
    ingestion = ingestion or IngestionService(settings,tracer=tracer)
    chunking = chunking or ChunkingService(settings)
    retrieval = retrieval or RetrievalService(settings,tracer=tracer)
    hybrid = hybrid or HybridService(settings,tracer=tracer)
    context = context or ContextService(settings, hybrid=hybrid, tracer=tracer)
    evidence = evidence or EvidenceService(settings,context=context,tracer=tracer)

    registry = registry or RegistryService(settings,evidence=evidence)
    graph = GraphService(settings,registry=registry)
    reviews = reviews or ExecutionService(settings,hybrid=hybrid)
    briefs = briefs or BriefService(settings,reviews=reviews,evidence=evidence,registry=registry,graph=graph)

    @asynccontextmanager
    async def lifespan(app):
        try:
            if hasattr(evidence, "store"):
                evidence.store.initialize()
                evidence.store.interrupt_active()
            else:
                context.store.initialize() if hasattr(context, "store") else hybrid.store.initialize()
            reviews.initialize()
            briefs.initialize()
        except DatabaseError:
            audit.warning("chunk_schema_initialization code=DATABASE_UNAVAILABLE")
        yield
        if hasattr(tracer, "close"):
            tracer.close()

    app = FastAPI(title="Human Genetics Evidence Lab — M06", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"])
    app.add_middleware(ImportBodyLimit)
    app.include_router(router_for(ingestion))
    app.include_router(chunk_router_for(chunking))
    app.include_router(dense_router_for(retrieval))
    app.include_router(hybrid_router_for(hybrid))
    app.include_router(context_router_for(context))
    app.include_router(evidence_router_for(evidence))
    app.include_router(registry_router_for(registry))
    app.include_router(graph_router_for(graph))
    app.include_router(workflow_router_for(reviews,evidence,registry,graph))
    app.include_router(brief_router_for(briefs))

    @app.exception_handler(RetrievalError)
    async def dense_error(request:Request,error:RetrievalError):
        if request.url.path.startswith('/api/v1/graph'): return graph_error(error)
        if request.url.path.startswith('/api/v1/registry'): return registry_error(error)
        if request.url.path.startswith('/api/v1/evidence-drafts'): return draft_error(error)
        if request.url.path.startswith('/api/v1/contexts'): return context_error(error)
        return hybrid_error(error) if request.url.path.startswith('/api/v1/hybrid') else retrieval_error(error)

    @app.exception_handler(IngestionError)
    async def ingestion_error(request:Request,error:IngestionError):
        return import_error(error.code,status=503 if error.code=="CHUNK_UNAVAILABLE" else None,retryable=error.retryable)

    @app.exception_handler(DatabaseError)
    async def database_error(request:Request,error:DatabaseError):
        if request.url.path.startswith("/api/v1/graph"): return graph_error(RetrievalError("GRAPH_UNAVAILABLE"))
        if request.url.path.startswith("/api/v1/registry"): return registry_error(RetrievalError("REGISTRY_UNAVAILABLE",retryable=True))
        return import_error("DATABASE_UNAVAILABLE",retryable=True)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        if request.url.path.startswith("/api/v1/graph"): return graph_error(RetrievalError("INVALID_REQUEST"))
        if request.url.path.startswith("/api/v1/registry"): return registry_error(RetrievalError("INVALID_REQUEST"))
        if not request.url.path.startswith("/api/v1/diagnostics"):
            return import_error("INVALID_REQUEST")
        return safe_error("INVALID_REQUEST", "Use only mode: success or failure.", 422)

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok", "milestone": "M01"}

    @app.get("/api/v1/ready")
    def ready():
        try:
            store.ping()
        except Exception:
            return JSONResponse(status_code=503, content={"status":"unavailable", "database":"unavailable", "tracing":"configured" if settings.langsmith_enabled else "disabled"})
        return {"status":"ready" if settings.langsmith_enabled else "degraded", "database":"available", "tracing":"configured" if settings.langsmith_enabled else "disabled"}

    @app.post("/api/v1/diagnostics")
    def diagnostic(body: DiagnosticInput):
        failed = body.mode == "failure"
        record = DiagnosticRecord(
            request_id=uuid4(), trace_id=uuid4(),
            status="failed" if failed else "succeeded",
            trace_delivery_status="pending" if settings.langsmith_enabled else "disabled", created_at=datetime.now(timezone.utc),
            code="CONTROLLED_FAILURE" if failed else None,
            message="Controlled test failure." if failed else "Request saved.",
        )
        private_diagnostic = {"provider": {"error": {"api_key": FAKE_SECRET, "details": [FAKE_SECRET]}}} if failed else {}
        try:
            store.save(record)
        except Exception:
            record.status = "failed"
            record.code = "DATABASE_UNAVAILABLE"
            tracer.record(record, private_diagnostic)
            return safe_error("DATABASE_UNAVAILABLE", "Database unavailable. Check local database status.", 503, record.request_id)
        record.trace_delivery_status = tracer.record(record, private_diagnostic)
        audit.info("diagnostic_complete request_id=%s trace_id=%s status=%s trace_delivery_status=%s", record.request_id, record.trace_id, record.status, record.trace_delivery_status)
        try:
            store.set_trace_delivery(record.request_id, record.trace_delivery_status)
        except Exception:
            return safe_error("DATABASE_UNAVAILABLE", "Request may be saved, but its trace status could not be updated.", 503, record.request_id)
        return JSONResponse(status_code=500 if failed else 201, content=record.model_dump(mode="json"))

    @app.get("/api/v1/diagnostics/{request_id}")
    def read_diagnostic(request_id: UUID):
        try:
            record = store.get(request_id)
        except Exception:
            return safe_error("DATABASE_UNAVAILABLE", "Database unavailable.", 503, request_id)
        if record is None:
            return safe_error("NOT_FOUND", "Request record not found.", 404, request_id)
        return record

    def openapi():
        if app.openapi_schema is None:
            document=get_openapi(title=app.title,version=app.version,routes=app.routes)
            # Intake reads the stream itself to enforce bounds before validation.
            # Register its typed model explicitly; embedded #/$defs refs would
            # otherwise incorrectly resolve against the OpenAPI document root.
            intake=ImportInput.model_json_schema(ref_template="#/components/schemas/ImportInput_{model}")
            definitions=intake.pop("$defs",{})
            schemas=document.setdefault("components",{}).setdefault("schemas",{})
            schemas.update({f"ImportInput_{name}":schema for name,schema in definitions.items()})
            schemas["ImportInput"]=intake
            chunk_input=BuildInput.model_json_schema(ref_template="#/components/schemas/ChunkBuild_{model}")
            chunk_definitions=chunk_input.pop("$defs",{})
            schemas.update({f"ChunkBuild_{name}":schema for name,schema in chunk_definitions.items()})
            schemas["ChunkBuildInput"]=chunk_input
            hybrid_input=HybridSearchInput.model_json_schema(ref_template="#/components/schemas/HybridSearch_{model}")
            hybrid_definitions=hybrid_input.pop("$defs",{})
            schemas.update({f"HybridSearch_{name}":schema for name,schema in hybrid_definitions.items()})
            schemas["HybridSearchInput"]=hybrid_input
            document["paths"]["/api/v1/hybrid/search"]["post"]["requestBody"]["content"]["application/json"]["schema"]={"$ref":"#/components/schemas/HybridSearchInput"}
            app.openapi_schema=document
        return app.openapi_schema

    app.openapi=openapi
    return app
