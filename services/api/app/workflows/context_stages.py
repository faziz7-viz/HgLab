"""Durable M07 reranking and canonical context selection adapters."""
import time
from uuid import NAMESPACE_URL, uuid5

from psycopg.types.json import Jsonb

from app.context.contracts import ContextResult
from app.context.selection import parse_ranking, select
from app.context.service import CONFIG_HASH, FALLBACK, MODEL, PRICE
from app.retrieval.hybrid_contracts import Parameters
from app.retrieval.service import digest
from .service import ReviewError


class ContextStages:
    def __init__(self, context):
        self.context=context

    def _search(self, lease, search_id):
        lease.guard()
        run=lease.service.get(lease.run_id)
        search=self.context.hybrid.get_search(search_id)
        if (search['snapshot_id']!=str(run['corpus_snapshot_id']) or search['query_hash']!=run['input']['query_hash']
                or search['filters']!=run['input']['filters'] or search['parameters']!=Parameters().model_dump()):
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        return run,search

    def rerank(self, lease, search_id):
        deadline=time.monotonic()+15
        lease.service.begin_stage(lease,'rerank',1)
        run,search=self._search(lease,search_id)
        request_hash=digest({'search_id':search['id'],'query_hash':search['query_hash'],'configuration_hash':CONFIG_HASH})
        stage_hash=digest({'search_id':search['id'],'request_hash':request_hash})
        saved=lease.service.load_stage(lease,'rerank',1,stage_hash)
        if saved is not None: return saved
        candidates=search['results'][:30]
        identity=uuid5(NAMESPACE_URL,f'{self.context.settings.workspace_id}:review-context:{lease.run_id}')
        cached_result=None
        with self.context.store.serialized('context'):
            with self.context.store.connect() as c:
                c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.context.settings.workspace_id}:dense:budget',))
                owner=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.context.settings.workspace_id,lease.run_id)).fetchone()
                if not owner or owner['owner_token']!=lease.token or owner['status']!='running': raise ReviewError('WORKER_OWNERSHIP_LOST')
                if owner['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
                if owner['source_revoked_at']: raise ReviewError('SNAPSHOT_REVOKED')
                cached=c.execute('SELECT id,result FROM contexts WHERE workspace_id=%s AND request_hash=%s FOR UPDATE',
                                 (self.context.settings.workspace_id,request_hash)).fetchone()
                if cached and cached['result']:
                    cached_result=cached['id']
                elif cached and cached['id']!=identity:
                    previous=c.execute('SELECT o.run_id,r.status FROM review_context_owners o JOIN review_runs r ON r.workspace_id=o.workspace_id AND r.id=o.run_id WHERE o.workspace_id=%s AND o.context_id=%s',
                                       (self.context.settings.workspace_id,cached['id'])).fetchone()
                    legacy_call=c.execute('SELECT state FROM context_reservations WHERE workspace_id=%s AND context_id=%s LIMIT 1',
                                          (self.context.settings.workspace_id,cached['id'])).fetchone()
                    journal=c.execute("SELECT state FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND operation='rerank' AND revision=1",
                                      (self.context.settings.workspace_id,previous['run_id'])).fetchone() if previous else None
                    if journal and journal['state']=='submitted' or legacy_call and legacy_call['state']=='uncertain':
                        raise ReviewError('PROVIDER_OUTCOME_UNKNOWN')
                    if journal or legacy_call or previous and previous['status'] not in ('completed','insufficient','degraded','failed','cancelled'):
                        raise ReviewError('PROVIDER_UNAVAILABLE')
                    c.execute('DELETE FROM contexts WHERE workspace_id=%s AND id=%s',(self.context.settings.workspace_id,cached['id']))
                    cached=None
                if not cached:
                    c.execute('INSERT INTO contexts(id,workspace_id,search_id,request_hash) VALUES(%s,%s,%s,%s)',
                              (identity,self.context.settings.workspace_id,search['id'],request_hash))
                    c.execute('INSERT INTO review_context_owners(workspace_id,context_id,run_id) VALUES(%s,%s,%s)',
                              (self.context.settings.workspace_id,identity,lease.run_id))
        if cached_result:
            result=self.context.get(cached_result)
            own = cached_result == identity
            scores = ({str(i):entry['rerank_score'] for i,entry in enumerate(result['candidates']) if entry['rerank_score'] is not None}
                      if own and result['mode']=='reranked' else None)
            output={'context_id':result['id'],'cached':not own,'scores':scores,'mode':result['mode'],'usage':result['usage']}
            return lease.service.complete_stage(lease,'rerank',1,stage_hash,output)
        usage={'rerank_calls':0,'rerank_units':None,'estimated_rerank_usd':0.,'reserved_rerank_usd':0.,'uncertain':False,'cost_status':'partial'}
        scores=None; mode='empty' if not candidates else 'fused_fallback'
        if candidates and getattr(self.context.reranker,'configured',True):
            fingerprint=digest({'query_hash':search['query_hash'],'candidate_hash':digest(candidates),'configuration_hash':CONFIG_HASH})
            raw=lease.service.invoke_raw_once(lease,'rerank',1,fingerprint,
                    lambda timeout:self.context.reranker.rerank_raw(run['input']['normalized_question'],candidates,timeout_s=timeout),
                    timeout_cap=min(15,deadline-time.monotonic()))
            usage.update(rerank_calls=1,reserved_rerank_usd=PRICE,uncertain=True)
            try:
                response=self.context.reranker.parse_response(raw)
                scores=parse_ranking(response,len(candidates))
                units=response.get('usage',{}).get('rerank_units')
                if units is not None and (type(units) is not int or units<0): raise ValueError()
                lease.service.settle_call(lease,'rerank',1,PRICE)
                usage.update(rerank_units=units,estimated_rerank_usd=PRICE,uncertain=False)
                mode='reranked'
            except (ValueError,KeyError,TypeError):
                scores=None
        output={'context_id':str(identity),'cached':False,'scores':{str(k):v for k,v in scores.items()} if scores is not None else None,'mode':mode,'usage':usage}
        return lease.service.complete_stage(lease,'rerank',1,stage_hash,output)

    def select(self,lease,search_id,rerank_ref):
        lease.service.begin_stage(lease,'select_context',1)
        _,search=self._search(lease,search_id)
        rerank=lease.service.load_stage_ref(lease,'rerank',1,rerank_ref)['output']
        stage_hash=digest({'search_id':search['id'],'rerank_ref':str(rerank_ref),'configuration_hash':CONFIG_HASH})
        saved=lease.service.load_stage(lease,'select_context',1,stage_hash)
        if saved is not None: return saved
        if rerank['cached']:
            result=self.context.get(rerank['context_id'])
        else:
            candidates=search['results'][:30]
            scores={int(k):v for k,v in rerank['scores'].items()} if rerank['scores'] is not None else None
            rows,selected,tokens=select(candidates,scores)
            warnings=list(search['warnings'])
            if rerank['mode']=='fused_fallback': warnings.append(FALLBACK)
            with self.context.store.connect() as c:
                item=c.execute('SELECT created_at FROM contexts WHERE workspace_id=%s AND id=%s',(self.context.settings.workspace_id,rerank['context_id'])).fetchone()
            if not item: raise ReviewError('FILTER_SCOPE_MISMATCH')
            result={'id':rerank['context_id'],'search_id':search['id'],'snapshot_id':search['snapshot_id'], 'query_hash':search['query_hash'],
                    'configuration_hash':CONFIG_HASH,'created_at':item['created_at'].isoformat(),'cached':False,'mode':rerank['mode'],'model':MODEL,
                    'warnings':warnings,'candidates':rows,'context_chunk_ids':selected,'context_tokens':tokens,'usage':rerank['usage'],
                    'trace_id':str(uuid5(NAMESPACE_URL,f'{self.context.settings.workspace_id}:review-context-trace:{lease.run_id}')),'trace_delivery_status':'disabled'}
            result=ContextResult.model_validate(result).model_dump(mode='json')
            lease.guard()
            with self.context.store.connect() as c:
                owner=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.context.settings.workspace_id,lease.run_id)).fetchone()
                if not owner or owner['owner_token']!=lease.token or owner['status']!='running': raise ReviewError('WORKER_OWNERSHIP_LOST')
                if owner['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
                if owner['source_revoked_at']: raise ReviewError('SNAPSHOT_REVOKED')
                c.execute('UPDATE contexts SET result=%s WHERE workspace_id=%s AND id=%s AND result IS NULL',(Jsonb(result),self.context.settings.workspace_id,rerank['context_id']))
            result=self.context.get(rerank['context_id'])
        return lease.service.complete_stage(lease,'select_context',1,stage_hash,{'context_id':result['id'],'cached':rerank['cached']})
