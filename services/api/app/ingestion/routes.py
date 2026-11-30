import asyncio
import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from .contracts import CurrentMetadata, MetadataCorrection, ImportInput, LookupInput, IngestionError, MAX_BYTES, SECRET
from .responses import Accepted, CorrectionReceipt, DocumentDetail, DocumentPage, Job, LookupPreview, SourceSpan, SpanPage
from .store import MESSAGES
from .removal import RemovalService


def import_error(code,status=None,retryable=False):
    if code not in MESSAGES: code="WORKER_FAILED"
    statuses={"METADATA_IDENTITY_CONFLICT":409,"METADATA_REVISION_CONFLICT":409,"REMOVAL_CONFLICT":409,"IDEMPOTENCY_CONFLICT":409,"NOT_FOUND":404,"RETRY_NOT_ALLOWED":409,"INVALID_ORIGIN":403,"TOO_LARGE":413,"UNSUPPORTED_TYPE":415,"DATABASE_UNAVAILABLE":503,"WORKER_FAILED":503,"LOOKUP_UNAVAILABLE":503,"LOOKUP_EXPIRED":409,"LOOKUP_MISMATCH":409}
    return JSONResponse(status_code=status or statuses.get(code,422),content={"code":code,"message":MESSAGES[code],"request_id":str(uuid4()),"retryable":retryable})


class ImportBodyLimit:
    def __init__(self,app): self.app=app

    async def __call__(self,scope,receive,send):
        path=scope.get('path','')
        registry=path.startswith('/api/v1/registry/')
        if scope["type"]!="http" or scope.get("method")!="POST" or (not registry and path not in {"/api/v1/documents","/api/v1/sources/lookup"}):
            return await self.app(scope,receive,send)
        headers=dict(scope.get("headers",[]))
        limit=MAX_BYTES+300000 if headers.get(b"content-type",b"").startswith(b"multipart/form-data;") else 300000
        if path=="/api/v1/sources/lookup": limit=8192
        if registry: limit=65536
        try: announced=int(headers.get(b"content-length",b"0"))
        except ValueError: announced=limit+1
        if announced>limit:
            if registry:
                from app.registry.routes import registry_error
                from app.retrieval.providers import RetrievalError
                return await registry_error(RetrievalError('INVALID_REQUEST'))(scope,receive,send)
            return await import_error("TOO_LARGE")(scope,receive,send)
        total=0
        async def bounded_receive():
            nonlocal total
            message=await receive()
            total+=len(message.get("body",b""))
            if total>limit:
                if registry:
                    from app.retrieval.providers import RetrievalError
                    raise RetrievalError('INVALID_REQUEST')
                raise IngestionError("TOO_LARGE")
            return message
        await self.app(scope,bounded_receive,send)


def check_origin(request):
    if request.headers.get("sec-fetch-site")=="cross-site" or request.headers.get("origin") not in (None,"http://127.0.0.1:3000","http://localhost:3000"):
        raise IngestionError("INVALID_ORIGIN")


def router_for(service):
    router=APIRouter(prefix="/api/v1")

    @router.post("/sources/lookup",response_model=LookupPreview,openapi_extra={"requestBody":{"required":True,"content":{"application/json":{"schema":{"type":"object","required":["url"],"additionalProperties":False,"properties":{"url":{"type":"string","minLength":1,"maxLength":2000}}}}}}})
    async def lookup(request:Request):
        check_origin(request)
        try:
            async with asyncio.timeout(5):
                if request.headers.get("content-type","").split(";",1)[0].lower()!="application/json":
                    raise IngestionError("INVALID_REQUEST")
                body=LookupInput.model_validate(await request.json())
        except (ValidationError,ValueError,TypeError,json.JSONDecodeError,TimeoutError,StarletteHTTPException):
            raise IngestionError("INVALID_REQUEST") from None
        return await run_in_threadpool(service.lookup,body.url)

    @router.post("/documents",response_model=Accepted,status_code=202,openapi_extra={"requestBody":{"required":True,"content":{"application/json":{"schema":{"$ref":"#/components/schemas/ImportInput"}},"multipart/form-data":{"schema":{"type":"object","required":["metadata","file"],"properties":{"metadata":{"type":"string","description":"JSON ImportInput with kind=upload"},"file":{"type":"string","format":"binary"}}}}}}})
    async def submit(request:Request):
        check_origin(request)
        key=request.headers.get("idempotency-key")
        if not key: raise IngestionError("INVALID_REQUEST")
        try:
            async with asyncio.timeout(10):
                media=request.headers.get("content-type","").split(";",1)[0].lower()
                upload=None
                if media=="application/json":
                    body=ImportInput.model_validate(await request.json())
                elif media=="multipart/form-data":
                    async with request.form(max_files=1,max_fields=1,max_part_size=300000) as form:
                        if len(form.multi_items())!=2 or set(form.keys())!={"metadata","file"}: raise IngestionError("INVALID_REQUEST")
                        file=form["file"]
                        if not isinstance(file,UploadFile) or file.content_type not in {"application/pdf",""}: raise IngestionError("UNSUPPORTED_TYPE")
                        body=ImportInput.model_validate_json(form["metadata"])
                        if body.kind!="upload": raise IngestionError("INVALID_REQUEST")
                        upload=await file.read(MAX_BYTES+1)
                else: raise IngestionError("UNSUPPORTED_TYPE")
            return await run_in_threadpool(service.submit,body,key,upload)
        except (ValidationError,ValueError,TypeError,json.JSONDecodeError,TimeoutError,StarletteHTTPException):
            raise IngestionError("INVALID_REQUEST") from None

    @router.get("/documents",response_model=DocumentPage)
    def documents(cursor:UUID|None=None,limit:int=Query(20,ge=1,le=100),q:str=Query("",max_length=200),status:Literal["received","parsed","needs_review","quarantined","failed"]|None=None,
                  publication_year:int|None=Query(None,ge=1600,le=2200),
                  source_type:Literal["primary_research","review","abstract","supplement","unknown"]|None=None,
                  human_status:Literal["human","nonhuman","unknown"]|None=None):
        if SECRET.search(q): raise IngestionError("INVALID_REQUEST")
        return service.store.list_documents(cursor,limit,q,status,publication_year=publication_year,
                                            source_type=source_type,human_status=human_status)

    async def small_body(request,maximum):
        try:
            async with asyncio.timeout(3):
                body=bytearray()
                async for chunk in request.stream():
                    if len(body)+len(chunk)>maximum: raise IngestionError("INVALID_REQUEST")
                    body.extend(chunk)
                return bytes(body)
        except TimeoutError:
            raise IngestionError("INVALID_REQUEST") from None

    @router.patch("/documents/{document_id}", response_model=CorrectionReceipt,
                  openapi_extra={"parameters":[{"in":"header","name":"Idempotency-Key","required":True,
                                                "schema":{"type":"string","format":"uuid"}}],
                                 "requestBody":{"required":True,"content":{"application/json":{"schema":{
                      "type":"object","additionalProperties":False,
                      "required":["expected_metadata_revision_id","metadata","reason"],"properties":{
                          "expected_metadata_revision_id":{"type":"string","format":"uuid"},
                          "reason":{"type":"string","minLength":1,"maxLength":1000},
                          "metadata":{"allOf":[{"$ref":"#/components/schemas/CurrentMetadata"}],
                                      "required":list(CurrentMetadata.model_fields)}}}}}}})
    async def correct_metadata(document_id: UUID, request: Request):
        check_origin(request)
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
            raise IngestionError("INVALID_REQUEST")
        try:
            key = UUID(request.headers.get("idempotency-key", ""))
            data = MetadataCorrection.model_validate_json(await small_body(request, 300000))
        except (ValueError, TypeError):
            raise IngestionError("INVALID_REQUEST") from None
        return await run_in_threadpool(service.store.correct_metadata, document_id, data, key)

    @router.delete("/documents/{document_id}",status_code=202)
    @router.post("/documents/{document_id}/remove",status_code=202)
    async def remove(document_id:UUID,request:Request):
        check_origin(request)
        if request.headers.get("content-type","").split(";")[0].lower()!="application/json":
            raise IngestionError("INVALID_REQUEST")
        def closed(pairs):
            if len(dict(pairs))!=len(pairs): raise ValueError()
            return dict(pairs)
        try:
            data=json.loads(await small_body(request,512),object_pairs_hook=closed)
            if type(data) is not dict or set(data)!={"confirm_document_id","expected_version_id"}: raise ValueError()
        except (TypeError,ValueError):
            raise IngestionError("INVALID_REQUEST") from None
        return await run_in_threadpool(RemovalService(service).remove,document_id,data["confirm_document_id"],data["expected_version_id"],request.headers.get("idempotency-key"))

    @router.get("/removals/{job_id}")
    def removal(job_id:UUID):
        return RemovalService(service).get(job_id)

    @router.post("/removals/{job_id}/retry",status_code=202)
    async def retry_removal(job_id:UUID,request:Request):
        check_origin(request)
        await small_body(request,0)
        return await run_in_threadpool(RemovalService(service).retry,job_id)

    @router.get("/documents/{document_id}",response_model=DocumentDetail)
    def detail(document_id:UUID):
        result=service.store.detail(document_id)
        if result is None: raise IngestionError("NOT_FOUND")
        return result

    @router.get("/documents/{document_id}/spans",response_model=SpanPage)
    def spans(document_id:UUID,version_id:UUID,cursor:int|None=Query(None,ge=0),limit:int=Query(20,ge=1,le=100)):
        return service.store.spans(document_id,version_id,cursor,limit)

    @router.get("/sources/spans/{span_id}",response_model=SourceSpan)
    def span(span_id:UUID):
        result=service.store.span(span_id)
        if result is None: raise IngestionError("NOT_FOUND")
        return result

    @router.get("/jobs/{job_id}",response_model=Job)
    def job(job_id:UUID):
        result=service.store.job(job_id)
        if result is None: raise IngestionError("NOT_FOUND")
        return result

    @router.post("/jobs/{job_id}/retry",response_model=Job)
    async def retry(job_id:UUID,request:Request):
        check_origin(request)
        # Retry changes only the durable job status, never its immutable input.
        try:
            async with asyncio.timeout(5):
                total=0
                async for chunk in request.stream():
                    total+=len(chunk)
                    if total>512: raise IngestionError("INVALID_REQUEST")
        except TimeoutError:
            raise IngestionError("INVALID_REQUEST") from None
        return await run_in_threadpool(service.store.retry,job_id)

    return router
