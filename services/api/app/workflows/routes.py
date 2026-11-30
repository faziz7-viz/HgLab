"""Bounded same-origin run API."""
import asyncio
import json
import time
from uuid import UUID,uuid4

from fastapi import APIRouter,Request
from fastapi.responses import JSONResponse,StreamingResponse
from psycopg import Error as DatabaseError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.ingestion.routes import check_origin
from app.retrieval.providers import RetrievalError
from .checkpoints import postgres_saver
from .contracts import RunInput, RunView, RunEvent
from .service import ReviewError
from .views import ERRORS,TERMINAL


STATUS={'NOT_FOUND':404,'IDEMPOTENCY_CONFLICT':409,'SNAPSHOT_NOT_READY':409,'SNAPSHOT_REVOKED':409,
        'FILTER_SCOPE_MISMATCH':409,'CONFIGURATION_MISMATCH':409,'RUN_NOT_RESUMABLE':409,'EVENT_CURSOR_INVALID':409,
        'RUN_CONCURRENCY_LIMIT':429,'RUN_BUDGET_EXCEEDED':429,'DAILY_BUDGET_EXCEEDED':429,'REQUEST_TOO_LARGE':413,
        'CHECKPOINT_UNAVAILABLE':503,'INTERNAL_ERROR':503}


def run_error(code):
    if code not in ERRORS: code='INTERNAL_ERROR'
    status=STATUS.get(code,422)
    messages={'NOT_FOUND':'The review was not found.','ENRICHMENT_NOT_ENABLED':'External enrichment is not enabled.',
              'IDEMPOTENCY_CONFLICT':'The idempotency key belongs to a different request.',
              'RUN_NOT_RESUMABLE':'This review cannot be resumed.','EVENT_CURSOR_INVALID':'The event cursor is invalid.',
              'RUN_CONCURRENCY_LIMIT':'The workspace has reached its active review limit.',
              'DAILY_BUDGET_EXCEEDED':'The workspace daily budget is unavailable.',
              'REQUEST_TOO_LARGE':'The request body is too large.',
              'CHECKPOINT_UNAVAILABLE':'The review checkpoint service is unavailable.'}
    headers={'Retry-After':'2'} if status==429 else None
    return JSONResponse(status_code=status,headers=headers,content={'code':code,'message':messages.get(code,'The review request could not be completed.'),
                        'request_id':str(uuid4()),'retryable':False})


def _error(exc):
    if isinstance(exc,ReviewError): return run_error(str(exc))
    if isinstance(exc,RetrievalError): return run_error(exc.code)
    if isinstance(exc,DatabaseError): return run_error('CHECKPOINT_UNAVAILABLE')
    return run_error('INTERNAL_ERROR')


def _response(value,limit,status=200):
    try:
        encoded=json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    except (ValueError,TypeError,UnicodeError,RecursionError): return run_error('INTERNAL_ERROR')
    if len(encoded)>limit: return run_error('INTERNAL_ERROR')
    return JSONResponse(status_code=status,content=value)


def _run_wire(value):
    view=RunView.model_validate(value).model_dump(mode='json')
    if view['profile_id']=='papers-m11-v1':
        view.pop('external_context')
    return view


def _origin(request):
    try:check_origin(request)
    except Exception:raise ReviewError('INVALID_REQUEST') from None


async def _body(request, *, empty=False):
    _origin(request)
    maximum = 32768 if empty else 160000
    length=request.headers.get('content-length')
    if length:
        if not length.isascii() or not length.isdecimal() or len(length)>10: raise ReviewError('REQUEST_TOO_LARGE')
        if int(length)>maximum: raise ReviewError('REQUEST_TOO_LARGE')
    chunks=[];size=0
    async for part in request.stream():
        size+=len(part)
        if size>maximum:raise ReviewError('REQUEST_TOO_LARGE')
        chunks.append(part)
    raw=b''.join(chunks)
    if empty:
        if raw: raise ReviewError('INVALID_REQUEST')
        return None
    if request.headers.get('content-type','').split(';',1)[0].lower()!='application/json':raise ReviewError('INVALID_REQUEST')
    try:
        value=json.loads(raw)
        if not isinstance(value,dict):raise ValueError()
        return RunInput.model_validate(value).model_dump(mode='json')
    except ReviewError:raise
    except (ValueError,TypeError,UnicodeError,RecursionError,ValidationError):raise ReviewError('INVALID_REQUEST') from None


def _key(request):
    value=request.headers.get('idempotency-key')
    try:
        if not value or str(UUID(value))!=value:raise ValueError()
    except (ValueError,TypeError,AttributeError):raise ReviewError('INVALID_REQUEST') from None
    return value


def router_for(service,evidence,registry,graph,*,checkpointer_probe=None):
    router=APIRouter(prefix='/api/v1/runs')
    def probe():
        if checkpointer_probe is not None:return checkpointer_probe()
        try:
            with postgres_saver(service.settings.database_url.get_secret_value()):pass
        except Exception:raise ReviewError('CHECKPOINT_UNAVAILABLE') from None

    @router.post('')
    async def create(request:Request):
        try:
            body=await _body(request);key=_key(request)
            await run_in_threadpool(probe)
            accepted=await run_in_threadpool(service.admit,body,key)
            return _response(accepted,65536,200 if accepted['status'] in TERMINAL else 202)
        except Exception as error:return _error(error)

    @router.get('/{identity}')
    async def status(identity:str,request:Request):
        try:
            _origin(request)
            value=_run_wire(await run_in_threadpool(service.view,identity))
            return _response(value,1000000)
        except Exception as error:return _error(error)

    @router.get('/{identity}/evidence')
    async def get_evidence(identity:str,request:Request):
        try:
            _origin(request)
            def read():
                value=service.evidence_view(identity,evidence,registry)
                if value.get('external_context') is None and service.get(identity)['input']['profile_id']=='papers-m11-v1':
                    value.pop('external_context',None)
                return value
            return _response(await run_in_threadpool(read),3000000)
        except Exception as error:return _error(error)

    @router.get('/{identity}/overlap')
    async def get_overlap(identity:str,request:Request):
        try:
            _origin(request)
            return _response(await run_in_threadpool(service.overlap_view,identity,evidence,registry,graph),6100000)
        except Exception as error:return _error(error)

    @router.post('/{identity}/cancel')
    async def cancel(identity:str,request:Request):
        try:
            await _body(request,empty=True)
            before=await run_in_threadpool(service.get,identity)
            await run_in_threadpool(service.cancel,identity)
            view=_run_wire(await run_in_threadpool(service.view,identity))
            return _response({'run':view,'cancel_requested':view['cancel_requested_at'] is not None},1000000,200 if before['status'] in TERMINAL else 202)
        except Exception as error:return _error(error)

    @router.post('/{identity}/resume')
    async def resume(identity:str,request:Request):
        try:
            await _body(request,empty=True);key=_key(request)
            result=await run_in_threadpool(service.resume,identity,key)
            view=_run_wire(await run_in_threadpool(service.view,identity))
            return _response({'run':view,'reused':result['reused']},1000000,202)
        except Exception as error:return _error(error)

    @router.get('/{identity}/events')
    async def events(identity:str,request:Request):
        try:
            _origin(request)
            cursor=request.headers.get('last-event-id',request.query_params.get('after','0'))
            if not cursor.isascii() or not cursor.isdecimal() or len(cursor)>19 or int(cursor)>9223372036854775807:
                raise ReviewError('EVENT_CURSOR_INVALID')
            after=int(cursor)
            initial=await run_in_threadpool(service.events,identity,after)
        except Exception as error:return _error(error)
        async def stream():
            nonlocal after,initial
            started=time.monotonic();heartbeat=started
            while initial or time.monotonic()-started<60:
                batch=initial;initial=[]
                if not batch: batch=await run_in_threadpool(service.events,identity,after)
                for event in batch:
                    try:event=RunEvent.model_validate(event).model_dump(mode='json')
                    except ValidationError:return
                    raw=json.dumps(event,ensure_ascii=False,allow_nan=False,separators=(',',':'))
                    if len(raw.encode())>4096:return
                    after=event['seq']
                    yield f'id: {after}\nevent: {event["type"]}\ndata: {raw}\n\n'
                    if event['type'] in ('completed','failed','cancelled'):return
                current=await run_in_threadpool(service.get,identity)
                if current['status'] in TERMINAL:
                    # The terminal transaction may commit after the preceding
                    # batch read. Drain once more before closing the stream.
                    initial=await run_in_threadpool(service.events,identity,after)
                    if not initial:return
                    continue
                if await request.is_disconnected():return
                if time.monotonic()-heartbeat>=15:
                    yield ': heartbeat\n\n';heartbeat=time.monotonic()
                await asyncio.sleep(.5)
        return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})
    return router
