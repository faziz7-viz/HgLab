"""Small same-origin hybrid API with fixed safe errors and closed contracts."""
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from psycopg import Error as DatabaseError
from starlette.concurrency import run_in_threadpool

from .hybrid_contracts import Options, SnapshotAccepted, SnapshotPage, HybridSnapshot, SnapshotInput, SearchInput, HybridSearchResult
from .providers import RetrievalError
from .responses import RetryInput
from .routes import body, request_schema, MESSAGES, retrieval_error

HYBRID_MESSAGES = {
    'HYBRID_STAGE_INCOMPLETE': 'The hybrid operation did not complete. Review its local stages.',
    'HYBRID_UNAVAILABLE': 'Hybrid passage retrieval is temporarily unavailable.',
    'FILTER_SCOPE_MISMATCH': 'The selected filter scope could not be verified. Prepare a new snapshot.',
}


def hybrid_error(error):
    if error.code in MESSAGES:
        return retrieval_error(error)
    code = error.code if error.code in HYBRID_MESSAGES else 'HYBRID_UNAVAILABLE'
    return JSONResponse(status_code=409 if code == 'FILTER_SCOPE_MISMATCH' else 503,
                        content={'code': code, 'message': HYBRID_MESSAGES[code], 'request_id': str(uuid4()), 'retryable': bool(error.retryable)})


def call_service(model, operation, *args):
    try:
        return model.model_validate(operation(*args))
    except RetrievalError:
        raise
    except (DatabaseError, Exception):
        raise RetrievalError('HYBRID_UNAVAILABLE', retryable=True) from None


def router_for(service):
    router = APIRouter(prefix='/api/v1/hybrid')

    @router.get('/options', response_model=Options)
    def options():
        return call_service(Options, service.options)

    @router.post('/snapshots', response_model=SnapshotAccepted, status_code=202, openapi_extra=request_schema(SnapshotInput))
    async def submit(request: Request):
        value, key = await body(request, SnapshotInput, True)
        return await run_in_threadpool(call_service, SnapshotAccepted, service.submit, value.dense_snapshot_id, key)

    @router.get('/snapshots', response_model=SnapshotPage)
    def snapshots():
        return call_service(SnapshotPage, service.list_snapshots)

    @router.get('/snapshots/{identity}', response_model=HybridSnapshot)
    def snapshot(identity: UUID):
        return call_service(HybridSnapshot, service.get_snapshot, identity)

    @router.post('/snapshots/{identity}/retry', response_model=SnapshotAccepted, status_code=202, openapi_extra=request_schema(RetryInput))
    async def retry(identity: UUID, request: Request):
        await body(request, RetryInput)
        return await run_in_threadpool(call_service, SnapshotAccepted, service.retry, identity)

    @router.post('/search', response_model=HybridSearchResult, openapi_extra=request_schema(SearchInput))
    async def search(request: Request):
        value, key = await body(request, SearchInput, True, maximum=160000)
        return await run_in_threadpool(call_service, HybridSearchResult, service.search, value.snapshot_id, value.question, value.filters, value.parameters, key)

    @router.get('/searches/{identity}', response_model=HybridSearchResult)
    def saved_search(identity: UUID):
        return call_service(HybridSearchResult, service.get_search, identity)

    return router
