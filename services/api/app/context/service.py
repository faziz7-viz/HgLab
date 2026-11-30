from uuid import UUID, uuid4
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from app.chunking.splitter import count_tokens
from app.retrieval.providers import RetrievalError, normalize_input, input_hash
from app.retrieval.service import digest, now
from app.retrieval.hybrid_service import HybridService
from .budget import total
from .contracts import ContextResult
from .reranker import Reranker, MODEL, API_VERSION
from .selection import parse_ranking, select
from .store import ContextStore

PRICE = 0.002
CONFIG = {'model': MODEL, 'api_version': API_VERSION, 'truncate': 'NONE', 'candidates': 30, 'top_n': 10,
          'chunks': 8, 'per_document': 2, 'tokens': 6000, 'price_usd': PRICE, 'version': 'm07-context-v1'}
CONFIG_HASH = digest(CONFIG)
FALLBACK = 'Reranking was unavailable; the original fused order is shown.'

class ContextService:
    def __init__(self, settings, *, hybrid=None, reranker=None, tracer=None):
        self.settings = settings
        self.hybrid = hybrid or HybridService(settings, tracer=tracer)
        self.store = ContextStore(settings)
        self.reranker = reranker or Reranker(settings)
        self.tracer = tracer

    def _key(self, key):
        return self.hybrid.dense._validate_key(key)

    def get(self, identity):
        with self.store.connect() as c:
            row = c.execute('SELECT * FROM contexts WHERE workspace_id=%s AND id=%s', (self.settings.workspace_id, identity)).fetchone()
        if not row: raise RetrievalError('NOT_FOUND')
        search = self.hybrid.get_search(row['search_id'])
        if not row['result']: raise RetrievalError('CONTEXT_INCOMPLETE')
        try:
            result = ContextResult.model_validate(row['result']).model_dump(mode='json')
            if (result['id'] != str(row['id']) or result['search_id'] != search['id'] or result['snapshot_id'] != search['snapshot_id']
                or result['query_hash'] != search['query_hash'] or result['configuration_hash'] != CONFIG_HASH
                or row['request_hash'] != digest({'search_id': search['id'], 'query_hash': search['query_hash'], 'configuration_hash': CONFIG_HASH})):
                raise ValueError()
            entries = result['candidates']
            canonical = search['results'][:30]
            if [x['candidate'] for x in entries] != canonical: raise ValueError()
            scores = None if result['mode'] != 'reranked' else {i: x['rerank_score'] for i, x in enumerate(entries) if x['rerank_score'] is not None}
            if result['mode'] == 'reranked' and (not scores or len(scores) > 10): raise ValueError()
            rows, selected, tokens = select(canonical, scores)
            if rows != entries or selected != result['context_chunk_ids'] or tokens != result['context_tokens']:
                raise ValueError()
            if (result['mode'] == 'empty') != (not canonical): raise ValueError()
            return result
        except (ValidationError, KeyError, ValueError, TypeError):
            raise RetrievalError('FILTER_SCOPE_MISMATCH') from None

    def create(self, search_id, question, key):
        key = self._key(key)
        try: search_id = UUID(str(search_id))
        except (ValueError, TypeError): raise RetrievalError('INVALID_REQUEST') from None
        if not isinstance(question, str) or not 1 <= len(question) <= 2000: raise RetrievalError('INVALID_REQUEST')
        question = normalize_input(question)
        if not question or count_tokens(question) > 1000: raise RetrievalError('INVALID_REQUEST')
        with self.store.serialized('context'):
            events = []
            started = now()
            search = self.hybrid.get_search(search_id)
            events.append({'stage':'validate_scope','started_at':started,'ended_at':now(),'status':'succeeded'})
            if input_hash(question) != search['query_hash']: raise RetrievalError('INVALID_REQUEST')
            request_hash = digest({'search_id': search['id'], 'query_hash': search['query_hash'], 'configuration_hash': CONFIG_HASH})
            previous = self.store.idempotent('context', key, request_hash)
            if previous:
                result = self.get(previous); result['cached'] = True; return result
            candidates = search['results'][:30]
            will_call = bool(candidates and getattr(self.reranker, 'configured', True))
            reservation = uuid4() if will_call else None
            with self.store.connect() as c:
                row = c.execute('SELECT id,result FROM contexts WHERE workspace_id=%s AND request_hash=%s', (self.settings.workspace_id, request_hash)).fetchone()
                if row:
                    if not row['result']: raise RetrievalError('CONTEXT_INCOMPLETE')
                    result = self.get(row['id']); result['cached'] = True
                    self.store.bind_key(c, 'context', key, request_hash, row['id'])
                    return result
                if will_call:
                    c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'{self.settings.workspace_id}:dense:budget',))
                    uncertain = c.execute("SELECT 1 FROM context_reservations r JOIN contexts x ON x.id=r.context_id AND x.workspace_id=r.workspace_id WHERE r.workspace_id=%s AND x.search_id=%s AND r.state='uncertain' LIMIT 1", (self.settings.workspace_id,search_id)).fetchone()
                    if uncertain: raise RetrievalError('CONTEXT_INCOMPLETE')
                    if total(c, self.settings.workspace_id) + PRICE > 5 or PRICE > .25: raise RetrievalError('CONTEXT_BUDGET_EXCEEDED')
                identity = uuid4()
                c.execute('INSERT INTO contexts(id,workspace_id,search_id,request_hash) VALUES(%s,%s,%s,%s)', (identity,self.settings.workspace_id,search_id,request_hash))
                self.store.bind_key(c,'context',key,request_hash,identity)
                if will_call:
                    c.execute("INSERT INTO context_reservations(id,workspace_id,context_id,reserved_usd,state) VALUES(%s,%s,%s,%s,'uncertain')", (reservation,self.settings.workspace_id,identity,PRICE))
            trace_id = str(uuid4())
            audit = {'id':str(identity), 'search_id':search['id'], 'snapshot_id':search['snapshot_id'],
                     'configuration_hash':CONFIG_HASH, 'model':MODEL, 'trace_id':trace_id,
                     'trace_delivery_status':'pending' if self.settings.langsmith_enabled else 'disabled',
                     'status':'running', 'candidate_count':len(candidates), 'context_count':0,
                     'usage':None, 'events':list(events)}
            self.store.save_audit(identity, audit)
            scores = None
            usage = {'rerank_calls': 0, 'rerank_units': None, 'estimated_rerank_usd': 0.0, 'reserved_rerank_usd': 0.0, 'uncertain': False, 'cost_status': 'partial'}
            mode = 'empty' if not candidates else 'fused_fallback'
            warnings = list(search['warnings'])
            started = now()
            if will_call:
                usage.update(rerank_calls=1, reserved_rerank_usd=PRICE, uncertain=True)
                audit['usage'] = dict(usage)
                audit['events'] = events + [{'stage':'rerank','started_at':started,'ended_at':None,'status':'running'}]
                self.store.save_audit(identity, audit)
                try:
                    response = self.reranker.rerank(question, candidates)
                    scores = parse_ranking(response, len(candidates))
                    units = response.get('usage', {}).get('rerank_units')
                    if units is not None and (type(units) is not int or units < 0): raise ValueError()
                    with self.store.connect() as c:
                        c.execute("UPDATE context_reservations SET state='settled',actual_usd=%s WHERE id=%s AND workspace_id=%s", (PRICE,reservation,self.settings.workspace_id))
                    usage.update(rerank_units=units, estimated_rerank_usd=PRICE, uncertain=False)
                    mode = 'reranked'
                except Exception:
                    scores = None
            events.append({'stage':'rerank','started_at':started,'ended_at':now(),'status':'succeeded' if mode == 'reranked' else 'failed' if usage['rerank_calls'] else 'skipped'})
            audit.update(usage=dict(usage), events=list(events))
            self.store.save_audit(identity, audit)
            if mode == 'fused_fallback': warnings.append(FALLBACK)
            # Revalidate membership and every canonical candidate after egress.
            started = now()
            try:
                current = self.hybrid.get_search(search_id)
                if current != search: raise RetrievalError('FILTER_SCOPE_MISMATCH')
            except Exception:
                events.append({'stage':'finalize','started_at':started,'ended_at':now(),'status':'failed'})
                audit.update(status='failed',events=list(events))
                self.store.save_audit(identity,audit)
                raise
            events.append({'stage':'finalize','started_at':started,'ended_at':now(),'status':'succeeded'})
            started = now()
            rows, selected, tokens = select(candidates, scores)
            events.append({'stage':'select_context','started_at':started,'ended_at':now(),'status':'succeeded'})
            result = {'id':str(identity), 'search_id':search['id'], 'snapshot_id':search['snapshot_id'], 'query_hash':search['query_hash'],
                      'configuration_hash':CONFIG_HASH, 'created_at':events[0]['started_at'], 'cached':False, 'mode':mode, 'model':MODEL,
                      'warnings':warnings, 'candidates':rows, 'context_chunk_ids':selected, 'context_tokens':tokens,
                      'usage':usage, 'trace_id':trace_id, 'trace_delivery_status':'disabled'}
            ContextResult.model_validate(result)
            if self.tracer and hasattr(self.tracer, 'record_context'):
                try: result['trace_delivery_status'] = self.tracer.record_context(result, self.settings.workspace_id, events)
                except Exception: result['trace_delivery_status'] = 'failed'
            audit.update(status='succeeded', events=list(events), context_count=len(selected), trace_delivery_status=result['trace_delivery_status'])
            with self.store.connect() as c:
                c.execute('UPDATE contexts SET result=%s,audit=%s WHERE id=%s AND workspace_id=%s', (Jsonb(result),Jsonb(audit),identity,self.settings.workspace_id))
            return self.get(identity)
