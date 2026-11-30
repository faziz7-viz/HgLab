from uuid import UUID, uuid4
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from app.retrieval.providers import RetrievalError
from app.retrieval.hybrid_routes import hybrid_error
from app.retrieval.routes import body, request_schema
from .contracts import ContextInput, ContextResult

MESSAGES = {
    'CONTEXT_UNAVAILABLE': 'Context preparation is temporarily unavailable.',
    'CONTEXT_BUDGET_EXCEEDED': 'The local budget does not admit this context operation.',
    'CONTEXT_INCOMPLETE': 'This context operation did not complete and cannot be resent automatically.',
}

def context_error(error):
    if error.code not in MESSAGES: return hybrid_error(error)
    status = 429 if error.code == 'CONTEXT_BUDGET_EXCEEDED' else 409 if error.code == 'CONTEXT_INCOMPLETE' else 503
    return JSONResponse(status_code=status, content={'code':error.code, 'message':MESSAGES[error.code], 'request_id':str(uuid4()), 'retryable':bool(error.retryable)})

def call(operation, *args):
    try: return ContextResult.model_validate(operation(*args))
    except RetrievalError: raise
    except Exception: raise RetrievalError('CONTEXT_UNAVAILABLE', retryable=True) from None

def router_for(service):
    router = APIRouter(prefix='/api/v1/contexts')
    @router.post('', response_model=ContextResult, openapi_extra=request_schema(ContextInput))
    async def create(request: Request):
        value, key = await body(request, ContextInput, True)
        return await run_in_threadpool(call, service.create, value.search_id, value.question, key)
    @router.get('/{identity}', response_model=ContextResult)
    def get(identity: UUID): return call(service.get, identity)
    return router
