"""Durable M06 stage adapters; not yet connected to a worker or API."""
from uuid import NAMESPACE_URL, uuid5
import time

from psycopg.types.json import Jsonb

from app.retrieval.filters import FilterSpec, compile_pinecone, scope_counts
from app.retrieval.hybrid_contracts import Branch, Parameters, HybridSearchResult
from app.retrieval.service import digest, fingerprint, PRICE
from app.retrieval.providers import CONFIG_HASH, validate_vector
from app.retrieval.responses import Usage
from app.chunking.splitter import count_tokens
from app.graph.deadline import bounded_seconds
from .service import ReviewError


class RetrievalStages:
    def __init__(self, hybrid):
        self.hybrid = hybrid

    def prepare(self, lease):
        lease.guard()
        run = lease.service.get(lease.run_id)
        snapshot = self.hybrid.store.snapshot(run['corpus_snapshot_id'])
        spec = FilterSpec.model_validate(run['input']['filters'])
        _, _, identities = self.hybrid._resolved(snapshot,spec)
        request = self.hybrid._request(snapshot,run['input']['query_hash'],spec,Parameters())
        request_hash = digest(request)
        stage_hash = digest({'request_hash':request_hash,'scope_hash':digest(identities)})
        completed = lease.service.load_stage(lease,'prepare_retrieval',1,stage_hash)
        if completed is not None:
            return completed
        with self.hybrid.store.connect() as c:
            cached = c.execute('SELECT id FROM hybrid_searches WHERE workspace_id=%s AND request_hash=%s AND result IS NOT NULL ORDER BY created_at DESC LIMIT 1',
                               (self.hybrid.settings.workspace_id,request_hash)).fetchone()
        if cached:
            result = self.hybrid.get_search(cached['id'])
            output = {'search_id':result['id'],'cached':True,'request_hash':request_hash,'scope_hash':digest(identities)}
        else:
            identity=uuid5(NAMESPACE_URL,f'{self.hybrid.settings.workspace_id}:review-search:{lease.run_id}')
            lease.guard()
            with self.hybrid.store.connect() as c:
                owner = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                                  (self.hybrid.settings.workspace_id,lease.run_id)).fetchone()
                if not owner or owner['owner_token'] != lease.token or owner['status'] != 'running':
                    raise ReviewError('WORKER_OWNERSHIP_LOST')
                if owner['cancel_requested_at']:
                    raise ReviewError('CANCEL_REQUESTED')
                if owner['source_revoked_at']:
                    raise ReviewError('SNAPSHOT_REVOKED')
                c.execute('INSERT INTO hybrid_searches(id,workspace_id,snapshot_id,query_hash,request_hash,request) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING',
                          (identity,self.hybrid.settings.workspace_id,run['corpus_snapshot_id'],run['input']['query_hash'],request_hash,Jsonb(request)))
                saved=c.execute('SELECT * FROM hybrid_searches WHERE workspace_id=%s AND id=%s',(self.hybrid.settings.workspace_id,identity)).fetchone()
                if not saved or saved['request_hash'] != request_hash or saved['request'] != request:
                    raise ReviewError('CONFIGURATION_MISMATCH')
            output = {'search_id':str(identity),'cached':False,'request_hash':request_hash,'scope_hash':digest(identities)}
        return lease.service.complete_stage(lease,'prepare_retrieval',1,stage_hash,output)

    def lexical(self, lease, prepared_ref):
        with bounded_seconds(min(10,lease.guard())):
            return self._lexical(lease,prepared_ref)

    def _lexical(self, lease, prepared_ref):
        lease.service.begin_stage(lease,'retrieve_lexical',1)
        prepared=lease.service.load_stage_ref(lease,'prepare_retrieval',1,prepared_ref)['output']
        run=lease.service.get(lease.run_id)
        snapshot=self.hybrid.store.snapshot(run['corpus_snapshot_id'])
        _, _, identities=self.hybrid._resolved(snapshot,FilterSpec.model_validate(run['input']['filters']))
        if digest(identities) != prepared['scope_hash']:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        stage_hash=digest({'prepared_ref':str(prepared_ref),'scope_hash':prepared['scope_hash']})
        completed=lease.service.load_stage(lease,'retrieve_lexical',1,stage_hash)
        if completed is not None:
            return completed
        if prepared['cached']:
            branch=self.hybrid.get_search(prepared['search_id'])['branches']['lexical']
        else:
            hits=self.hybrid.lexical.search(run['corpus_snapshot_id'],run['input']['normalized_question'],identities,40) if identities else []
            branch={'status':'succeeded' if identities else 'skipped_empty_scope','hits':hits}
        branch=Branch.model_validate(branch).model_dump(mode='json')
        return lease.service.complete_stage(lease,'retrieve_lexical',1,stage_hash,
                                             {'branch':branch,'scope_hash':prepared['scope_hash'],'search_id':prepared['search_id']})

    def dense(self, lease, prepared_ref):
        branch_deadline=time.monotonic()+20
        lease.service.begin_stage(lease,'retrieve_dense',1)
        prepared=lease.service.load_stage_ref(lease,'prepare_retrieval',1,prepared_ref)['output']
        run=lease.service.get(lease.run_id)
        snapshot=self.hybrid.store.snapshot(run['corpus_snapshot_id'])
        parent,items,identities=self.hybrid._resolved(snapshot,FilterSpec.model_validate(run['input']['filters']))
        if digest(identities) != prepared['scope_hash']:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        stage_hash=digest({'prepared_ref':str(prepared_ref),'scope_hash':prepared['scope_hash']})
        completed=lease.service.load_stage(lease,'retrieve_dense',1,stage_hash)
        if completed is not None:
            return completed
        if prepared['cached']:
            result=self.hybrid.get_search(prepared['search_id'])
            output={'branch':result['branches']['dense'],'scope_hash':prepared['scope_hash'],'search_id':prepared['search_id'],
                    'usage':result['usage'],'rejected_count':result['rejected_count'],'warnings':result['warnings'],'cached':True}
        elif not identities:
            output={'branch':{'status':'skipped_empty_scope','hits':[]},'scope_hash':prepared['scope_hash'],
                    'search_id':prepared['search_id'],'usage':Usage().model_dump(),'rejected_count':0,'warnings':[],'cached':False}
        else:
            question=run['input']['normalized_question']
            query_hash=run['input']['query_hash']
            usage=Usage().model_dump()
            with self.hybrid.store.connect() as c:
                cached=c.execute('SELECT vector,fingerprint FROM dense_vectors WHERE workspace_id=%s AND config_hash=%s AND input_hash=%s',
                                 (self.hybrid.settings.workspace_id,CONFIG_HASH,query_hash)).fetchone()
                own_call=c.execute("SELECT state FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND operation='embedding' AND revision=1",(self.hybrid.settings.workspace_id,lease.run_id)).fetchone()
                uncertain=c.execute("SELECT 1 FROM dense_reservations r WHERE r.workspace_id=%s AND r.state='uncertain' AND (EXISTS(SELECT 1 FROM hybrid_searches s WHERE s.id=r.hybrid_search_id AND s.workspace_id=r.workspace_id AND s.query_hash=%s) OR EXISTS(SELECT 1 FROM dense_searches s WHERE s.id=r.search_id AND s.workspace_id=r.workspace_id AND s.query_hash=%s)) LIMIT 1",
                                    (self.hybrid.settings.workspace_id,query_hash,query_hash)).fetchone()
            if cached and not own_call:
                vector=validate_vector(cached['vector'])
                if fingerprint(vector) != cached['fingerprint']:
                    raise ReviewError('FILTER_SCOPE_MISMATCH')
                usage['cache_hits']=1
            else:
                if uncertain and not own_call:
                    raise ReviewError('PROVIDER_OUTCOME_UNKNOWN')
                embedding_hash=digest({'query_hash':query_hash,'config_hash':CONFIG_HASH})
                raw=lease.service.invoke_raw_once(lease,'embedding',1,embedding_hash,
                                                  lambda timeout:self.hybrid.dense.embeddings.embed_raw([question],timeout_s=timeout),
                                                  timeout_cap=min(20,branch_deadline-time.monotonic()))
                response=self.hybrid.dense.embeddings.parse_embedding_response(raw,1)
                tokens=response['input_tokens']
                if type(tokens) is not int or tokens<0 or tokens>count_tokens(question):
                    raise ReviewError('PROVIDER_RESPONSE_INVALID')
                vector=validate_vector(response['vectors'][0]);cost=tokens*PRICE['input_per_million']/1000000
                lease.service.settle_call(lease,'embedding',1,cost,input_tokens=tokens)
                lease.guard()
                with self.hybrid.store.connect() as c:
                    owner=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                                    (self.hybrid.settings.workspace_id,lease.run_id)).fetchone()
                    if not owner or owner['owner_token']!=lease.token or owner['status']!='running':
                        raise ReviewError('WORKER_OWNERSHIP_LOST')
                    if owner['cancel_requested_at'] or owner['source_revoked_at']:
                        raise ReviewError('CANCEL_REQUESTED' if owner['cancel_requested_at'] else 'SNAPSHOT_REVOKED')
                    c.execute('INSERT INTO dense_vectors(workspace_id,input_hash,config_hash,vector,fingerprint) VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                              (self.hybrid.settings.workspace_id,query_hash,CONFIG_HASH,Jsonb(vector),fingerprint(vector)))
                    persisted=c.execute('SELECT vector,fingerprint FROM dense_vectors WHERE workspace_id=%s AND input_hash=%s AND config_hash=%s',
                                        (self.hybrid.settings.workspace_id,query_hash,CONFIG_HASH)).fetchone()
                    if fingerprint(validate_vector(persisted['vector'])) != persisted['fingerprint']:
                        raise ReviewError('FILTER_SCOPE_MISMATCH')
                    vector=validate_vector(persisted['vector'])
                usage.update(embedding_calls=1,input_tokens=tokens,estimated_embedding_usd=cost,reserved_embedding_usd=.0008)
            filters=compile_pinecone(str(self.hybrid.settings.workspace_id),str(parent['id']),
                                     [member['version_id'] for member in parent['frozen']['members']],identities)
            query_request_hash=digest({'namespace':parent['namespace'],'vector_fingerprint':fingerprint(vector),
                                       'filters':filters,'top_k':40})
            def query_once(timeout):
                self.hybrid.dense.index.validate_index(timeout_s=min(5,timeout))
                remaining=min(lease.guard(),branch_deadline-time.monotonic())
                if remaining<=0: raise ReviewError('RUN_DEADLINE_EXCEEDED')
                return self.hybrid.dense.index.query_raw(parent['namespace'],vector,filters,40,timeout_s=min(20,remaining))
            raw=lease.service.invoke_raw_once(lease,'dense_query',1,query_request_hash,query_once,
                                              timeout_cap=min(20,branch_deadline-time.monotonic()))
            response=self.hybrid.dense.index.parse_query_response(raw,40)
            payload={'usage':usage,'rejected_count':0,'warnings':[]}
            hits=self.hybrid._validated_dense_hits(parent,items,identities,response,40,payload)
            branch=Branch.model_validate({'status':'succeeded','hits':hits}).model_dump(mode='json')
            output={'branch':branch,'scope_hash':prepared['scope_hash'],'search_id':prepared['search_id'],
                    'usage':usage,'rejected_count':payload['rejected_count'],'warnings':payload['warnings'],'cached':False}
        return lease.service.complete_stage(lease,'retrieve_dense',1,stage_hash,output)

    def fuse(self, lease, prepared_ref, dense_ref, lexical_ref):
        lease.service.begin_stage(lease,'fuse',1)
        prepared=lease.service.load_stage_ref(lease,'prepare_retrieval',1,prepared_ref)['output']
        dense=lease.service.load_stage_ref(lease,'retrieve_dense',1,dense_ref)['output']
        lexical=lease.service.load_stage_ref(lease,'retrieve_lexical',1,lexical_ref)['output']
        if any(branch['scope_hash']!=prepared['scope_hash'] or branch['search_id']!=prepared['search_id'] for branch in (dense,lexical)):
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        stage_hash=digest({'prepared_ref':str(prepared_ref),'dense_ref':str(dense_ref),'lexical_ref':str(lexical_ref)})
        completed=lease.service.load_stage(lease,'fuse',1,stage_hash)
        if completed is not None:
            return completed
        run=lease.service.get(lease.run_id)
        snapshot=self.hybrid.store.snapshot(run['corpus_snapshot_id'])
        spec=FilterSpec.model_validate(run['input']['filters']);params=Parameters()
        _,items,identities=self.hybrid._resolved(snapshot,spec)
        if digest(identities)!=prepared['scope_hash']:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        branches={'dense':dense['branch'],'lexical':lexical['branch']}
        with self.hybrid.store.connect() as c:
            saved=c.execute('SELECT * FROM hybrid_searches WHERE workspace_id=%s AND id=%s',
                            (self.hybrid.settings.workspace_id,prepared['search_id'])).fetchone()
        if not saved:
            raise ReviewError('FILTER_SCOPE_MISMATCH')
        if saved['result']:
            result=self.hybrid.get_search(saved['id'])
            if result['branches']!=branches:
                raise ReviewError('FILTER_SCOPE_MISMATCH')
        else:
            candidates=self.hybrid._candidates(items,branches,params)
            with self.hybrid.store.connect() as c:
                times=c.execute("SELECT stage,started_at,completed_at FROM review_stage_attempts WHERE workspace_id=%s AND run_id=%s AND revision=1 AND stage=ANY(%s)", (self.hybrid.settings.workspace_id,lease.run_id,['retrieve_dense','retrieve_lexical','fuse'])).fetchall()
                stamp=c.execute('SELECT statement_timestamp() AS now').fetchone()['now']
            events=[]
            for attempt in times:
                if attempt['stage']!='fuse' and not identities: continue
                end=attempt['completed_at'] or stamp
                events.append({'id':str(uuid5(NAMESPACE_URL,f"{self.hybrid.settings.workspace_id}:{lease.run_id}:{attempt['stage']}")),
                               'stage':attempt['stage'],'status':'succeeded','started_at':attempt['started_at'].isoformat(),
                               'ended_at':end.isoformat(),'elapsed_ms':max(0,(end-attempt['started_at']).total_seconds()*1000),'counts':{}})
            payload={'id':str(saved['id']),'snapshot_id':str(run['corpus_snapshot_id']),
                     'created_at':saved['created_at'].isoformat(),'query_hash':run['input']['query_hash'],
                     'configuration_hash':snapshot['configuration_hash'],'filters':spec.model_dump(),
                     'parameters':params.model_dump(),'cached':False,'retrieval_mode':'hybrid','branches':branches,
                     'results':candidates,'scope_counts':scope_counts(items,spec),
                     'candidate_count':len({hit['chunk_id'] for branch in branches.values() for hit in branch['hits']}),
                     'rejected_count':dense['rejected_count'],'warnings':dense['warnings'],'usage':dense['usage'],
                     'events':events,'trace_id':str(uuid5(NAMESPACE_URL,f'{self.hybrid.settings.workspace_id}:review-search-trace:{lease.run_id}')),
                     'trace_delivery_status':'disabled'}
            checked=HybridSearchResult.model_validate(payload)
            checked.events.sort(key=lambda event:(event.started_at,event.stage))
            payload=checked.model_dump(mode='json')
            lease.guard()
            self.hybrid.store.save_search(payload,completed=True)
            result=self.hybrid.get_search(saved['id'])
            if result['branches']!=branches:
                raise ReviewError('FILTER_SCOPE_MISMATCH')
        return lease.service.complete_stage(lease,'fuse',1,stage_hash,
                                             {'search_id':result['id'],'cached':prepared['cached']})
