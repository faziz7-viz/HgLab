"""Small bounded same-origin API surface; no caller-supplied provider filters."""
import asyncio
from uuid import UUID, uuid4
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from app.ingestion.contracts import IngestionError
from app.ingestion.routes import check_origin
from .providers import RetrievalError
from .responses import Options, Snapshot, SnapshotAccepted, SnapshotPage, SearchResult, SnapshotInput, SearchInput, RetryInput
from .service import LOCAL_CODES, PROVIDER_CODES

MESSAGES={
 'INVALID_REQUEST':'Use the supported fields and bounded values.',
 'INVALID_ORIGIN':'Use the local application to make this request.',
 'NOT_FOUND':'The selected local record was not found.',
 'IDEMPOTENCY_CONFLICT':'This request key was already used for different input.',
 'SNAPSHOT_NOT_READY':'Prepare this snapshot before searching.',
 'SNAPSHOT_REVOKED':'A selected source changed or is no longer eligible. Prepare a new snapshot.',
 'RETRY_NOT_ALLOWED':'This snapshot cannot be retried.',
 'DENSE_LIMIT_EXCEEDED':'The selected input exceeds the dense diagnostic limit.',
 'DENSE_BUDGET_EXCEEDED':'The local embedding budget does not admit this operation.',
 'DENSE_STAGE_INCOMPLETE':'The dense operation did not complete. Review its local stages.',
 'EMBEDDING_UNCERTAIN':'An earlier embedding operation has uncertain usage and requires local reconciliation.',
 'RECONCILIATION_INCOMPLETE':'The index has not yet confirmed the complete snapshot.',
 'SEARCH_INCOMPLETE':'This search did not complete. Submit a new search when the provider is available.',
 'DENSE_UNAVAILABLE':'The dense diagnostic is temporarily unavailable.',
}
for code in PROVIDER_CODES:
    MESSAGES[code]='The configured dense provider is unavailable or returned an incompatible response.'
MESSAGES['provider_not_configured']='Configure the local OpenAI and Pinecone credentials and an existing compatible index.'
MESSAGES['index_not_ready']='The existing Pinecone index is not ready.'
MESSAGES['index_configuration_invalid']='The existing Pinecone index does not match the required dense configuration.'


def retrieval_error(error):
    code=error.code if error.code in MESSAGES else 'DENSE_UNAVAILABLE'
    status=403 if code=='INVALID_ORIGIN' else 404 if code=='NOT_FOUND' else 409 if code in {'IDEMPOTENCY_CONFLICT','SNAPSHOT_NOT_READY','SNAPSHOT_REVOKED','RETRY_NOT_ALLOWED','SEARCH_INCOMPLETE','EMBEDDING_UNCERTAIN'} else 429 if code=='DENSE_BUDGET_EXCEEDED' else 422 if code in {'INVALID_REQUEST','DENSE_LIMIT_EXCEEDED'} else 503
    return JSONResponse(status_code=status,content={'code':code,'message':MESSAGES[code],'request_id':str(uuid4()),'retryable':bool(error.retryable)})


def call_service(model,operation,*args):
    try: return model.model_validate(operation(*args))
    except (RetrievalError,DatabaseError): raise
    except Exception: raise RetrievalError('DENSE_UNAVAILABLE',retryable=True) from None


async def body(request,model,key=False,*,maximum=8192):
    try:
        check_origin(request)
        async with asyncio.timeout(5):
            if request.headers.get('content-type','').split(';',1)[0].lower()!='application/json': raise RetrievalError('INVALID_REQUEST')
            size=int(request.headers.get('content-length','0'))
            if not 0<=size<=maximum: raise RetrievalError('INVALID_REQUEST')
            raw=bytearray()
            async for part in request.stream():
                raw.extend(part)
                if len(raw)>maximum: raise RetrievalError('INVALID_REQUEST')
            value=model.model_validate_json(raw)
            identity=UUID(request.headers.get('idempotency-key','')) if key else None
            return value,identity
    except IngestionError: raise RetrievalError('INVALID_ORIGIN') from None
    except (ValidationError,ValueError,TypeError,TimeoutError,HTTPException): raise RetrievalError('INVALID_REQUEST') from None


def request_schema(model):
    return {'requestBody':{'required':True,'content':{'application/json':{'schema':model.model_json_schema()}}}}


def router_for(service):
    router=APIRouter(prefix='/api/v1')
    @router.get('/dense/options',response_model=Options)
    def options(): return call_service(Options,service.options)
    @router.post('/corpus-snapshots',response_model=SnapshotAccepted,status_code=202,openapi_extra=request_schema(SnapshotInput))
    async def submit(request:Request):
        value,key=await body(request,SnapshotInput,True)
        return await run_in_threadpool(call_service,SnapshotAccepted,service.submit,value.chunk_set_ids,key)
    @router.get('/corpus-snapshots',response_model=SnapshotPage)
    def snapshots(): return call_service(SnapshotPage,service.list_snapshots)
    @router.get('/corpus-snapshots/{identity}',response_model=Snapshot)
    def snapshot(identity:UUID): return call_service(Snapshot,service.get_snapshot,identity)
    @router.post('/corpus-snapshots/{identity}/retry',response_model=SnapshotAccepted,status_code=202,openapi_extra=request_schema(RetryInput))
    async def retry(identity:UUID,request:Request):
        await body(request,RetryInput)
        return await run_in_threadpool(call_service,SnapshotAccepted,service.retry,identity)
    @router.post('/dense/search',response_model=SearchResult,openapi_extra=request_schema(SearchInput))
    async def search(request:Request):
        value,key=await body(request,SearchInput,True)
        return await run_in_threadpool(call_service,SearchResult,service.search,value.snapshot_id,value.question,key)
    @router.get('/dense/searches/{identity}',response_model=SearchResult)
    def saved_search(identity:UUID): return call_service(SearchResult,service.get_search,identity)
    return router
