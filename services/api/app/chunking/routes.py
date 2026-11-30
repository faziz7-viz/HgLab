"""Small fixed chunk endpoints with bounded same-origin build requests."""
import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Query, Request
from psycopg import Error as DatabaseError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.ingestion.contracts import IngestionError
from app.ingestion.routes import check_origin

from .responses import BuildInput, BuildResponse, ChunkDetail, ChunkPage, ChunkSetPage


def call_service(response_model, operation, *args):
    try:
        return response_model.model_validate(operation(*args))
    except (IngestionError, DatabaseError):
        raise
    except Exception:
        raise IngestionError("CHUNK_UNAVAILABLE",retryable=True) from None


def router_for(service):
    router = APIRouter(prefix="/api/v1")

    @router.post("/documents/{document_id}/chunk-sets",response_model=BuildResponse,
        openapi_extra={"requestBody":{"required":True,"content":{"application/json":{"schema":{"$ref":"#/components/schemas/ChunkBuildInput"}}}}})
    async def build(document_id:UUID, request:Request):
        check_origin(request)
        try:
            async with asyncio.timeout(5):
                if request.headers.get("content-type","").split(";",1)[0].lower() != "application/json":
                    raise IngestionError("INVALID_REQUEST")
                announced = int(request.headers.get("content-length","0"))
                if not 0 <= announced <= 8192:
                    raise IngestionError("INVALID_REQUEST")
                raw = bytearray()
                async for part in request.stream():
                    raw.extend(part)
                    if len(raw) > 8192:
                        raise IngestionError("INVALID_REQUEST")
                body = BuildInput.model_validate_json(raw)
        except (ValidationError,ValueError,TypeError,json.JSONDecodeError,TimeoutError,StarletteHTTPException):
            raise IngestionError("INVALID_REQUEST") from None
        return await run_in_threadpool(call_service,BuildResponse,service.build,document_id,body.version_id,body.config)

    @router.get("/documents/{document_id}/chunk-sets",response_model=ChunkSetPage)
    def sets(document_id:UUID, version_id:UUID):
        return call_service(ChunkSetPage,service.list_sets,document_id,version_id)

    @router.get("/chunk-sets/{set_id}/chunks",response_model=ChunkPage)
    def chunks(set_id:UUID,cursor:int=Query(0,ge=0,le=5000),limit:int=Query(20,ge=1,le=100)):
        return call_service(ChunkPage,service.list_chunks,set_id,cursor,limit)

    @router.get("/chunks/{chunk_id}",response_model=ChunkDetail)
    def detail(chunk_id:UUID):
        return call_service(ChunkDetail,service.detail,chunk_id)

    return router
