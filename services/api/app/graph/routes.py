from uuid import UUID, uuid4
from fastapi import APIRouter, Request, BackgroundTasks
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from app.registry.routes import body
from app.retrieval.providers import RetrievalError
from .contracts import ProjectionInput, QueryInput
from .worker import run_event
import json

MESSAGES={'INVALID_REQUEST':(400,'Use the supported fields and bounded values.'),'INVALID_ORIGIN':(403,'Use the local application to make this request.'),
 'NOT_FOUND':(404,'The selected local record was not found.'),'GRAPH_CONFLICT':(409,'The request key conflicts with a previous request.'),
 'GRAPH_SOURCE_UNAVAILABLE':(409,'A selected source is no longer available.'),'GRAPH_LIMIT_REACHED':(429,'The graph limit has been reached.'),
 'GRAPH_UNAVAILABLE':(503,'The local graph is temporarily unavailable.')}

def graph_error(error):
    code=error.code if error.code in MESSAGES else 'GRAPH_UNAVAILABLE'; status,message=MESSAGES[code]
    return JSONResponse(status_code=status,content={'code':code,'message':message,'request_id':str(uuid4()),'retryable':status==503})

def result(value,status=200):
    if len(json.dumps(value,ensure_ascii=False).encode())>2_000_000: raise RetrievalError('GRAPH_LIMIT_REACHED')
    return JSONResponse(content=value,status_code=status)

def invoke(fn,*args):
    try: return fn(*args)
    except RetrievalError: raise
    except Exception: raise RetrievalError('GRAPH_UNAVAILABLE') from None

def router_for(service, worker=run_event):
    router=APIRouter(prefix='/api/v1/graph')
    @router.get('/assessments/{assessment_id}')
    def status(assessment_id:UUID): return result(invoke(service.status,assessment_id))
    @router.get('/results/{identity}')
    def saved(identity:UUID): return result(invoke(service.result,identity))
    @router.post('/projections')
    async def projection(request:Request, background_tasks:BackgroundTasks):
        value,key=await body(request,ProjectionInput,True)
        response=await run_in_threadpool(invoke,service.enqueue,value.assessment_id,key)
        if response['event']['status'] in ('pending','processing'): background_tasks.add_task(worker,service.settings,UUID(response['event']['id']))
        return result(response,202 if response['event']['status'] in ('pending','processing') else 200)
    @router.post('/query')
    async def query(request:Request):
        value,key=await body(request,QueryInput,True)
        return result(await run_in_threadpool(invoke,service.query,value,key))
    return router
