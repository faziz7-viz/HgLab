"""Bounded loopback brief and export endpoints; content never enters errors."""
import asyncio
import json
from uuid import uuid4
from fastapi import APIRouter,Request
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from app.ingestion.routes import check_origin
from .service import BriefError,identity
from . import contracts as C

STATUS={'INVALID_ORIGIN':403,'NOT_FOUND':404,'IDEMPOTENCY_CONFLICT':409,'REVISION_CONFLICT':409,
        'OPERATION_RETIRED':409,'BRIEF_LIMIT_REACHED':409,'RUN_UNAVAILABLE':409,'PARTIAL_ACK_REQUIRED':409,'SOURCE_UNAVAILABLE':409,
        'ILLUSTRATIVE_NOT_ALLOWED':409,'VERIFICATION_REQUIRED':409,'REVIEW_NOT_ALLOWED':409,
        'CONTENT_UNAVAILABLE':409,'INTEGRITY_FAILED':409,'REQUEST_TOO_LARGE':413,
        'DATABASE_UNAVAILABLE':503,'OPERATION_TIMEOUT':503,'INTERNAL_ERROR':503}
HEADERS={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}
MESSAGES={'OPERATION_RETIRED':'The original request key was retired and cannot publish a new operation.','REVISION_CONFLICT':'A newer brief revision exists. Reload before editing.',
          'IDEMPOTENCY_CONFLICT':'The saved key belongs to a different request.',
          'SOURCE_UNAVAILABLE':'The original source basis is unavailable.',
          'VERIFICATION_REQUIRED':'Verified export requires passing checks for this exact revision.',
          'PARTIAL_ACK_REQUIRED':'Explicitly acknowledge the partial or insufficient source answer.',
          'INVALID_ORIGIN':'Use the local application origin.',
          'NOT_FOUND':'The requested brief artifact was not found.',
          'REQUEST_TOO_LARGE':'The request body is too large.',
          'OPERATION_TIMEOUT':'The local operation exceeded its time limit.'}


def error_response(error):
    code=str(error) if isinstance(error,BriefError) else 'DATABASE_UNAVAILABLE' if isinstance(error,DatabaseError) else 'INTERNAL_ERROR'
    if code not in C.ERROR_CODES:code='INTERNAL_ERROR'
    value={'code':code,'message':MESSAGES.get(code,'The brief request could not be completed.'),'request_id':str(uuid4()),'retryable':False}
    return JSONResponse(status_code=STATUS.get(code,422),content=C.ErrorView.model_validate(value).model_dump(mode='json'),headers=HEADERS)


def _origin(request):
    try:check_origin(request)
    except Exception:raise BriefError('INVALID_ORIGIN') from None


def _query(request,*,revision=False):
    allowed={'revision'} if revision else set()
    values=list(request.query_params.multi_items())
    if any(k not in allowed for k,v in values) or len(values)>len(allowed):raise BriefError('INVALID_REQUEST')
    value=request.query_params.get('revision')
    return str(identity(value)) if value is not None else None


def _key(request):
    return identity(request.headers.get('idempotency-key'))


def _pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError('Duplicate JSON key')
        result[key]=value
    return result


async def _body(request,model):
    _origin(request);_query(request)
    length=request.headers.get('content-length')
    if length and (not length.isascii() or not length.isdecimal() or len(length)>10 or int(length)>32768):raise BriefError('REQUEST_TOO_LARGE')
    if request.headers.get('content-type','').split(';',1)[0].lower()!='application/json':raise BriefError('INVALID_REQUEST')
    raw=bytearray()
    try:
        async with asyncio.timeout(5):
            async for chunk in request.stream():
                raw.extend(chunk)
                if len(raw)>32768:raise BriefError('REQUEST_TOO_LARGE')
    except TimeoutError:raise BriefError('OPERATION_TIMEOUT') from None
    try:
        value=json.loads(raw,object_pairs_hook=_pairs)
        if not isinstance(value,dict):raise ValueError()
        return model.model_validate(value).model_dump(mode='json')
    except (ValueError,TypeError,UnicodeError,RecursionError,ValidationError):raise BriefError('INVALID_REQUEST') from None


def _response(value,model,status=200):
    checked=model.model_validate(value).model_dump(mode='json')
    if model in (C.BriefView,C.BriefMutation):
        brief=checked['brief'] if model is C.BriefMutation else checked
        if brief['provenance']['configuration']['profile_id']=='papers-m11-v1':
            brief.pop('external_context')
    if len(json.dumps(checked,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())>C.MAX_WIRE_BYTES:raise BriefError('BRIEF_LIMIT_REACHED')
    return JSONResponse(status_code=status,content=checked,headers=HEADERS)


def router_for(service):
    router=APIRouter(prefix='/api/v1')
    @router.post('/brief-operations/{key}/resolve')
    async def resolve(key:str,request:Request):
        try:
            body=await _body(request,C.ResolveInput)
            if identity(key)!=_key(request):raise BriefError('INVALID_REQUEST')
            value=await run_in_threadpool(service.resolve_operation,key,body)
            return _response(value,C.OperationResolution)
        except Exception as error:return error_response(error)

    @router.post('/briefs')
    async def create(request:Request):
        try:
            body=await _body(request,C.CreateInput);key=_key(request)
            value=await run_in_threadpool(service.create,body,key)
            return _response(value,C.BriefMutation,200 if value['reused'] else 201)
        except Exception as error:return error_response(error)

    @router.get('/briefs/{brief_id}')
    async def read(brief_id:str,request:Request):
        try:
            _origin(request);revision=_query(request,revision=True)
            value=await run_in_threadpool(service.get,brief_id,revision)
            return _response(value,C.BriefView)
        except Exception as error:return error_response(error)

    @router.patch('/briefs/{brief_id}')
    async def edit(brief_id:str,request:Request):
        try:
            body=await _body(request,C.EditInput);key=_key(request)
            value=await run_in_threadpool(service.edit,brief_id,body,key)
            return _response(value,C.BriefMutation)
        except Exception as error:return error_response(error)

    @router.post('/briefs/{brief_id}/verify')
    async def verify(brief_id:str,request:Request):
        try:
            body=await _body(request,C.VerifyInput);key=_key(request)
            value=await run_in_threadpool(service.verify,brief_id,body,key)
            return _response(value,C.BriefMutation)
        except Exception as error:return error_response(error)

    @router.post('/briefs/{brief_id}/reviews')
    async def review(brief_id:str,request:Request):
        try:
            body=await _body(request,C.ReviewInput);key=_key(request)
            value=await run_in_threadpool(service.review,brief_id,body,key)
            return _response(value,C.BriefMutation)
        except Exception as error:return error_response(error)

    @router.post('/briefs/{brief_id}/exports')
    async def export(brief_id:str,request:Request):
        try:
            body=await _body(request,C.ExportInput);key=_key(request)
            value=await run_in_threadpool(service.export,brief_id,body,key)
            return _response(value,C.ExportMutation,200 if value['reused'] else 201)
        except Exception as error:return error_response(error)

    @router.get('/exports/{export_id}')
    async def download(export_id:str,request:Request):
        try:
            _origin(request);_query(request)
            value=await run_in_threadpool(service.get_export,export_id)
            return _response(value,C.ExportView)
        except Exception as error:return error_response(error)
    return router
