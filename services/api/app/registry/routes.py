"""Bounded local registry API."""
import asyncio
import json
from uuid import UUID, uuid4
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from app.ingestion.routes import check_origin
from app.ingestion.contracts import IngestionError
from app.retrieval.providers import RetrievalError
from .contracts import AssertionInput, RecordInput, ReviewInput, AssessmentInput, ValidateCountInput

MESSAGES = {'INVALID_REQUEST':(400,'Use the supported fields and bounded values.'), 'INVALID_ORIGIN':(403,'Use the local application to make this request.'),
            'NOT_FOUND':(404,'The selected local record was not found.'), 'REGISTRY_CONFLICT':(409,'The registry changed or the request key was already used.'),
            'REGISTRY_SOURCE_UNAVAILABLE':(409,'A selected source is no longer available.'), 'REGISTRY_LIMIT_REACHED':(429,'The registry limit has been reached.'),
            'REGISTRY_UNAVAILABLE':(503,'The registry is temporarily unavailable.')}

def registry_error(error):
    code=error.code if error.code in MESSAGES else 'REGISTRY_UNAVAILABLE'
    status,message=MESSAGES[code]
    return JSONResponse(status_code=status,content={'code':code,'message':message,'request_id':str(uuid4()),'retryable':status==503})

async def body(request, model=None, key=False):
    try:
        check_origin(request)
        async with asyncio.timeout(5):
            size=int(request.headers.get('content-length','0'))
            if size<0 or size>65536: raise RetrievalError('INVALID_REQUEST')
            raw=bytearray()
            async for part in request.stream():
                raw.extend(part)
                if len(raw)>65536: raise RetrievalError('INVALID_REQUEST')
            if model:
                if request.headers.get('content-type','').split(';',1)[0].lower()!='application/json': raise RetrievalError('INVALID_REQUEST')
                value=model.model_validate_json(raw)
            else:
                if raw and json.loads(raw) != {}: raise RetrievalError('INVALID_REQUEST')
                value=None
            identity=UUID(request.headers.get('idempotency-key','')) if key else None
            return value,identity
    except IngestionError: raise RetrievalError('INVALID_ORIGIN') from None
    except (ValidationError,ValueError,TypeError,TimeoutError,json.JSONDecodeError): raise RetrievalError('INVALID_REQUEST') from None

def result(value):
    data=json.dumps(value,ensure_ascii=False,default=str).encode()
    if len(data)>2_000_000: raise RetrievalError('REGISTRY_LIMIT_REACHED')
    return JSONResponse(content=value)

def invoke(operation,*args):
    try: return operation(*args)
    except RetrievalError: raise
    except Exception: raise RetrievalError('REGISTRY_UNAVAILABLE',retryable=True) from None

def router_for(service):
    router=APIRouter(prefix='/api/v1/registry')
    @router.get('/fixtures')
    def fixtures(): return result(invoke(service.fixtures))
    @router.get('/fixtures/{slug}')
    def fixture(slug:str): return result(invoke(service.fixture_view,slug))
    @router.post('/fixtures/{slug}')
    async def seed(slug:str,request:Request):
        await body(request)
        return result(await run_in_threadpool(invoke,service.seed_fixture,slug))
    @router.get('/drafts/{draft_id}')
    def draft(draft_id:UUID,assessment_id:UUID|None=None): return result(invoke(service.draft_view,draft_id,assessment_id))
    @router.get('/snapshots/{identity}')
    def snapshot(identity:UUID): return result(invoke(service.snapshot_detail,identity))
    @router.get('/assessments/{identity}')
    def assessment(identity:UUID): return result(invoke(service.get_assessment,identity))
    @router.post('/assertions')
    async def assertion(request:Request):
        value,_=await body(request,AssertionInput)
        return result(await run_in_threadpool(invoke,service.create_assertion,value))
    @router.post('/records')
    async def record(request:Request):
        value,_=await body(request,RecordInput)
        return result(await run_in_threadpool(invoke,service.save_record,value))
    @router.post('/reviews')
    async def review(request:Request):
        value,_=await body(request,ReviewInput)
        return result(await run_in_threadpool(invoke,service.review,value))
    @router.post('/assessments')
    async def assess(request:Request):
        value,key=await body(request,AssessmentInput,True)
        return result(await run_in_threadpool(invoke,service.assess,value.draft_id,key))
    @router.post('/validate-count')
    async def validate(request:Request):
        value,_=await body(request,ValidateCountInput)
        return result(await run_in_threadpool(invoke,service.validate_count,value))
    return router
