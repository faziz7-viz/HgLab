"""Manual terminal traces; no graph state or provider content crosses the wire.

Stable children derive from persisted stage/call keys. Telemetry retries reuse
IDs without executing science. Intervals retain actual parallel branch timing.
"""
import json
import math
import os
import re
import signal
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid5

from langsmith import Client
from langsmith.utils import get_env_var
import requests
from urllib3.util.retry import Retry

from .graph import ALL_STAGES, stages_for
from .views import ERRORS, TERMINAL
from app.evidence.verifier import LEGACY_CHECKER_VERSION, SUPPORTED_CHECKER_VERSIONS

IDS=set('run_id workspace_id corpus_snapshot_id evidence_registry_snapshot_id search_id context_id draft_id assessment_id'.split())
HASHES={'configuration_hash','query_hash','filter_hash'}
COUNTS={'registry_revision':2147483647,'execution_ms':120000,'elapsed_ms':2147483647,
        'retry_count':2,'generation_calls':5,'embedding_calls':1,'rerank_calls':1,'repair_count':1,
        'graph_queries':3,'input_tokens':200000,'output_tokens':10000,'candidate_count':80,
        'evidence_count':8,'claim_count':8,'supported_claims':8,'rejected_count':1600}
BOOLS={'diagnostics_redacted','uncertain','cached','reused'}
COSTS={'new_estimated_usd','reused_estimated_usd','reserved_usd','uncertain_usd'}
ENUMS={'milestone':{'M11','M15'},'profile_id':{'papers-m11-v1','papers-opentargets-m15-v1'},'stage':set(ALL_STAGES),
       'operation':{'evidence_review','embedding','dense_query','rerank','extract','draft','support','repair','recheck'},
       'status':TERMINAL|{'succeeded','skipped'},'terminal_status':TERMINAL,
       'answer_status':{'pending','supported','partial','insufficient'},'cost_status':{'partial','unknown'},
       'graph_status':{'pending','ready','stale','unavailable','truncated','not_assessed'},
       'model':{'gpt-5.4-mini-2026-03-17','text-embedding-3-small','bge-reranker-v2-m3'},
       'checker_version':SUPPORTED_CHECKER_VERSIONS}
SAFE=IDS|HASHES|COUNTS.keys()|BOOLS|COSTS|ENUMS.keys()|{'candidate_ids','candidate_ranks','evidence_ids'}
OPERATIONS={'embedding':('retrieve_dense',1),'dense_query':('retrieve_dense',1),'rerank':('rerank',1),
            'extract':('extract_evidence',1),'draft':('draft_answer',1),'support':('verify_citations',1),
            'repair':('repair',2),'recheck':('recheck',2)}
DELIVERY_SECONDS=15


@contextmanager
def _delivery_deadline():
    # This dedicated worker/CLI runs on the main thread. Do not replace another
    # alarm or silently fall back to a per-read timeout in a different context.
    if threading.current_thread() is not threading.main_thread() or not hasattr(signal,'setitimer'):
        raise ValueError('Bounded trace delivery unavailable')
    if signal.getitimer(signal.ITIMER_REAL)!=(0.,0.):raise ValueError('Trace timer already active')
    deadline=time.monotonic()+DELIVERY_SECONDS
    prior=signal.getsignal(signal.SIGALRM)
    def expire(*_):raise TimeoutError('Trace delivery deadline')
    signal.signal(signal.SIGALRM,expire)
    signal.setitimer(signal.ITIMER_REAL,DELIVERY_SECONDS)
    try:
        yield deadline
        if time.monotonic()>=deadline:raise TimeoutError('Trace delivery deadline')
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,prior)


class TraceSession(requests.Session):
    """One fixed upload endpoint, no redirects/proxies, bounded acknowledgments."""
    def __init__(self):
        super().__init__();self.trust_env=False

    def get_redirect_target(self,response):
        # Requests otherwise prepares response.next and buffers a redirect body
        # even with allow_redirects=False. Reject it before that hidden read.
        return None

    def request(self,method,url,**kwargs):
        if method.upper()!='POST' or url!='https://api.smith.langchain.com/runs' or kwargs.get('params') or kwargs.get('proxies'):
            raise ValueError('Unconfigured trace endpoint')
        kwargs.update(allow_redirects=False,stream=True,timeout=(.5,1.5))
        kwargs['headers']={**kwargs.get('headers',{}),'Accept-Encoding':'identity'}
        response=super().request(method,url,**kwargs)
        try:
            if 300<=response.status_code<400:raise ValueError('Trace redirect refused')
            if response.headers.get('Content-Encoding','identity').lower()!='identity':raise ValueError('Encoded trace response refused')
            length=response.headers.get('Content-Length')
            if length is not None and (not length.isascii() or not length.isdecimal() or len(length)>10 or int(length)>65536):
                raise ValueError('Trace response exceeds bound')
            body=bytearray()
            chunks=[response._content] if response._content is not False else response.iter_content(chunk_size=4096)
            for chunk in chunks:
                if len(body)+len(chunk)>65536:raise ValueError('Trace response exceeds bound')
                body.extend(chunk)
            response._content=bytes(body);response._content_consumed=True
            return response
        finally:response.close()


def _uuid(value):
    text=str(value)
    if str(UUID(text))!=text:raise ValueError('Invalid trace identity')
    return text


def _number(value, maximum, *, integer=False):
    if (type(value) not in ((int,) if integer else (int,float)) or
            not math.isfinite(value) or not 0<=value<=maximum):
        raise ValueError('Invalid trace number')
    return value


def _time(value):
    if not isinstance(value,datetime) or value.tzinfo is None:raise ValueError('Invalid trace time')
    return value.astimezone(timezone.utc)


def _metadata(value):
    if not isinstance(value,dict) or set(value)-SAFE:raise ValueError('Invalid trace fields')
    if value.get('milestone') not in ENUMS['milestone'] or value.get('diagnostics_redacted') is not True:
        raise ValueError('Invalid trace identity')
    for key,item in value.items():
        if key in IDS:
            if not isinstance(item,str):raise ValueError('Invalid trace identity')
            _uuid(item)
        elif key in HASHES:
            if not isinstance(item,str) or not re.fullmatch('[0-9a-f]{64}',item):raise ValueError('Invalid trace hash')
        elif key in COUNTS:_number(item,COUNTS[key],integer=True)
        elif key in BOOLS:
            if type(item) is not bool:raise ValueError('Invalid trace boolean')
        elif key in COSTS:_number(item,5)
        elif key in ENUMS:
            if not isinstance(item,str) or item not in ENUMS[key]:raise ValueError('Invalid trace enum')
        elif key in ('candidate_ids','evidence_ids'):
            if not isinstance(item,list) or len(item)>(80 if key=='candidate_ids' else 8):raise ValueError('Invalid trace IDs')
            if any(not isinstance(v,str) for v in item) or len(set(item))!=len(item):raise ValueError('Invalid trace IDs')
            for entry in item:_uuid(entry)
        else:
            if not isinstance(item,list) or len(item)>80:raise ValueError('Invalid trace ranks')
            for rank in item:
                _number(rank,80,integer=True)
                if rank<1:raise ValueError('Invalid trace ranks')
    if 'candidate_ranks' in value and len(value['candidate_ranks'])!=len(value.get('candidate_ids',[])):
        raise ValueError('Invalid trace ranks')
    return value


def _sdk_metadata(values):
    # Guard SDK/environment metadata injection at the actual wire boundary too.
    return _metadata({k:v for k,v in values.items() if k in SAFE})


def project_data(view,row,attempts,stages,calls,*,workspace_id):
    """Pure complete validation before the first cloud request."""
    run_id=_uuid(view['run_id']);root=_uuid(row['trace_id']);workspace=_uuid(workspace_id)
    if run_id!=_uuid(row['id']) or view['status'] not in TERMINAL:raise ValueError('Trace is not terminal')
    if row.get('workspace_id') is not None and _uuid(row['workspace_id'])!=workspace:raise ValueError('Invalid trace workspace')
    start=_time(row['execution_started_at'] or row['created_at']);end=_time(row['finished_at'])
    if end<start:raise ValueError('Invalid trace time')
    base={'milestone':'M15' if view['profile_id']=='papers-opentargets-m15-v1' else 'M11','run_id':run_id,'workspace_id':workspace,'diagnostics_redacted':True}
    metadata={**base,**{k:view[k] for k in ('status','answer_status','profile_id','configuration_hash','query_hash','filter_hash',
               'corpus_snapshot_id','evidence_registry_snapshot_id','registry_revision','execution_ms')},
               'terminal_status':view['status'],'operation':'evidence_review','retry_count':view['resume_count'],
               **{k:view['usage'][k] for k in ('generation_calls','embedding_calls','rerank_calls','repair_count','graph_queries',
                      'new_estimated_usd','reused_estimated_usd','reserved_usd','uncertain_usd','cost_status','uncertain')}}
    for key in ('search_id','context_id','draft_id','assessment_id'):
        if view.get(key) is not None:metadata[key]=view[key]
    error=(view.get('error') or {}).get('code')
    if error is not None and error not in ERRORS:raise ValueError('Invalid trace error')
    allowed_stages=stages_for(view['profile_id'])
    if not isinstance(attempts,list) or len(attempts)>len(allowed_stages) or not isinstance(stages,list) or len(stages)>len(allowed_stages) or not isinstance(calls,list) or len(calls)>8:
        raise ValueError('Invalid trace bounds')
    stage_data={}
    for item in stages:
        key=(item['stage'],item['revision'])
        if key in stage_data or key[0] not in allowed_stages or type(key[1]) is not int or key[1]!=(2 if key[0] in ('repair','recheck') else 1):
            raise ValueError('Invalid trace stage key')
        if not isinstance(item['payload'],dict):raise ValueError('Invalid trace stage payload')
        stage_data[key]=item['payload']
    tree=[];indexed={};orders={}
    def append(identity,name,started,ended,meta,parent=None,error=None):
        if ended<started or started<start or ended>end:raise ValueError('Invalid trace interval')
        if parent is not None and (started<indexed[parent]['start_time'] or ended>indexed[parent]['end_time']):raise ValueError('Invalid child interval')
        _metadata(meta)
        order=(orders[parent]+'.' if parent else '')+started.strftime('%Y%m%dT%H%M%S%fZ')+identity
        node={'id':identity,'trace_id':root,'name':name,'run_type':'chain' if parent is None else 'tool',
              'start_time':started,'end_time':ended,'inputs':{},'outputs':{},'extra':{'metadata':meta},
              'dotted_order':order,'error':error}
        if parent:node['parent_run_id']=parent
        tree.append(node);indexed[identity]=node;orders[identity]=order
    append(root,'evidence_review',start,end,metadata,error=error)
    by_stage={}
    for attempt in attempts:
        name=attempt['stage'];revision=attempt['revision'];status=attempt['stage_status']
        if name not in allowed_stages or name in by_stage or type(revision) is not int or revision!=(2 if name in ('repair','recheck') else 1):raise ValueError('Invalid trace stage')
        if status not in ('running','succeeded','skipped'):raise ValueError('Invalid trace stage status')
        child_start=_time(attempt['started_at']);child_end=_time(attempt['completed_at'] or row['finished_at'])
        meta={**base,'stage':name,'status':status if status!='running' else 'cancelled' if view['status']=='cancelled' else 'failed',
              'elapsed_ms':max(0,int((child_end-child_start).total_seconds()*1000))}
        payload=stage_data.get((name,revision),{})
        if 'cached' in payload:meta.update(cached=payload['cached'],reused=payload['cached'])
        if name in ('retrieve_dense','retrieve_lexical') and 'branch' in payload:
            hits=payload['branch']['hits'];meta['candidate_ids']=[h['chunk_id'] for h in hits]
            meta['candidate_ranks']=[h['rank'] for h in hits];meta['candidate_count']=len(hits)
        if name=='extract_evidence' and 'records' in payload:
            meta['evidence_ids']=[r['evidence']['id'] for r in payload['records']];meta['evidence_count']=len(meta['evidence_ids'])
        if name in ('draft_answer','repair','verify_citations','recheck') and 'claims' in payload:
            meta['claim_count']=len(payload['claims'])
            if name in ('verify_citations','recheck'):
                meta['supported_claims']=sum(c['verification_status']=='supported' for c in payload['claims'])
                version=row.get('profile',{}).get('evidence',{}).get('checker_version',LEGACY_CHECKER_VERSION)
                if any(c.get('checker_version')!=version for c in payload.get('citations',[])):raise ValueError('Trace checker version mismatch')
                meta['checker_version']=version
        if name=='check_overlap' and 'status' in payload:
            meta.update(graph_status=payload['status'],graph_queries=len(payload['results']),registry_revision=view['registry_revision'])
        child=_uuid(uuid5(UUID(root),f'{name}:{revision}'));by_stage[name]=child
        append(child,name,child_start,child_end,meta,parent=root)
    seen=set()
    for call in calls:
        operation=call['operation'];revision=call['revision']
        if operation not in OPERATIONS or operation in seen or type(revision) is not int or revision!=OPERATIONS[operation][1]:raise ValueError('Invalid trace operation')
        seen.add(operation);parent=by_stage.get(OPERATIONS[operation][0])
        if parent is None or call['state'] not in ('submitted','received'):raise ValueError('Invalid trace call')
        submitted=_time(call['submitted_at'])
        received=_time(call['received_at']) if call['state']=='received' else end
        meta={**base,'operation':operation,'status':'succeeded' if call['state']=='received' else 'failed',
              'uncertain':call['actual_usd'] is None,'elapsed_ms':max(0,int((received-submitted).total_seconds()*1000))}
        for key in ('input_tokens','output_tokens'):
            if call.get(key) is not None:meta[key]=call[key]
        for source in ('actual_usd','reserved_usd'):
            if call[source] is not None and type(call[source]) not in (int,float,Decimal):raise ValueError('Invalid trace cost')
        held=float(call['reserved_usd']) if call['actual_usd'] is None else 0.
        meta.update(new_estimated_usd=float(call['actual_usd'] or 0),reserved_usd=held,
                    uncertain_usd=held,cost_status='partial')
        if operation=='embedding':meta['model']='text-embedding-3-small'
        elif operation=='rerank':meta['model']='bge-reranker-v2-m3'
        elif operation!='dense_query':meta['model']='gpt-5.4-mini-2026-03-17'
        append(_uuid(uuid5(UUID(root),f'call:{operation}:{revision}')),operation,submitted,received,meta,parent=parent,
               error='PROVIDER_OUTCOME_UNKNOWN' if call['state']=='submitted' else None)
    if len(json.dumps(tree,default=str,allow_nan=False).encode())>128000:raise ValueError('Trace exceeds bound')
    return tree


def project(service,identity):
    view=service.view(identity);row=service.get(identity)
    if _uuid(identity)!=view['run_id']:raise ValueError('Invalid trace run')
    with service.store.connect() as c:
        args=(service.settings.workspace_id,identity)
        attempts=c.execute('SELECT * FROM review_stage_attempts WHERE workspace_id=%s AND run_id=%s ORDER BY started_at,stage,revision',args).fetchall()
        stages=c.execute('SELECT stage,revision,payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s',args).fetchall()
        calls=c.execute('SELECT j.operation,j.revision,j.state,j.submitted_at,j.received_at,b.input_tokens,b.output_tokens,b.actual_usd,b.reserved_usd FROM review_call_journal j JOIN review_call_budgets b USING(workspace_id,run_id,operation,revision) WHERE j.workspace_id=%s AND j.run_id=%s',args).fetchall()
    return project_data(view,row,attempts,stages,calls,workspace_id=service.settings.workspace_id)


class WorkflowTrace:
    def __init__(self,service,*,client=None,enabled=None):
        self.service=service;self.enabled=service.settings.langsmith_enabled if enabled is None else enabled
        self.client=client
    def _make_client(self):
        if (any(name in os.environ for name in ('LANGSMITH_USE_PYO3_CLIENT','LANGCHAIN_USE_PYO3_CLIENT'))
                or get_env_var('USE_PYO3_CLIENT') is not None):
            raise ValueError('Alternate trace transport is unavailable')
        settings=self.service.settings
        return Client(api_url='https://api.smith.langchain.com',api_key=settings.langsmith_api_key.get_secret_value(),
                               session=TraceSession(),
                               auto_batch_tracing=False,hide_inputs=True,hide_outputs=True,hide_metadata=_sdk_metadata,
                               omit_traced_runtime_info=True,tracing_mode='langsmith',tracing_sampling_rate=1.0,
                               timeout_ms=(500,1500),retry_config=Retry(total=0),info={},disable_prompt_cache=True)

    def deliver(self,identity):
        delivery='disabled'
        if self.enabled:
            try:
                with _delivery_deadline() as deadline:
                    tree=project(self.service,identity)
                    if self.client is None:self.client=self._make_client()
                    for node in tree:
                        if time.monotonic()>=deadline:raise TimeoutError('Trace delivery deadline')
                        # Complete records need one request each; the SDK ignores
                        # create conflicts for an immutable telemetry-only replay.
                        self.client.create_run(project_name=self.service.settings.langsmith_project,**node)
                        if time.monotonic()>=deadline:raise TimeoutError('Trace delivery deadline')
                delivery='submitted'
            except Exception:
                delivery='failed'
        try:
            with self.service.store.connect() as c:
                c.execute('UPDATE review_runs SET trace_delivery_status=%s WHERE workspace_id=%s AND id=%s',(delivery,self.service.settings.workspace_id,identity))
        except Exception:
            return 'failed'
        return delivery

    def close(self):
        if self.client is not None:
            try:self.client.close(timeout=1)
            except Exception:pass
