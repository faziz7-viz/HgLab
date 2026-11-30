"""Bounded hybrid passage retrieval over immutable M05 membership.

PostgreSQL remains the source of text and authoritative eligibility. Preparation
only reads the parent's existing Pinecone namespace and cached dense vectors.
"""
from contextlib import contextmanager
import math
import time
from uuid import UUID, uuid4, uuid5, NAMESPACE_URL

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from app.chunking.splitter import count_tokens
from app.ingestion.contracts import REVIEWED_LISTS
from .filters import FilterSpec, compile_pinecone, matches_metadata, project_metadata, scope_counts
from .fusion import reciprocal_rank_fusion
from .hybrid_contracts import Parameters, HybridSnapshot, HybridSearchResult, HybridStage
from .hybrid_store import HybridStore
from .lexical import LexicalIndex, LEXICAL_CONFIG, LEXICAL_CONFIG_HASH
from .providers import CONFIG_HASH, RetrievalError, input_hash, normalize_input, validate_vector
from .responses import Usage
from .service import RetrievalService, LOCAL_CODES, PROVIDER_CODES, digest, fingerprint, now

INDEX_TIMEOUT = 120
SEARCH_TIMEOUT = 30
HYBRID_CODES = {'HYBRID_STAGE_INCOMPLETE', 'HYBRID_UNAVAILABLE', 'FILTER_SCOPE_MISMATCH'}


def safe_error(error):
    code = getattr(error, 'code', 'HYBRID_STAGE_INCOMPLETE')
    return code if code in LOCAL_CODES | PROVIDER_CODES | HYBRID_CODES else 'HYBRID_STAGE_INCOMPLETE'


class HybridService:
    def __init__(self, settings, *, embeddings=None, index=None, tracer=None, reconcile_wait=time.sleep):
        self.settings = settings
        self.store = HybridStore(settings)
        self.dense = RetrievalService(settings, embeddings=embeddings, index=index, tracer=tracer, reconcile_wait=reconcile_wait)
        self.lexical = LexicalIndex(self.store)
        self.tracer = tracer
        self.reconcile_wait = reconcile_wait

    def options(self):
        parents = [snapshot for snapshot in self.dense.list_snapshots()['items'] if snapshot['status'] == 'dense_ready']
        fields = ("human_status", *REVIEWED_LISTS)
        members = {member['metadata_revision_id']:member for parent in parents for member in parent['members']}
        available = set()
        if members:
            with self.store.connect() as c:
                revisions = c.execute("SELECT id,metadata FROM document_metadata_revisions WHERE workspace_id=%s "
                                      "AND id=ANY(%s::uuid[])", (self.settings.workspace_id, list(members))).fetchall()
            for revision in revisions:
                projection = project_metadata({'metadata':revision['metadata'], 'member':members[str(revision['id'])]})
                available.update(field for field in fields if projection.get(field))
        return {'dense_snapshots': parents, 'defaults': Parameters().model_dump(), 'lexical_config': LEXICAL_CONFIG,
                'unavailable_metadata': [field for field in fields if field not in available]}

    def _configuration(self, parent):
        return digest({'dense_configuration_hash': parent['configuration_hash'], 'lexical_config_hash': LEXICAL_CONFIG_HASH})

    def _scope(self, row):
        if row['state']['status'] == 'revoked':
            raise RetrievalError('SNAPSHOT_REVOKED')
        try:
            parent = self.dense.store.snapshot(row['dense_snapshot_id'])
            items = self.dense._eligible(parent)
            if parent['state']['status'] != 'dense_ready':
                raise RetrievalError('SNAPSHOT_REVOKED')
            frozen = row['frozen']
            if (frozen['dense_snapshot_id'] != str(parent['id']) or frozen['members'] != parent['frozen']['members']
                    or frozen['config'] != parent['frozen']['config'] or frozen['chunk_count'] != len(items)
                    or frozen['lexical_config_hash'] != LEXICAL_CONFIG_HASH
                    or frozen['configuration_hash'] != self._configuration(parent)
                    or row['configuration_hash'] != frozen['configuration_hash']):
                raise RetrievalError('SNAPSHOT_REVOKED')
            return parent, items
        except RetrievalError as error:
            if error.code not in {'SNAPSHOT_REVOKED', 'NOT_FOUND'}:
                raise
            self.store.revoke(row)
            raise RetrievalError('SNAPSHOT_REVOKED') from None

    def get_snapshot(self, identity):
        row = self.store.snapshot(identity)
        # An indexing checkpoint belongs to the active worker. Polling must not
        # overwrite it with a stale copy while a stage is being committed.
        if row['state']['status'] == 'ready':
            try:
                self._scope(row)
            except RetrievalError as error:
                if error.code != 'SNAPSHOT_REVOKED':
                    raise
            row = self.store.snapshot(identity)
        return HybridSnapshot.model_validate({**self.store.public_frozen(row), **row['state']}).model_dump(mode='json')

    def list_snapshots(self):
        with self.store.connect() as connection:
            rows = connection.execute('SELECT id FROM hybrid_snapshots WHERE workspace_id=%s ORDER BY created_at DESC,id LIMIT 20',
                                      (self.settings.workspace_id,)).fetchall()
        return {'items': [self.get_snapshot(row['id']) for row in rows], 'next_cursor': None}

    def _accepted(self, identity, reused):
        return {'snapshot': self.get_snapshot(identity), 'reused': reused, 'status_url': f'/api/v1/hybrid/snapshots/{identity}'}

    def submit(self, dense_snapshot_id, key):
        key = self.dense._validate_key(key)
        try:
            dense_snapshot_id = UUID(str(dense_snapshot_id))
        except (TypeError, ValueError):
            raise RetrievalError('INVALID_REQUEST') from None
        request_hash = digest({'dense_snapshot_id': str(dense_snapshot_id)})
        with self.store.serialized('hybrid'):
            previous = self.store.idempotent('hybrid_snapshot', key, request_hash)
            if previous:
                return self._accepted(previous, True)
            parent = self.dense.store.snapshot(dense_snapshot_id)
            self.dense._eligible(parent)
            if parent['state']['status'] != 'dense_ready':
                raise RetrievalError('SNAPSHOT_NOT_READY')
            configuration_hash = self._configuration(parent)
            with self.store.connect() as connection:
                previous = connection.execute('SELECT id FROM hybrid_snapshots WHERE workspace_id=%s AND configuration_hash=%s',
                                              (self.settings.workspace_id, configuration_hash)).fetchone()
                if previous:
                    identity = previous['id']
                else:
                    identity = uuid5(NAMESPACE_URL, f'{self.settings.workspace_id}:hybrid:{configuration_hash}')
                    frozen = {key: parent['frozen'][key] for key in ('config', 'members', 'chunk_count', 'max_attempts')}
                    frozen.update(id=str(identity), dense_snapshot_id=str(dense_snapshot_id), created_at=now(),
                                  configuration_hash=configuration_hash, lexical_config_hash=LEXICAL_CONFIG_HASH, trace_id=str(uuid4()))
                    state = {'status': 'indexing', 'attempt': 0, 'retryable': False, 'error_code': None,
                             'usage': Usage().model_dump(), 'events': [],
                             'trace_delivery_status': 'pending' if self.settings.langsmith_enabled else 'disabled'}
                    connection.execute('INSERT INTO hybrid_snapshots(id,workspace_id,dense_snapshot_id,configuration_hash,frozen) VALUES(%s,%s,%s,%s,%s)',
                                       (identity, self.settings.workspace_id, dense_snapshot_id, configuration_hash, Jsonb(frozen)))
                    connection.execute('INSERT INTO hybrid_snapshot_states(snapshot_id,workspace_id,status,payload) VALUES(%s,%s,%s,%s)',
                                       (identity, self.settings.workspace_id, 'indexing', Jsonb(state)))
                self.store.bind_key(connection, 'hybrid_snapshot', key, request_hash, identity)
            return self._accepted(identity, bool(previous))

    def retry(self, identity):
        with self.store.serialized('hybrid'):
            row = self.store.snapshot(identity)
            state = row['state']
            if state['status'] != 'failed' or not state['retryable'] or state['attempt'] >= 3:
                raise RetrievalError('RETRY_NOT_ALLOWED')
            self._scope(row)
            state.update(status='indexing', retryable=False, error_code=None)
            self.store.save_state(identity, state)
            return self._accepted(identity, False)

    @contextmanager
    def _stage(self, payload, name, save, **counts):
        event = HybridStage(id=uuid4(), stage=name, status='running', started_at=now(), counts=counts).model_dump(mode='json')
        payload['events'].append(event)
        save()
        started = time.monotonic()
        try:
            yield event
            event['status'] = 'succeeded'
        except Exception:
            event['status'] = 'failed'
            raise
        finally:
            event.update(ended_at=now(), elapsed_ms=round((time.monotonic() - started) * 1000, 3))
            save()

    def _deadline(self, deadline):
        if time.monotonic() >= deadline:
            raise RetrievalError('HYBRID_STAGE_INCOMPLETE', retryable=True)

    def _vectors(self, items):
        hashes = [input_hash(item['chunk']['embedding_input']) for item in items]
        with self.store.connect() as connection:
            rows = connection.execute('SELECT input_hash,vector,fingerprint FROM dense_vectors WHERE workspace_id=%s AND config_hash=%s AND input_hash=ANY(%s)',
                                      (self.settings.workspace_id, CONFIG_HASH, hashes)).fetchall()
        vectors = {}
        for row in rows:
            vector = validate_vector(row['vector'])
            if fingerprint(vector) != row['fingerprint']:
                raise RetrievalError('vector_invalid')
            vectors[row['input_hash']] = vector
        if set(vectors) != set(hashes):
            raise RetrievalError('RECONCILIATION_INCOMPLETE', retryable=True)
        return {item['chunk']['id']: vectors[input_hash(item['chunk']['embedding_input'])] for item in items}

    def _reconcile_dense(self, parent, items, deadline):
        vectors = self._vectors(items)
        expected = {item['chunk']['id']: {'id': item['chunk']['id'], 'values': vectors[item['chunk']['id']],
                                         'metadata': self.dense._metadata(parent, item, vectors[item['chunk']['id']])}
                    for item in items}
        self.dense.index.validate_index()
        for poll in range(3):
            fetched = {}
            identities = list(expected)
            for offset in range(0, len(identities), 100):
                self._deadline(deadline)
                fetched.update(self.dense.index.fetch(parent['namespace'], identities[offset:offset + 100]))
            self._deadline(deadline)
            valid = set(fetched) == set(expected) and self.dense.index.count(parent['namespace']) == len(expected)
            if valid:
                valid = all(isinstance(fetched[identity], dict) and fetched[identity].get('id') == identity
                            and fetched[identity].get('metadata') == record['metadata']
                            and self.dense._same_stored_vector(fetched[identity].get('values'), record['values'])
                            for identity, record in expected.items())
            if valid:
                return
            if poll < 2:
                self.reconcile_wait(0.2 * (poll + 1))
        raise RetrievalError('RECONCILIATION_INCOMPLETE', retryable=True)

    def _trace(self, row, payload, operation):
        if operation == 'search':
            self.dense._recover_usage(payload['usage'], f'hybrid_search:{payload["id"]}')
        if not self.tracer or not hasattr(self.tracer, 'record_hybrid'):
            return 'disabled'
        record = {'id': payload.get('id', str(row['id'])), 'trace_id': payload.get('trace_id', row['frozen']['trace_id']),
                  'workspace_id': str(self.settings.workspace_id), 'operation': operation, 'snapshot_id': str(row['id']),
                  'status': payload.get('status', 'succeeded'), 'created_at': payload.get('created_at', row['frozen']['created_at']),
                  'configuration_hash': row['configuration_hash'], 'chunk_count': row['frozen']['chunk_count'],
                  'candidate_count': payload.get('candidate_count', 0), 'rejected_count': payload.get('rejected_count', 0),
                  'error_code': payload.get('error_code'), 'usage': payload['usage'], 'events': payload['events']}
        if operation == 'search':
            record.update(filter_hash=digest(payload['filters']), parameters=payload['parameters'],
                          candidate_ids=[item['chunk_id'] for item in payload['results']],
                          candidate_ranks=[item['rank'] for item in payload['results']],
                          dense_ranks=[item['dense_rank'] for item in payload['results']],
                          lexical_ranks=[item['lexical_rank'] for item in payload['results']])
        try:
            status = self.tracer.record_hybrid(record)
            return status if status in {'disabled', 'pending', 'submitted', 'failed'} else 'failed'
        except Exception:
            return 'failed'

    def process_next(self):
        return self._process_pending()

    def process_snapshot(self, snapshot_id):
        """Process only this owned snapshot; busy or terminal targets are a no-op."""
        snapshot_id = self.dense._validate_key(snapshot_id)
        # Reject unknown/foreign targets even when another worker owns the lock.
        # Refetch under ownership below before using any mutable checkpoint.
        self.store.snapshot(snapshot_id)
        return self._process_pending(snapshot_id)

    def _process_pending(self, snapshot_id=None):
        with self.store.serialized('hybrid', blocking=False) as acquired:
            if not acquired:
                return False
            if snapshot_id is None:
                with self.store.connect() as connection:
                    selected = connection.execute("SELECT snapshot_id FROM hybrid_snapshot_states WHERE workspace_id=%s AND status='indexing' ORDER BY snapshot_id LIMIT 1",
                                                  (self.settings.workspace_id,)).fetchone()
                if not selected:
                    return False
                snapshot_id = selected['snapshot_id']
            row = self.store.snapshot(snapshot_id)
            state = row['state']
            if state['status'] != 'indexing':
                return False
            if state['attempt'] >= 3:
                state.update(status='failed', retryable=False, error_code='HYBRID_STAGE_INCOMPLETE')
                self.store.save_state(row['id'], state)
                return True
            state['attempt'] += 1
            deadline = time.monotonic() + INDEX_TIMEOUT
            self.dense._provider_deadline(deadline)
            save = lambda: self.store.save_state(row['id'], state)
            try:
                with self._stage(state, 'validate_scope', save, chunks=row['frozen']['chunk_count']):
                    parent, items = self._scope(row)
                with self._stage(state, 'index_lexical', save, chunks=len(items)):
                    self._deadline(deadline)
                    self.lexical.build(row['id'], items)
                with self._stage(state, 'reconcile_dense', save, expected=len(items)):
                    self._reconcile_dense(parent, items, deadline)
                with self._stage(state, 'reconcile_lexical', save, expected=len(items)):
                    self._deadline(deadline)
                    if not self.lexical.reconcile(row['id'], items):
                        raise RetrievalError('RECONCILIATION_INCOMPLETE', retryable=True)
                with self._stage(state, 'finalize', save, chunks=len(items)):
                    self._deadline(deadline)
                    self._scope(row)
                    state.update(status='ready', retryable=False, error_code=None)
            except Exception as error:
                code = safe_error(error)
                state.update(status='revoked' if code == 'SNAPSHOT_REVOKED' else 'failed', error_code=code,
                             retryable=bool(getattr(error, 'retryable', False)) and state['attempt'] < 3)
            state['trace_delivery_status'] = self._trace(row, state, 'index')
            save()
            return True

    def _resolved(self, row, spec):
        parent, items = self._scope(row)
        if row['state']['status'] != 'ready':
            raise RetrievalError('SNAPSHOT_NOT_READY')
        if not self.lexical.reconcile(row['id'], items):
            raise RetrievalError('RECONCILIATION_INCOMPLETE', retryable=True)
        identities = self.lexical.eligible_ids(row['id'], spec)
        expected = {item['chunk']['id'] for item in items if matches_metadata(project_metadata(item), spec)}
        # Equality matters: a missing SQL row must not silently shrink both
        # branches and present a successful, incomplete scope to the learner.
        if len(identities) != len(set(identities)) or set(identities) != expected:
            raise RetrievalError('FILTER_SCOPE_MISMATCH')
        return parent, items, sorted(identities)

    def _request(self, row, query_hash, spec, parameters):
        return {'snapshot_id': str(row['id']), 'configuration_hash': row['configuration_hash'], 'query_hash': query_hash,
                'filters': spec.model_dump(), 'parameters': parameters.model_dump(), 'lexical_version': LEXICAL_CONFIG['version']}

    def _dense_hits(self, parent, items, identities, vector, limit, payload, deadline):
        filters = compile_pinecone(str(self.settings.workspace_id), str(parent['id']),
                                   [member['version_id'] for member in parent['frozen']['members']], identities)
        self._deadline(deadline)
        response = self.dense.index.query(parent['namespace'], validate_vector(vector), filters, top_k=limit)
        self._deadline(deadline)
        return self._validated_dense_hits(parent, items, identities, response, limit, payload)

    def _validated_dense_hits(self, parent, items, identities, response, limit, payload):
        """Validate a bounded saved query response against the canonical source scope."""
        matches = response.get('matches') if isinstance(response, dict) else None
        if not isinstance(matches, list) or len(matches) > limit:
            raise RetrievalError('index_response_invalid')
        payload['usage']['read_units'] += self.dense._units(response, 'read_units')
        canonical = {item['chunk']['id']: item for item in items}
        allowed = set(identities)
        vectors = self._vectors(items)
        accepted = {}
        for match in matches:
            identity = match.get('id') if isinstance(match, dict) else None
            score = match.get('score') if isinstance(match, dict) else None
            valid = identity in allowed and isinstance(score, (float, int)) and not isinstance(score, bool) and math.isfinite(score) and -1.000001 <= score <= 1.000001
            if valid:
                expected = self.dense._metadata(parent, canonical[identity], vectors[identity])
                metadata = match.get('metadata')
                valid = isinstance(metadata, dict) and all(metadata.get(key) == value for key, value in expected.items())
            if not valid:
                payload['rejected_count'] += 1
                continue
            accepted[identity] = max(accepted.get(identity, -1), min(1, max(-1, float(score))))
        if payload['rejected_count']:
            payload['warnings'] = ['Some provider candidates were rejected because their scope or values did not match the selected snapshot.']
        return [{'chunk_id': identity, 'rank': rank, 'score': score, 'exact_match_count': 0}
                for rank, (identity, score) in enumerate(sorted(accepted.items(), key=lambda item: (-item[1], item[0])), 1)]

    def _candidates(self, items, branches, parameters):
        dense = {hit['chunk_id']: hit for hit in branches['dense']['hits']}
        lexical = {hit['chunk_id']: hit for hit in branches['lexical']['hits']}
        canonical = {item['chunk']['id']: item for item in items}
        fused = reciprocal_rank_fusion(list(dense), list(lexical), k=parameters.rrf_k, limit=parameters.fused_top_k)
        results = []
        for hit in fused:
            identity = hit['chunk_id']
            if identity not in canonical:
                raise RetrievalError('FILTER_SCOPE_MISMATCH')
            candidate = self.dense._candidate(canonical[identity], hit['score'], hit['rank'])
            candidate.update(dense_rank=hit['dense_rank'], lexical_rank=hit['lexical_rank'],
                             dense_score=dense[identity]['score'] if identity in dense else None,
                             lexical_score=lexical[identity]['score'] if identity in lexical else None)
            results.append(candidate)
        return results

    def get_search(self, identity):
        with self.store.connect() as connection:
            saved = connection.execute('SELECT * FROM hybrid_searches WHERE workspace_id=%s AND id=%s',
                                       (self.settings.workspace_id, identity)).fetchone()
        if not saved:
            raise RetrievalError('NOT_FOUND')
        row = self.store.snapshot(saved['snapshot_id'])
        try:
            request = saved['request']
            spec = FilterSpec.model_validate(request['filters'])
            parameters = Parameters.model_validate(request['parameters'])
            _, items, identities = self._resolved(row, spec)
            if not saved['result']:
                recovered = Usage().model_dump()
                self.dense._recover_usage(recovered, f'hybrid_search:{identity}')
                if recovered['uncertain']:
                    raise RetrievalError('EMBEDDING_UNCERTAIN')
                raise RetrievalError('SEARCH_INCOMPLETE')
            result = HybridSearchResult.model_validate(saved['result']).model_dump(mode='json')
            expected_request = self._request(row, saved['query_hash'], spec, parameters)
            if (request != expected_request or digest(request) != saved['request_hash']
                    or result['id'] != str(saved['id']) or result['snapshot_id'] != str(saved['snapshot_id'])
                    or result['query_hash'] != saved['query_hash'] or result['configuration_hash'] != row['configuration_hash']
                    or result['filters'] != request['filters'] or result['parameters'] != request['parameters']):
                raise RetrievalError('FILTER_SCOPE_MISMATCH')
            branches = result['branches']
            scope = set(identities)
            for name, limit in [('dense', parameters.dense_top_k), ('lexical', parameters.lexical_top_k)]:
                branch = branches[name]
                if len(branch['hits']) > limit or any(hit['chunk_id'] not in scope for hit in branch['hits']):
                    raise RetrievalError('FILTER_SCOPE_MISMATCH')
                if branch['status'] != ('succeeded' if scope else 'skipped_empty_scope'):
                    raise RetrievalError('FILTER_SCOPE_MISMATCH')
            if (branches != saved['audit'].get('branches') or result['scope_counts'] != scope_counts(items, spec)
                    or result['results'] != self._candidates(items, branches, parameters)
                    or result['candidate_count'] != len({hit['chunk_id'] for branch in branches.values() for hit in branch['hits']})):
                raise RetrievalError('FILTER_SCOPE_MISMATCH')
            self.dense._recover_usage(result['usage'], f'hybrid_search:{identity}')
            return result
        except (ValidationError, KeyError, TypeError, ValueError):
            raise RetrievalError('FILTER_SCOPE_MISMATCH') from None

    def search(self, snapshot_id, question, filters, parameters, key):
        key = self.dense._validate_key(key)
        try:
            snapshot_id = UUID(str(snapshot_id))
            spec = FilterSpec.model_validate(filters)
            parameters = Parameters.model_validate(parameters)
        except (ValidationError, ValueError, TypeError):
            raise RetrievalError('INVALID_REQUEST') from None
        if not isinstance(question, str) or not 1 <= len(question) <= 2000:
            raise RetrievalError('INVALID_REQUEST')
        question = normalize_input(question)
        if not question or count_tokens(question) > 1000:
            raise RetrievalError('DENSE_LIMIT_EXCEEDED')
        query_hash = input_hash(question)
        with self.store.serialized('hybrid'):
            deadline = time.monotonic() + SEARCH_TIMEOUT
            self.dense._provider_deadline(deadline)
            row = self.store.snapshot(snapshot_id)
            parent, items, identities = self._resolved(row, spec)
            request = self._request(row, query_hash, spec, parameters)
            request_hash = digest(request)
            previous = self.store.idempotent('hybrid_search', key, request_hash)
            if previous:
                result = self.get_search(previous)
                result['cached'] = True
                return result
            with self.store.connect() as connection:
                cached = connection.execute('SELECT id FROM hybrid_searches WHERE workspace_id=%s AND request_hash=%s AND result IS NOT NULL ORDER BY created_at DESC LIMIT 1',
                                            (self.settings.workspace_id, request_hash)).fetchone()
            if cached:
                result = self.get_search(cached['id'])
                result['cached'] = True
                with self.store.connect() as connection:
                    self.store.bind_key(connection, 'hybrid_search', key, request_hash, cached['id'])
                return result
            if identities:
                # A new key or changed retrieval settings must not resend an
                # embedding whose committed reservation is still uncertain.
                # The input hash is shared with M05's query-vector cache.
                with self.store.connect() as connection:
                    uncertain = connection.execute(
                        "SELECT 1 FROM dense_reservations r WHERE r.workspace_id=%s AND r.state='uncertain' AND ("
                        'EXISTS(SELECT 1 FROM hybrid_searches s WHERE s.id=r.hybrid_search_id AND s.workspace_id=r.workspace_id AND s.query_hash=%s) OR '
                        'EXISTS(SELECT 1 FROM dense_searches s WHERE s.id=r.search_id AND s.workspace_id=r.workspace_id AND s.query_hash=%s)) LIMIT 1',
                        (self.settings.workspace_id, query_hash, query_hash),
                    ).fetchone()
                if uncertain:
                    raise RetrievalError('EMBEDDING_UNCERTAIN')
            identity = uuid4()
            branch = {'status': 'succeeded' if identities else 'skipped_empty_scope', 'hits': []}
            payload = {'id': str(identity), 'snapshot_id': str(snapshot_id), 'created_at': now(), 'query_hash': query_hash,
                       'configuration_hash': row['configuration_hash'], 'filters': spec.model_dump(), 'parameters': parameters.model_dump(),
                       'cached': False, 'retrieval_mode': 'hybrid', 'branches': {'dense': dict(branch), 'lexical': dict(branch)},
                       'results': [], 'scope_counts': scope_counts(items, spec), 'candidate_count': 0, 'rejected_count': 0,
                       'warnings': [], 'usage': Usage().model_dump(), 'events': [], 'trace_id': str(uuid4()),
                       'trace_delivery_status': 'pending' if self.settings.langsmith_enabled else 'disabled'}
            with self.store.connect() as connection:
                connection.execute('INSERT INTO hybrid_searches(id,workspace_id,snapshot_id,query_hash,request_hash,request) VALUES(%s,%s,%s,%s,%s,%s)',
                                   (identity, self.settings.workspace_id, snapshot_id, query_hash, request_hash, Jsonb(request)))
                self.store.bind_key(connection, 'hybrid_search', key, request_hash, identity)
            save = lambda: self.store.save_search(payload)
            try:
                with self._stage(payload, 'validate_scope', save, eligible=len(identities), excluded_unknown=payload['scope_counts']['excluded_unknown_chunks']):
                    self._deadline(deadline)
                with self._stage(payload, 'normalize_query', save, inputs=1):
                    pass
                if identities:
                    with self._stage(payload, 'embed', save, inputs=1):
                        self._deadline(deadline)
                        self.dense._preflight_embedding()
                        self.dense.index.validate_index()
                        vector = self.dense._embed([question], payload['usage'], f'hybrid_search:{identity}', deadline)[0]
                    with self._stage(payload, 'retrieve_dense', save):
                        payload['branches']['dense']['hits'] = self._dense_hits(parent, items, identities, vector, parameters.dense_top_k, payload, deadline)
                    with self._stage(payload, 'retrieve_lexical', save):
                        self._deadline(deadline)
                        payload['branches']['lexical']['hits'] = self.lexical.search(snapshot_id, question, identities, parameters.lexical_top_k)
                with self._stage(payload, 'fuse', save):
                    payload['results'] = self._candidates(items, payload['branches'], parameters)
                    payload['candidate_count'] = len({hit['chunk_id'] for branch in payload['branches'].values() for hit in branch['hits']})
                with self._stage(payload, 'finalize', save, candidates=len(payload['results'])):
                    self._deadline(deadline)
                    _, current_items, current_ids = self._resolved(row, spec)
                    if current_ids != identities or current_items != items:
                        raise RetrievalError('FILTER_SCOPE_MISMATCH')
                    # Validate all branch and candidate bounds before any result
                    # becomes reusable, including a successful empty branch.
                    HybridSearchResult.model_validate(payload)
                payload['trace_delivery_status'] = self._trace(row, payload, 'search')
                self.store.save_search(payload, completed=True)
                return self.get_search(identity)
            except Exception as error:
                payload['trace_delivery_status'] = self._trace(row, {**payload, 'status': 'failed', 'error_code': safe_error(error)}, 'search')
                save()
                raise RetrievalError(safe_error(error), retryable=bool(getattr(error, 'retryable', False))) from None
