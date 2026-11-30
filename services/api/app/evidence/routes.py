from uuid import UUID, uuid4
from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from app.retrieval.providers import RetrievalError
from app.retrieval.hybrid_routes import hybrid_error
from app.retrieval.routes import body, request_schema
from .contracts import DraftInput, DraftResult

MESSAGES={
    'DRAFT_UNAVAILABLE':'Evidence drafting is temporarily unavailable.',
    'DRAFT_BUDGET_EXCEEDED':'The local budget does not admit this draft.',
    'DRAFT_INCOMPLETE':'This draft did not complete and cannot be replayed automatically.',
    'DRAFT_LIMIT_REACHED':'The active draft limit has been reached.',
}
def draft_error(error):
    if error.code not in MESSAGES: return hybrid_error(error)
    status=429 if error.code in {'DRAFT_BUDGET_EXCEEDED','DRAFT_LIMIT_REACHED'} else 409 if error.code=='DRAFT_INCOMPLETE' else 503
    return JSONResponse(status_code=status,content={'code':error.code,'message':MESSAGES[error.code],'request_id':str(uuid4()),'retryable':bool(error.retryable)})

def call(operation,*args):
    try: return DraftResult.model_validate(operation(*args))
    except RetrievalError: raise
    except Exception: raise RetrievalError('DRAFT_UNAVAILABLE',retryable=True) from None

def router_for(service):
    router=APIRouter(prefix='/api/v1/evidence-drafts')
    @router.post('',response_model=DraftResult,status_code=202,openapi_extra=request_schema(DraftInput))
    async def create(request:Request, background_tasks:BackgroundTasks):
        value,key=await body(request,DraftInput,True)
        result=await run_in_threadpool(call,service.create,value.context_id,value.question,key)
        if result.status=='queued' and not result.cached:
            background_tasks.add_task(service.process,result.id,value.question)
        return result
    @router.get('/{identity}',response_model=DraftResult)
    def get(identity:UUID): return call(service.get,identity)
    return router
