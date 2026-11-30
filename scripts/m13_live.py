"""Opt-in bounded M13 diagnostics. Import and offline replay never perform I/O.

All raw material belongs in ignored owner-only .local reports. Existing reports
are inspection-only unless --continue-confirmed is explicit; an uncertain intent
always stops continuation. Unit transport fixtures are not live evidence.
"""
from contextlib import AbstractContextManager
from datetime import datetime, timezone
import copy
from hashlib import sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat
import time
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[1]


def _module(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / file)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


m12 = _module('m13_reused_private_transport', 'm12_live.py')
m11 = m12.m11
checker = m11.checker
HarnessFailure = m11.HarnessFailure
save_private = m11.save_private
BASE = 'http://127.0.0.1:3000'
MAXIMUM = 6_100_000
MAX_REPORT_BYTES = 128 * 1024 * 1024
MAX_OPERATIONS = 240
MAX_REQUESTS = 1000
UUID_PATTERN = m12.UUID_PATTERN
BASELINE_SNAPSHOT = '7672a950-1098-56b0-99e7-0e959b838510'
SOURCE_ID = '2c6dc7b6-6730-45f1-aa73-c37d6bb931b3'
VERSION_ID = '261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b'
METADATA_ID = '19fbc50c-dea5-45a5-b27a-efe2420c7bd9'
SOURCE_SHA = 'b0681cc25ea9ba5af032801ad0cedd14b96a584624a849508f6095ced39b5b42'
# Pinned M10 illustrative artifacts; result IDs are never assessment IDs.
SYNTHETIC_GRAPH_CASES = ({'name': 'multiple_analyses',
  'assessment_id': '5841bd29-b6ae-43a3-8d7c-22a547629801',
  'historical_result_id': 'ae9f08ad-ebb5-4eee-aa81-fde96750a1cd',
  'template': 'shared_resource',
  'root_ids': ['ef0e8911-7499-452a-98e5-9d5cdf4dda8f'],
  'historical_sha256': 'dec4a3d17224b7566a1342ea9b72e53a3041f421a4764d4575a5de807faeeb52'},
 {'name': 'subset_overlap',
  'assessment_id': '26f9d397-68fe-428f-a81c-e5e260c6d437',
  'historical_result_id': '96eba31c-20d9-4f88-8aaa-d309b3983520',
  'template': 'overlap',
  'root_ids': ['60483d6f-1c3a-41da-9056-fff2e44cc649', 'fc0bc3be-b3ef-459c-87a9-6272c48e1737'],
  'historical_sha256': 'a058c6f1422b82a716b530d7e4ebf998a9f5a74dbac3087951199a0a657fb373'},
 {'name': 'unknown_overlap',
  'assessment_id': 'dde8b16a-5888-4108-a0d8-0de093178d00',
  'historical_result_id': 'cf2f6c69-7e5d-49bc-95e8-8b36de194e77',
  'template': 'overlap',
  'root_ids': ['5c370057-35b3-4245-888e-e90f2984212f', 'f15eefaf-49f8-4c30-ac35-b68362a4f806'],
  'historical_sha256': '124c1ce8b3d8301a25bdaa29ab19d5060b604afa329659e6041b22fabc84c16c'},
 {'name': 'meta_membership',
  'assessment_id': '0a3af82e-5e4d-47d6-b47e-6d70cfcb233c',
  'historical_result_id': '75b6a9f3-a4b3-4386-b262-45a508b9c07b',
  'template': 'meta_membership',
  'root_ids': ['4ff494db-2df1-479e-823d-36eacc444349'],
  'historical_sha256': '479c2c7135c8454bac7e36ab7c64c7f55bb1b702e20b3170b674ebc841c2cd02'})


class HTTPFailure(HarnessFailure):
    """Bounded transport diagnostic, never a receipt proving no side effect."""
    def __init__(self, status_code, raw=None):
        assert type(status_code) is int and 100 <= status_code <= 599
        assert raw is None or isinstance(raw, bytes) and len(raw) <= 65536
        code = None
        if raw is not None:
            try:
                parsed = strict_json(raw)
                allowed = checker.ERRORS | {'CHUNK_UNAVAILABLE', 'CHUNK_SOURCE_INVALID', 'CHUNK_NOT_ELIGIBLE',
                    'CHUNK_LIMIT_EXCEEDED', 'DENSE_UNAVAILABLE', 'HYBRID_UNAVAILABLE', 'CONTEXT_UNAVAILABLE',
                    'GRAPH_UNAVAILABLE', 'INVALID_ORIGIN'}
                if isinstance(parsed, dict) and isinstance(parsed.get('code'), str) and parsed['code'] in allowed:
                    code = parsed['code']
            except (ValueError, UnicodeError): pass
        self.diagnostic = {'status_code': status_code, 'error_code': code,
            'response_sha256': sha256(raw).hexdigest() if raw is not None else None,
            'response_bytes': len(raw) if raw is not None else None}
        super().__init__('Required M13 HTTP operation failed; inspect bounded private diagnostic.')


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                             allow_nan=False).encode()).hexdigest()


def strict_json(raw):
    def pairs(values):
        result = {}
        for key, value in values:
            if key in result: raise ValueError('Duplicate JSON key')
            result[key] = value
        return result
    def constant(value): raise ValueError('Nonfinite JSON constant')
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=constant)


def read_private(path, maximum=MAX_REPORT_BYTES):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(descriptor)
        assert stat.S_ISREG(before.st_mode) and 0 < before.st_size <= maximum
        raw = bytearray()
        while part := os.read(descriptor, 65536):
            assert len(raw) + len(part) <= maximum
            raw.extend(part)
        after = os.fstat(descriptor)
        assert len(raw) == before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns
        return strict_json(raw), sha256(raw).hexdigest()
    finally: os.close(descriptor)


def validate_route(method, path):
    assert isinstance(path, str) and len(path) <= 180
    if method == 'GET':
        pattern = r'/api/(?:hybrid/(?:snapshots|searches)/ID|corpus-snapshots/ID|contexts/ID|chunks/ID|runs/ID(?:/(?:evidence|overlap))?|graph/(?:assessments|results)/ID|registry/assessments/ID)'
    elif method == 'POST':
        pattern = r'/api/(?:hybrid/(?:snapshots|search)|corpus-snapshots|contexts|runs|documents/ID/chunk-sets|graph/(?:projections|query))'
    elif method == 'LOCAL':
        pattern = r'/(?:dense/process_snapshot|hybrid/process_snapshot|workflow/run_once)/ID'
    else: raise AssertionError('Operation not allowed')
    assert re.fullmatch(pattern.replace('ID', UUID_PATTERN), path), 'Operation not allowed'


class LocalHTTP(AbstractContextManager):
    def __init__(self, *, transport=None):
        import httpx
        class FixedTransport(httpx.BaseTransport):
            def __init__(self): self.inner = transport or httpx.HTTPTransport(trust_env=False, retries=0)
            def handle_request(self, request):
                url = str(request.url); assert url.startswith(BASE + '/')
                validate_route(request.method, url[len(BASE):])
                assert request.headers.get('Origin') == BASE and request.headers.get('Accept-Encoding') == 'identity'
                response = self.inner.handle_request(request)
                if 300 <= response.status_code < 400:
                    status = response.status_code; response.close(); raise HTTPFailure(status)
                return response
            def close(self): self.inner.close()
        self.requests = 0
        self.http = httpx.Client(base_url=BASE, transport=FixedTransport(), trust_env=False,
            follow_redirects=False, headers={'Origin': BASE, 'Accept-Encoding': 'identity'},
            timeout=httpx.Timeout(60, connect=3))

    def json(self, method, path, *, body=None, key=None, expected=(200, 201, 202)):
        import httpx
        validate_route(method, path); assert method in ('GET', 'POST')
        assert self.requests < MAX_REQUESTS
        assert isinstance(expected, tuple) and expected and set(expected) <= {200, 201, 202}
        headers = {'Accept-Encoding': 'identity'}
        if method == 'POST':
            assert isinstance(body, dict); checker.identity(key); checker.bounded_json(body, 8192)
            headers['Idempotency-Key'] = key
        else: assert body is None and key is None
        self.requests += 1
        with m11._aggregate_deadline(60) as end:
            remaining = m11._remaining(end)
            kwargs = {'headers': headers, 'timeout': httpx.Timeout(remaining, connect=min(3, remaining),
                read=remaining, write=min(3, remaining), pool=min(3, remaining))}
            if body is not None: kwargs['json'] = body
            with self.http.stream(method, path, **kwargs) as response:
                if response.status_code not in expected:
                    raw = bytearray()
                    try:
                        for part in m11._bounded_chunks(response, end, 65536): raw.extend(part)
                    except Exception: raise HTTPFailure(response.status_code) from None
                    raise HTTPFailure(response.status_code, bytes(raw))
                assert response.headers.get('content-type', '').split(';', 1)[0].lower() == 'application/json'
                raw = bytearray()
                for part in m11._bounded_chunks(response, end, MAXIMUM): raw.extend(part)
                value = strict_json(raw); assert isinstance(value, dict)
                return value

    def close(self): self.http.close()
    def __exit__(self, *args): self.close()


def new_report(freeze_sha256):
    checker.fingerprint(freeze_sha256)
    return {'schema_version': 'm13-live-private-v1', 'freeze_sha256': freeze_sha256,
        'status': 'prepared', 'started_at': m11.now(), 'operations': {}, 'rows': [], 'raw': {},
        'phases': [], 'human_review_status': 'pending', 'release': 'withheld'}


def confirmed_continuation(report, freeze_sha256):
    assert report['schema_version'] == 'm13-live-private-v1'
    assert report['freeze_sha256'] == freeze_sha256
    assert report['human_review_status'] == 'pending' and report['release'] == 'withheld'
    assert isinstance(report['operations'], dict) and len(report['operations']) <= MAX_OPERATIONS
    for label, operation in report['operations'].items():
        assert re.fullmatch(r'[a-zA-Z0-9_]{1,80}', label)
        assert operation['phase'] == 'received', 'Uncertain operation prevents continuation'
        checker.identity(operation['key']); validate_route(operation['method'], operation['path'])
        assert operation['request_hash'] == m12.request_hash(operation['method'], operation['path'], operation['body'])
        assert digest(operation['response']) == operation['response_hash']


def inspect_existing(path, freeze_sha256):
    report, fingerprint = read_private(path)
    assert report['schema_version'] == 'm13-live-private-v1' and report['freeze_sha256'] == freeze_sha256
    return {'mode': 'inspection_only', 'status': report['status'], 'report_sha256': fingerprint,
        'phases': report['phases'], 'row_count': len(report['rows']),
        'uncertain_operations': [name for name, operation in report['operations'].items() if operation['phase'] != 'received'],
        'human_review_status': 'pending', 'release': 'withheld'}


class Journal:
    def __init__(self, adapter, output, report): self.adapter, self.output, self.report = adapter, Path(output), report

    def save(self):
        checker.bounded_json(self.report, MAX_REPORT_BYTES); save_private(self.output, self.report)

    def confirmed(self, label, method, path, body):
        operation = self.report['operations'][label]
        assert operation['phase'] == 'received', 'Uncertain operation must not be repeated'
        assert operation['request_hash'] == m12.request_hash(method, path, body)
        assert (operation['method'], operation['path'], operation['body']) == (method, path, body)
        assert operation['response_hash'] == digest(operation['response'])
        return copy.deepcopy(operation['response'])

    def submit(self, label, method, path, body):
        assert re.fullmatch(r'[a-zA-Z0-9_]{1,80}', label)
        assert label not in self.report['operations'], 'Operation already attempted'
        assert len(self.report['operations']) < MAX_OPERATIONS
        validate_route(method, path); assert method in ('POST', 'LOCAL')
        body = copy.deepcopy(body); checker.bounded_json(body, 8192)
        operation = {'method': method, 'path': path, 'body': body, 'key': str(uuid4()),
            'request_hash': m12.request_hash(method, path, body), 'phase': 'submitted', 'submitted_at': m11.now()}
        self.report['operations'][label] = operation
        self.report['checking_phase'] = label; self.save()
        start = time.monotonic()
        operation['monotonic_started'] = start
        try:
            if method == 'LOCAL': response = self.adapter.local(path, body)
            else: response = self.adapter.json(method, path, body=body, key=operation['key'])
        except HTTPFailure as error:
            operation.update(http_failure=error.diagnostic, failed_at=m11.now(), elapsed_ms=(time.monotonic() - start) * 1000)
            self.save(); raise
        elapsed = (time.monotonic() - start) * 1000
        checker.bounded_json(response, MAXIMUM)
        operation.update(phase='received', response=response, response_hash=digest(response),
                         received_at=m11.now(), elapsed_ms=elapsed, monotonic_finished=time.monotonic())
        self.save(); return response

    def once(self, label, method, path, body):
        return self.confirmed(label, method, path, body) if label in self.report['operations'] else self.submit(label, method, path, body)


def check_budget(initial, current, reservation):
    for value in (initial, current, reservation):
        assert isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0
    delta = current - initial
    assert delta >= -1e-9, 'Daily accounting moved backwards; inspect before continuing'
    assert current + reservation <= 5 + 1e-9 and delta + reservation <= 2 + 1e-9, 'M13 bounded budget exhausted'
    return max(0, delta)


def retrieval_usage(search, context, before, after):
    if after is not None: assert after >= before - 1e-9
    su = search['usage'] if search else {}; cu = context['usage'] if context else {}
    settled = (su.get('estimated_embedding_usd', 0) if search and not search['cached'] else 0) + (cu.get('estimated_rerank_usd', 0) if context and not context['cached'] else 0)
    known_uncertain = (su.get('reserved_embedding_usd', 0) if search and not search['cached'] and su.get('uncertain') else 0) + (cu.get('reserved_rerank_usd', 0) if context and not context['cached'] and cu.get('uncertain') else 0)
    delta = None if after is None else max(0, after - before)
    if delta is not None: assert delta + 1e-8 >= settled, 'Observed budget is below known new usage'
    remainder = max(0, delta - settled) if delta is not None else 0
    if remainder < 1e-8: remainder = 0
    return {'recorded_estimate_usd': su.get('estimated_embedding_usd', 0) + cu.get('estimated_rerank_usd', 0),
        'new_cost_usd': settled,
        'uncertain_reserved_usd': max(known_uncertain, remainder),
        'embedding_calls': 0 if search and search['cached'] else su.get('embedding_calls', 0),
        'rerank_calls': 0 if context and context['cached'] else cu.get('rerank_calls', 0),
        'read_units': 0 if search and search['cached'] else su.get('read_units', 0),
        'write_units': 0 if search and search['cached'] else su.get('write_units', 0), 'cost_status': 'partial'}


def read_artifact(root, fingerprint):
    """Read only an original content-addressed regular artifact, without links."""
    checker.fingerprint(fingerprint); descriptors = []
    try:
        descriptors.append(os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW))
        descriptors.append(os.open(fingerprint[:2], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptors[-1]))
        descriptors.append(os.open(fingerprint, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptors[-1]))
        before = os.fstat(descriptors[-1]); assert stat.S_ISREG(before.st_mode) and 0 < before.st_size <= m12.MAX_SOURCE_BYTES
        result = bytearray()
        while part := os.read(descriptors[-1], 65536):
            assert len(result) + len(part) <= m12.MAX_SOURCE_BYTES
            result.extend(part)
        after = os.fstat(descriptors[-1])
        assert len(result) == before.st_size == after.st_size and before.st_mtime_ns == after.st_mtime_ns
        assert sha256(result).hexdigest() == fingerprint
        return bytes(result)
    finally:
        for descriptor in reversed(descriptors): os.close(descriptor)


def generation_order(benchmark):
    splits = {q['question_id']: q['split'] for q in benchmark['questions']}
    return sorted(benchmark['manifest']['generation_cases'], key=lambda c: splits[c['question_id']] == 'heldout')


def initial_semantic_checks(question, *, citations_valid, source_scope_valid, empty_scope, generation_calls, answer_status):
    """Structural evidence cannot manufacture a semantic or human judgment."""
    bad = citations_valid is False or source_scope_valid is False or (empty_scope and (generation_calls != 0 or answer_status != 'insufficient'))
    return {'citations_valid': citations_valid, 'source_scope_valid': source_scope_valid,
        'forbidden_inferences': [{'inference': value, 'status': 'unassessed', 'evidence': None}
                                 for value in question['forbidden_inferences']],
        'expected_behavior': 'fail' if bad else 'unassessed', 'review_status': 'unassessed',
        'reviewer': None, 'human_review_status': 'pending'}


def metric_chunk(chunk):
    return {key: chunk[key] for key in ('chunk_id', 'document_id', 'version_id', 'metadata_revision_id')} | {
        'mappings': [{key: m[key] for key in ('source_span_id', 'start', 'end')} for m in chunk['mappings']]}


def normalized_query_hash(question):
    normalized = question.replace('\r\n', '\n').replace('\r', '\n').strip()
    return sha256(normalized.encode()).hexdigest()


def _search_projection(question, config, prepared, search, eligible):
    assert search['snapshot_id'] == prepared['hybrid_snapshot_id']
    assert search['configuration_hash'] == prepared['hybrid_configuration_hash']
    assert search['query_hash'] == normalized_query_hash(question['text'])
    assert search['filters'] == question['filters'] and search['parameters'] == config['retrieval_parameters']
    assert search['scope_counts']['eligible_chunks'] == len(eligible)
    assert len(eligible) == len(set(eligible))
    chunks = {c['chunk_id']: c for c in prepared['chunks']}
    assert set(eligible) <= chunks.keys()
    def ranked(ids, maximum):
        assert len(ids) <= maximum and len(ids) == len(set(ids)) and set(ids) <= set(eligible)
        return [metric_chunk(chunks[identity]) for identity in ids]
    def candidate(value):
        identity = value['chunk_id']; assert identity in eligible
        expected = chunks[identity]
        for field in ('document_id', 'version_id'): assert value[field] == expected[field]
        assert value['chunk_set_id'] == prepared['chunk_set_id'] and value['text'] == expected['text']
        assert sha256(value['text'].encode()).hexdigest() == expected['text_sha256']
        return identity
    rankings = {}
    for name in ('lexical', 'dense'):
        hits = search['branches'][name]['hits']
        assert [h['rank'] for h in hits] == list(range(1, len(hits) + 1))
        rankings[name] = ranked([h['chunk_id'] for h in hits], 40)
    assert [c['rank'] for c in search['results']] == list(range(1, len(search['results']) + 1))
    rankings['rrf'] = ranked([candidate(c) for c in search['results']], 80)
    assert {c['chunk_id'] for c in search['results']} == {c['chunk_id'] for name in ('lexical', 'dense') for c in rankings[name]}
    return rankings, ranked, candidate


def project_rankings(question, config, prepared, search, context, eligible):
    """Bind actual ordered service results to independently prepared source bytes."""
    rankings, ranked, candidate = _search_projection(question, config, prepared, search, eligible)
    assert context['search_id'] == search['id'] and context['snapshot_id'] == search['snapshot_id']
    assert context['query_hash'] == search['query_hash'] and context['configuration_hash'] == digest(config['context_config'])
    values = context['candidates']; assert len(values) <= 30
    assert [candidate(v['candidate']) for v in values] == [c['chunk_id'] for c in search['results'][:30]]
    assert all(v['candidate'] == search['results'][i] for i, v in enumerate(values))
    reranked = sorted((v for v in values if v['rerank_rank'] is not None), key=lambda v: v['rerank_rank'])
    assert [v['rerank_rank'] for v in reranked] == list(range(1, len(reranked) + 1))
    if context['mode'] == 'reranked':
        assert reranked and len(reranked) <= min(10, len(values))
        rankings['rerank'] = ranked([candidate(v['candidate']) for v in reranked], 10)
    elif context['mode'] == 'fused_fallback':
        assert not reranked; rankings['rerank'] = None
    else:
        assert context['mode'] == 'empty' and not values
        rankings['rerank'] = []
    assert set(context['context_chunk_ids']) == {candidate(v['candidate']) for v in values if v['included']}
    selected = ranked(context['context_chunk_ids'], 8)
    ordering = rankings['rerank'] if context['mode'] == 'reranked' else rankings['rrf'][:30]
    selected_ids = context['context_chunk_ids']
    assert selected_ids == [c['chunk_id'] for c in ordering if c['chunk_id'] in set(selected_ids)]
    documents = {}
    for chunk in selected:
        documents[chunk['document_id']] = documents.get(chunk['document_id'], 0) + 1
    assert all(count <= 2 for count in documents.values())
    return {'rankings': rankings, 'selected_context': selected}


def prove_source(public, version, spans, metadata, parsed):
    """Independent original-byte proof; no retrieval result supplies this truth."""
    assert version['id'] == public['version_id'] and version['document_id'] == public['document_id']
    assert version['parsed_artifact_hash'] == version['raw_text_hash'] == public['parsed_artifact_sha256']
    assert sha256(parsed.encode()).hexdigest() == public['parsed_artifact_sha256']
    projection = {field: metadata.get(field) for field in ('publication_year', 'source_type', 'human_status')}
    projection['coverage'] = version['access_level']
    for field in ('target_ids', 'phenotype_ids', 'ancestries'):
        value = metadata.get(field)
        projection[field] = sorted({item.strip().casefold() for item in value}) if value else None
    assert projection == public['metadata'], 'Pinned metadata differs from frozen filter authority'
    frozen = {s['source_span_id']: s for s in public['spans']}
    assert len(frozen) == len(public['spans']) == len(spans) <= 5000
    assert {s['id'] for s in spans} == frozen.keys()
    private = copy.deepcopy(public); private['spans'] = []; previous = 0
    for span in spans:
        assert span['document_version_id'] == public['version_id'] and span['parsed_artifact_hash'] == public['parsed_artifact_sha256']
        start, end = span['char_start'], span['char_end']
        assert type(start) is type(end) is int and previous <= start < end <= len(parsed)
        assert not parsed[previous:start].strip() and parsed[start:end] == span['raw_text']
        expected = frozen[span['id']]
        assert len(span['raw_text']) == expected['length'] and sha256(span['raw_text'].encode()).hexdigest() == expected['sha256']
        private['spans'].append({'source_span_id': span['id'], 'text': span['raw_text'],
                                'sha256': expected['sha256'], 'locator': expected['locator']})
        previous = end
    assert not parsed[previous:].strip()
    return private


def verify_frozen_snapshot(frozen, public):
    for field, expected in frozen.items():
        if field == 'created_at': assert checker.timestamp(public[field]) == checker.timestamp(expected)
        else: assert public[field] == expected


def chunk_build_body(config):
    """Browser route admits only these two choices; full defaults are checked on return."""
    size, overlap = config['max_tokens'], config['overlap_tokens']
    assert type(size) is type(overlap) is int and 100 <= size <= 1000 and 0 <= overlap <= 200 and overlap < size
    return {'version_id': VERSION_ID, 'config': {'max_tokens': size, 'overlap_tokens': overlap}}


def verify_failed_checkpoint(audit, failure):
    """The one observed fail-closed checkpoint shape; no recovery authorization."""
    checker.closed(failure, ('canonical_run', 'events', 'pending_writes', 'branch', 'owned_draft'))
    checker.bounded_json(failure, 8192)
    run = audit['run']; checker.verify_run(run)
    assert run['status'] == 'failed' and run['answer_status'] == 'pending'
    assert run['error'] == {'code': 'VERIFICATION_FAILED', 'retryable': False}
    assert not run['resume_allowed'] and not run['usage']['uncertain']
    canonical = failure['canonical_run']
    assert canonical == {'id': run['run_id'], 'workspace_id': audit['checkpoint_state']['workspace_id'],
        'status': 'failed', 'answer_status': 'pending', 'error_code': 'VERIFICATION_FAILED'}
    assert failure['owned_draft'] == {'id': run['draft_id'], 'status': 'failed', 'answer_status': 'insufficient',
        'claim_ids': [], 'evidence_ids': [], 'citation_ids': []}
    assert failure['branch'] == 'verify_citations'
    writes = failure['pending_writes']; assert isinstance(writes, (list, tuple)) and len(writes) == 1
    write = writes[0]; assert isinstance(write, (list, tuple)) and len(write) == 3
    checker.identity(write[0]); assert tuple(write[1:]) == ('__error__', "ReviewError('VERIFICATION_FAILED')")
    events = failure['events']; assert isinstance(events, list) and len(events) == 2
    for event in events:
        checker.closed(event, ('run_id', 'workspace_id', 'sequence', 'type', 'status', 'stage', 'stage_status', 'code', 'event_key', 'occurred_at'))
        assert event['run_id'] == run['run_id'] and event['workspace_id'] == canonical['workspace_id']
        checker.number(event['sequence'], 500, integer=True); checker.timestamp(event['occurred_at'])
    started, failed = events
    assert {k: started[k] for k in ('type', 'status', 'stage', 'stage_status', 'code', 'event_key')} == {
        'type': 'stage_started', 'status': 'running', 'stage': 'verify_citations', 'stage_status': 'running',
        'code': None, 'event_key': 'stage_started:verify_citations:1'}
    assert {k: failed[k] for k in ('type', 'status', 'stage', 'stage_status', 'code', 'event_key')} == {
        'type': 'failed', 'status': 'failed', 'stage': None, 'stage_status': None,
        'code': 'VERIFICATION_FAILED', 'event_key': 'failed:terminal:1'}
    assert failed['sequence'] == started['sequence'] + 1 == run['progress']['last_event_seq']
    assert checker.timestamp(run['execution_started_at']) <= checker.timestamp(started['occurred_at']) <= checker.timestamp(run['finished_at']) <= checker.timestamp(failed['occurred_at'])
    assert ('draft_answer', 1) in {(s['stage'], s['revision']) for s in audit['stages']}
    assert not any(s['stage'] in ('verify_citations', 'repair', 'recheck', 'finalize') for s in audit['stages'])
    assert 'draft_answer' in run['progress']['completed_stages'] and 'verify_citations' not in run['progress']['completed_stages']
    support = [c for c in audit['calls'] if c['operation'] == 'support']
    assert len(support) == 1 and support[0]['revision'] == 1 and support[0]['state'] == 'received'
    assert support[0]['reserved_usd'] == support[0]['uncertain_usd'] == 0
    assert audit['evidence_ids'] == audit['citation_ids'] == []


def project_failed_checkpoint(channels, *, audit, failure):
    verify_failed_checkpoint(audit, failure)
    assert 'branch:to:verify_citations' in channels and channels['branch:to:verify_citations'] is None
    # Only the exact independently bound terminal error is removed. Every state
    # and framework channel still passes the unchanged M11 projector.
    state = m11.project_checkpoint(channels, run=audit['run'], pending_writes=())
    assert state == audit['checkpoint_state']
    return state


def verify_generation_audit(audit):
    proof = {k: v for k, v in audit.items() if k != 'checkpoint_failure'}
    if audit['run']['status'] == 'failed' and audit['run']['error']['code'] == 'VERIFICATION_FAILED':
        assert 'checkpoint_failure' in audit and proof['checkpoint_id'] is not None
        verify_failed_checkpoint(proof, audit['checkpoint_failure'])
    else:
        assert 'checkpoint_failure' not in audit
    if proof['checkpoint_id']: checker._audit(proof)


def verify_failed_evidence(run, evidence):
    if run['status'] == 'failed' and run['error']['code'] == 'VERIFICATION_FAILED':
        assert evidence['availability'] == 'unavailable' and evidence['draft'] is None and evidence['assessment'] is None
        assert evidence['unavailable_reason'] == 'VERIFICATION_FAILED'


def verify_generation_pins(run, pins, prepared):
    assert pins['run_id'] == run['run_id']
    assert pins['corpus_snapshot_id'] == run['corpus_snapshot_id'] == prepared['hybrid_snapshot_id']
    assert pins['dense_snapshot_id'] == prepared['dense_snapshot_id']
    assert pins['members'] == [{'document_id': SOURCE_ID, 'version_id': VERSION_ID,
        'metadata_revision_id': METADATA_ID, 'chunk_set_id': prepared['chunk_set_id']}]


class ActualLocal:
    """Only constructed after live opt-in and exclusive private admission."""
    connection = m11.ActualLocal.connection
    source_pins = m11.ActualLocal.source_pins

    def __init__(self, output):
        import sys
        sys.path.insert(0, str(ROOT / 'services/api'))
        from app.config import Settings
        self.settings = Settings(); self.output = Path(output); self.http = LocalHTTP()

    def json(self, *args, **kwargs): return self.http.json(*args, **kwargs)
    def request(self, *args, **kwargs): return self.json(*args, **kwargs)
    def get_run(self, identity): return self.json('GET', '/api/runs/' + identity)
    def close(self): self.http.close()

    def capture(self, run_id, *, require_checkpoint=True):
        checker.identity(run_id)
        run = self.get_run(run_id); checker.verify_run(run)
        if not (run['status'] == 'failed' and run['error']['code'] == 'VERIFICATION_FAILED'):
            return m11.ActualLocal.capture(self, run_id, require_checkpoint=require_checkpoint)
        from langgraph.checkpoint.postgres import PostgresSaver
        os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'
        with self.connection() as connection:
            connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            row = connection.execute("""SELECT id,workspace_id,status,answer_status,error_code,corpus_snapshot_id,registry_snapshot_id,registry_revision,
                configuration_hash,input->>'query_hash' AS query_hash,input->>'filter_hash' AS filter_hash
                FROM review_runs WHERE workspace_id=%s AND id=%s""", (self.settings.workspace_id, run_id)).fetchone()
            assert row and str(row['id']) == run_id
            for field, wire in [('corpus_snapshot_id', 'corpus_snapshot_id'), ('registry_snapshot_id', 'evidence_registry_snapshot_id'),
                                ('configuration_hash', 'configuration_hash'), ('query_hash', 'query_hash'), ('filter_hash', 'filter_hash')]:
                assert str(row[field]) == run[wire]
            assert row['registry_revision'] == run['registry_revision']
            canonical = {k: str(row[k]) for k in ('id','workspace_id','status','answer_status','error_code')}
            # No setup/migration/write is allowed in this read-only adapter.
            checkpoint = PostgresSaver(connection).get_tuple({'configurable': {'thread_id': run_id}})
            stages = connection.execute('SELECT stage,revision,input_hash,output_ref,output_hash,payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s ORDER BY completed_at,stage LIMIT 35',
                                        (self.settings.workspace_id, run_id)).fetchall()
            journal = connection.execute('SELECT operation,revision,request_hash,state,response_hash,response,usage FROM review_call_journal WHERE workspace_id=%s AND run_id=%s ORDER BY operation,revision LIMIT 10',
                                         (self.settings.workspace_id, run_id)).fetchall()
            budgets = connection.execute('SELECT operation,revision,admission_day,reserved_usd,actual_usd FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s ORDER BY operation,revision LIMIT 10',
                                         (self.settings.workspace_id, run_id)).fetchall()
            envelope = connection.execute('SELECT admission_day,remaining_usd FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s',
                                          (self.settings.workspace_id, run_id)).fetchone()
            drafts = connection.execute('SELECT id,status,result FROM evidence_drafts WHERE workspace_id=%s AND workflow_run_id=%s LIMIT 2',
                                        (self.settings.workspace_id, run_id)).fetchall()
            events = connection.execute('SELECT run_id,workspace_id,sequence,type,status,stage,stage_status,code,event_key,occurred_at FROM review_events WHERE workspace_id=%s AND run_id=%s ORDER BY sequence DESC LIMIT 2',
                                        (self.settings.workspace_id, run_id)).fetchall()
        assert len(stages) <= 34 and len(journal) <= 9 and len(budgets) <= 9 and len(drafts) <= 1 and envelope
        for row in journal:
            m11.verify_journal_payload(row)
        calls, budget = m11.project_accounting(workspace_id=str(self.settings.workspace_id), run_id=run_id,
                                           journal=journal, budgets=budgets, envelope=envelope, run_status=run['status'])
        result = {'run': run, 'checkpoint_id': None, 'checkpoint_state': {}, 'stages': [], 'calls': calls,
                  'budget': budget, 'evidence_ids': [], 'citation_ids': []}
        for stage in stages:
            payload = stage.pop('payload')
            actual_hash = sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
            assert actual_hash == stage['output_hash']
            stage['output_ref'] = str(stage['output_ref'])
            stage['canonical_refs'] = {'search_id': payload['search_id']} if stage['stage'] == 'fuse' else {}
            result['stages'].append(stage)
        assert len(drafts) == 1
        if drafts:
            draft = drafts[0]['result']
            assert drafts[0]['status'] == draft['status'] == 'failed' and draft['answer_status'] == 'insufficient'
            assert draft['claims'] == draft['evidence'] == draft['citations'] == []
            assert str(drafts[0]['id']) == run['draft_id']
            result['evidence_ids'] = [item['id'] for item in draft['evidence']]
            result['citation_ids'] = [item['id'] for item in draft['citations']]
        if checkpoint:
            result['checkpoint_id'] = checkpoint.checkpoint['id']
            channels = checkpoint.checkpoint['channel_values']
            result['checkpoint_state'] = m11.project_checkpoint(channels, run=run, pending_writes=())
            projected_events = []
            for event in reversed(events):
                occurred = event['occurred_at']
                if isinstance(occurred, str): occurred = datetime.fromisoformat(occurred.replace('Z', '+00:00'))
                assert occurred.tzinfo is not None
                projected_events.append({**event, 'run_id': str(event['run_id']), 'workspace_id': str(event['workspace_id']),
                    'occurred_at': occurred.astimezone(timezone.utc).isoformat()})
            failure = {'canonical_run': canonical, 'events': projected_events,
                'owned_draft': {'id': str(drafts[0]['id']), 'status': draft['status'], 'answer_status': draft['answer_status'],
                    'claim_ids': [item['id'] for item in draft['claims']], 'evidence_ids': result['evidence_ids'], 'citation_ids': result['citation_ids']},
                'pending_writes': [list(write) for write in checkpoint.pending_writes or ()], 'branch': 'verify_citations'}
            project_failed_checkpoint(channels, audit=result, failure=failure)
            result['checkpoint_failure'] = failure
            assert result['checkpoint_state']['workspace_id'] == str(self.settings.workspace_id)
            assert str(checkpoint.config['configurable']['thread_id']) == run_id
        else:
            raise HarnessFailure('Expected actual PostgreSQL checkpoint is absent')
        verify_generation_audit(result)
        return result

    def budget(self):
        from app.context.budget import total, active_review_slots
        with self.connection() as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            amount = total(c, self.settings.workspace_id)
            active = active_review_slots(c, self.settings.workspace_id)
            day = str(c.execute("SELECT (now() AT TIME ZONE 'UTC')::date AS day").fetchone()['day'])
        return {'total_usd': amount, 'active_reviews': active, 'utc_day': day}

    def source(self, benchmark):
        assert len(benchmark['sources']) == 1
        public = benchmark['sources'][0]
        assert (public['document_id'], public['version_id'], public['metadata_revision_id'], public['artifact_sha256']) == (SOURCE_ID, VERSION_ID, METADATA_ID, SOURCE_SHA)
        with self.connection() as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            row = c.execute('SELECT /* m13:source */ v.payload,v.content_hash,d.metadata_revision_id,d.state,m.metadata '
                'FROM document_versions v JOIN documents d ON d.id=v.document_id AND d.workspace_id=v.workspace_id '
                'JOIN document_metadata_revisions m ON m.id=d.metadata_revision_id AND m.workspace_id=d.workspace_id AND m.document_id=d.id '
                'WHERE v.workspace_id=%s AND v.id=%s AND v.document_id=%s AND octet_length(v.payload::text)<=2000000',
                (self.settings.workspace_id, VERSION_ID, SOURCE_ID)).fetchone()
            assert row and str(row['metadata_revision_id']) == METADATA_ID and row['state'] == 'parsed'
            assert row['content_hash'] == SOURCE_SHA and row['payload']['artifact_uri'] == 'sha256:' + SOURCE_SHA
            spans = c.execute('SELECT /* m13:spans */ payload FROM source_spans WHERE workspace_id=%s AND document_version_id=%s '
                'AND octet_length(payload::text)<=2000000 ORDER BY ordinal LIMIT 5001',
                (self.settings.workspace_id, VERSION_ID)).fetchall()
        original = read_artifact(self.settings.artifact_dir, SOURCE_SHA)
        parsed = read_artifact(self.settings.artifact_dir, public['parsed_artifact_sha256']).decode('utf-8')
        result = prove_source(public, row['payload'], [s['payload'] for s in spans], row['metadata'], parsed)
        return result, {'artifact_sha256': SOURCE_SHA, 'artifact_bytes': len(original),
            'parsed_artifact_sha256': public['parsed_artifact_sha256'], 'parsed_artifact_bytes': len(parsed.encode()),
            'source_projection_sha256': digest(result), 'checked_at': m11.now()}

    def chunks(self, chunk_set_id, config):
        checker.identity(chunk_set_id)
        with self.connection() as c:
            c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            row = c.execute('SELECT /* m13:chunkset */ payload FROM chunk_sets WHERE workspace_id=%s AND id=%s '
                'AND document_id=%s AND document_version_id=%s AND octet_length(payload::text)<=2000000',
                (self.settings.workspace_id, chunk_set_id, SOURCE_ID, VERSION_ID)).fetchone()
            rows = c.execute('SELECT /* m13:chunks */ payload FROM chunks WHERE workspace_id=%s AND chunk_set_id=%s '
                'AND document_id=%s AND document_version_id=%s AND octet_length(payload::text)<=2000000 ORDER BY ordinal LIMIT 5001',
                (self.settings.workspace_id, chunk_set_id, SOURCE_ID, VERSION_ID)).fetchall()
        assert row and 0 < len(rows) <= 5000
        chunkset = row['payload']; assert chunkset['id'] == chunk_set_id
        assert chunkset['config'] == config['chunk_config'] and chunkset['config_hash'] == digest(config['chunk_config'])
        assert chunkset['chunk_count'] == len(rows) and chunkset['total_embedding_input_tokens'] <= 500000
        projected = []
        for ordinal, item in enumerate(rows):
            chunk = item['payload']; assert chunk['ordinal'] == ordinal
            assert chunk['chunk_set_id'] == chunk_set_id and chunk['document_id'] == SOURCE_ID and chunk['document_version_id'] == VERSION_ID
            assert chunk['config_hash'] == chunkset['config_hash'] and chunk['parser_version'] == chunkset['parser_version']
            assert sha256(chunk['text'].encode()).hexdigest() == chunk['text_hash']
            assert sha256(chunk['embedding_input'].encode()).hexdigest() == chunk['embedding_input_hash']
            detail = self.json('GET', '/api/chunks/' + chunk['id'])
            assert detail['chunk'] == chunk, 'Current source HTTP differs from scoped canonical chunk'
            projected.append({'chunk_id': chunk['id'], 'document_id': SOURCE_ID, 'version_id': VERSION_ID,
                'metadata_revision_id': METADATA_ID, 'text': chunk['text'], 'text_sha256': chunk['text_hash'],
                'mappings': [{'source_span_id': m['source_span_id'], 'start': m['source_start'], 'end': m['source_end'],
                    'chunk_start': m['chunk_start'], 'chunk_end': m['chunk_end']} for m in chunk['span_mappings']]})
        return chunkset, projected

    def config(self, config, hybrid_id):
        checker.identity(hybrid_id)
        hybrid = self.json('GET', '/api/hybrid/snapshots/' + hybrid_id)
        assert hybrid['id'] == hybrid_id and hybrid['status'] == 'ready' and len(hybrid['members']) == 1
        member = hybrid['members'][0]
        for field, value in [('document_id', SOURCE_ID), ('version_id', VERSION_ID), ('metadata_revision_id', METADATA_ID)]: assert member[field] == value
        dense = self.json('GET', '/api/corpus-snapshots/' + hybrid['dense_snapshot_id'])
        assert dense['id'] == hybrid['dense_snapshot_id'] and dense['status'] == 'dense_ready'
        assert dense['members'] == hybrid['members'] and dense['config'] == hybrid['config'] == config['embedding_config']
        with self.connection() as c:
            h = c.execute('SELECT /* m13:hybrid */ frozen,configuration_hash,dense_snapshot_id FROM hybrid_snapshots '
                'WHERE workspace_id=%s AND id=%s AND octet_length(frozen::text)<=2000000', (self.settings.workspace_id, hybrid_id)).fetchone()
            d = c.execute('SELECT /* m13:dense */ frozen,configuration_hash FROM dense_snapshots '
                'WHERE workspace_id=%s AND id=%s AND octet_length(frozen::text)<=2000000', (self.settings.workspace_id, dense['id'])).fetchone()
        assert h and d and str(h['dense_snapshot_id']) == dense['id']
        for row, value in [(h, hybrid), (d, dense)]:
            assert row['configuration_hash'] == value['configuration_hash']
            verify_frozen_snapshot(row['frozen'], value)
        chunkset, chunks = self.chunks(member['chunk_set_id'], config)
        assert hybrid['chunk_count'] == dense['chunk_count'] == member['chunk_count'] == len(chunks)
        prepared = {'config_id': config['config_id'], 'hybrid_snapshot_id': hybrid_id, 'dense_snapshot_id': dense['id'],
            'chunk_set_id': member['chunk_set_id'], 'hybrid_configuration_hash': hybrid['configuration_hash'],
            'dense_configuration_hash': dense['configuration_hash'], 'chunk_config_sha256': chunkset['config_hash'], 'chunks': chunks}
        return prepared, {'hybrid': hybrid, 'dense': dense, 'chunk_set': chunkset}

    def run_scope(self, identity):
        with self.connection() as c:
            row = c.execute('SELECT /* m13:run_scope */ input,scope,profile,configuration_hash FROM review_runs '
                'WHERE workspace_id=%s AND id=%s AND octet_length(input::text)<=32768 AND octet_length(scope::text)<=2000000 '
                'AND octet_length(profile::text)<=32768', (self.settings.workspace_id, identity)).fetchone()
            stages = c.execute("SELECT /* m13:cache_stages */ stage,payload,output_hash FROM review_stage_results "
                "WHERE workspace_id=%s AND run_id=%s AND revision=1 AND stage IN ('prepare_retrieval','fuse','rerank','select_context') "
                "AND octet_length(payload::text)<=2000000 LIMIT 5", (self.settings.workspace_id, identity)).fetchall()
        assert row and digest(row['profile']) == row['configuration_hash']
        assert len(stages) <= 4 and len({s['stage'] for s in stages}) == len(stages)
        for stage in stages: assert digest(stage['payload']) == stage['output_hash']
        return {**dict(row), 'cache_stages': {s['stage']: s['payload'] for s in stages}}

    def local(self, path, body):
        validate_route('LOCAL', path); assert body == {}
        identity = path.rsplit('/', 1)[1]
        if path.startswith('/workflow/'):
            # The existing CLI only executes this admitted run. It never drains a queue.
            import subprocess
            process = subprocess.Popen(m11.worker_command(identity), cwd=ROOT / 'services/api',
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                shell=False, start_new_session=True)
            try:
                process.wait(timeout=135)
            except BaseException:
                import signal
                if process.poll() is None:
                    assert os.getpgid(process.pid) == process.pid
                    os.killpg(process.pid, signal.SIGKILL); process.wait(timeout=3)
                raise
            assert process.returncode == 0, 'Targeted review worker did not complete'
            return {'run_id': identity, 'returncode': process.returncode, 'targeted': True}
        with m11._aggregate_deadline(135):
            if path.startswith('/dense/'):
                from app.retrieval.service import RetrievalService
                service = RetrievalService(self.settings)
            else:
                from app.retrieval.hybrid_service import HybridService
                service = HybridService(self.settings)
            processed = service.process_snapshot(UUID(identity))
            return {'snapshot_id': identity, 'processed': processed, 'snapshot': service.get_snapshot(UUID(identity))}


class Harness:
    def __init__(self, adapter, output, report, benchmark, preparation_path):
        self.adapter, self.report, self.benchmark = adapter, report, benchmark
        self.output, self.preparation_path = Path(output), Path(preparation_path)
        self.core = _module('m13_core_for_live', 'm13_evaluation.py')
        self.journal = Journal(adapter, output, report)
        self.configs = {c['config_id']: c for c in benchmark['configs']}
        self.questions = {q['question_id']: q for q in benchmark['questions']}
        self.preparation = None

    def save(self): self.journal.save()

    def check_frozen(self):
        current = self.core.load_benchmark(self.report['benchmark_path'])
        assert current['freeze_sha256'] == self.benchmark['freeze_sha256']
        assert sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest() == self.report['evaluator_sha256']

    def budget(self, reservation=0, *, allow_active=False):
        value = self.adapter.budget()
        if 'initial_budget' not in self.report:
            assert value['active_reviews'] == 0
            self.report['initial_budget'] = value; self.save()
        initial = self.report['initial_budget']
        assert value['utc_day'] == initial['utc_day'], 'Evaluation crossed UTC budget day; inspect explicitly'
        assert allow_active or value['active_reviews'] == 0, 'Another review is active'
        check_budget(initial['total_usd'], value['total_usd'], reservation)
        return value

    def before_case(self, label, reservation):
        self.check_frozen()
        cases = self.report.setdefault('case_accounting', {})
        current = self.budget(reservation)
        if label not in cases:
            cases[label] = {'before': current, 'started_at': m11.now()}; self.save()
        return cases[label]

    def load_preparation(self):
        self.preparation = self.core.load_preparation(self.preparation_path, self.benchmark)
        assert self.preparation['sha256'] == self.report['preparation_sha256']
        return self.preparation

    def prepare(self):
        assert not self.report['rows']
        self.check_frozen(); self.budget(.01)
        source, proof = self.adapter.source(self.benchmark)
        baseline, baseline_raw = self.adapter.config(self.configs['baseline'], BASELINE_SNAPSHOT)
        self.report['source_before'] = proof; self.report['baseline_before'] = baseline_raw; self.save()
        alternative = self.configs['alternative']
        built = self.journal.once('prepare_chunks', 'POST', '/api/documents/' + SOURCE_ID + '/chunk-sets',
            chunk_build_body(alternative['chunk_config']))
        chunkset = built['chunk_set']
        assert chunkset['document_id'] == SOURCE_ID and chunkset['document_version_id'] == VERSION_ID
        assert chunkset['config'] == alternative['chunk_config'] and chunkset['config_hash'] == digest(alternative['chunk_config'])
        assert chunkset['parser_version'] == baseline_raw['chunk_set']['parser_version']
        assert chunkset['parsed_artifact_hash'] == source['parsed_artifact_sha256']
        # Inspect original mappings and the complete token count before paid indexing.
        actual_chunkset, chunks = self.adapter.chunks(chunkset['id'], alternative)
        verify_frozen_snapshot(actual_chunkset, chunkset)
        assert actual_chunkset['total_embedding_input_tokens'] <= 500000
        span_map = {s['source_span_id']: s['text'] for s in source['spans']}
        for chunk in chunks:
            for mapping in chunk['mappings']:
                assert chunk['text'][mapping['chunk_start']:mapping['chunk_end']] == span_map[mapping['source_span_id']][mapping['start']:mapping['end']]
        accepted = self.journal.once('prepare_dense', 'POST', '/api/corpus-snapshots', {'chunk_set_ids': [chunkset['id']]})
        dense_id = accepted['snapshot']['id']
        assert accepted['snapshot']['members'][0]['chunk_set_id'] == chunkset['id']
        self.budget(.01)
        dense = self.journal.once('process_dense', 'LOCAL', '/dense/process_snapshot/' + dense_id, {})['snapshot']
        assert dense['id'] == dense_id and dense['status'] == 'dense_ready'
        accepted = self.journal.once('prepare_hybrid', 'POST', '/api/hybrid/snapshots', {'dense_snapshot_id': dense_id})
        hybrid_id = accepted['snapshot']['id']
        ready = self.journal.once('process_hybrid', 'LOCAL', '/hybrid/process_snapshot/' + hybrid_id, {})['snapshot']
        assert ready['id'] == hybrid_id and ready['status'] == 'ready'
        prepared, alternative_raw = self.adapter.config(alternative, hybrid_id)
        final_source, final_proof = self.adapter.source(self.benchmark); assert final_source == source
        value = {'schema_version': 'm13-preparation-v1', 'benchmark_id': self.benchmark['manifest']['benchmark_id'],
            'freeze_sha256': self.benchmark['freeze_sha256'], 'sources': [source], 'configs': [baseline, prepared]}
        if self.preparation_path.exists():
            old, _ = read_private(self.preparation_path); assert old == value, 'Existing preparation differs'
        else: save_private(self.preparation_path, value, exclusive=True)
        self.preparation = self.core.load_preparation(self.preparation_path, self.benchmark)
        self.report.update(preparation_sha256=self.preparation['sha256'], alternative_prepared=alternative_raw,
            source_after_preparation=final_proof, after_preparation_budget=self.budget())
        self.save()

    def retrieval(self):
        prep = self.load_preparation(); self.budget()
        source, proof = self.adapter.source(self.benchmark); assert source == prep['sources'][0]
        self.report['source_before_retrieval'] = proof; self.save()
        for question in self.benchmark['questions']:
            for config in self.benchmark['configs']:
                if any(r['kind'] == 'retrieval' and r['question_id'] == question['question_id'] and r['config_id'] == config['config_id'] for r in self.report['rows']): continue
                prepared = next(c for c in prep['configs'] if c['config_id'] == config['config_id'])
                self.retrieval_case(question, config, prepared)
        source, proof = self.adapter.source(self.benchmark); assert source == prep['sources'][0]
        self.report['source_after_retrieval'] = proof; self.save()

    def retrieval_case(self, question, config, prepared):
        label = question['question_id'] + '_' + config['config_id']
        account = self.before_case(label, .00202)
        eligible = sorted(c['chunk_id'] for c in self.core.eligible_chunks(self.benchmark, self.preparation, config['config_id'], question['filters']))
        search = context = None; raw = {'kind': 'actual_retrieval', 'question_id': question['question_id'], 'config_id': config['config_id']}
        row = {'kind': 'retrieval', 'question_id': question['question_id'], 'split': question['split'], 'config_id': config['config_id'],
            'freeze_sha256': self.benchmark['freeze_sha256'], 'preparation_sha256': self.preparation['sha256'],
            'snapshot_id': prepared['hybrid_snapshot_id'], 'filters': question['filters'], 'status': 'failed',
            'error_code': 'INCOMPLETE_EXECUTION', 'search_id': None, 'context_id': None, 'search_created_at': None,
            'context_created_at': None, 'search_cached': None, 'context_cached': None, 'context_mode': None,
            'eligible_chunk_ids': eligible, 'rankings': dict.fromkeys(('lexical', 'dense', 'rrf', 'rerank')),
            'selected_context': None, 'timing_ms': {'search': None, 'context': None, 'pipeline': None},
            'usage': retrieval_usage(None, None, 0, 0), 'raw_sha256': digest(raw)}
        try:
            search = self.journal.once(label + '_search', 'POST', '/api/hybrid/search',
                {'snapshot_id': prepared['hybrid_snapshot_id'], 'question': question['text'],
                 'filters': question['filters'], 'parameters': config['retrieval_parameters']})
            raw['search'] = search
            search_op = self.report['operations'][label + '_search']
            row.update(search_id=search['id'], search_created_at=search['created_at'], search_cached=search['cached'])
            row['timing_ms']['search'] = search_op['elapsed_ms']
            row['rankings'].update(_search_projection(question, config, prepared, search, eligible)[0])
            if label + '_context' not in self.report['operations']: self.budget(.002)
            context = self.journal.once(label + '_context', 'POST', '/api/contexts', {'search_id': search['id'], 'question': question['text']})
            raw['context'] = context
            context_op = self.report['operations'][label + '_context']
            row.update(context_id=context['id'], context_created_at=context['created_at'], context_cached=context['cached'], context_mode=context['mode'])
            row['timing_ms'].update(context=context_op['elapsed_ms'], pipeline=(context_op['monotonic_finished'] - search_op['monotonic_started']) * 1000)
            projections = project_rankings(question, config, prepared, search, context, eligible)
            after = self.budget(); account['after'] = after
            search_op, context_op = [self.report['operations'][label + suffix] for suffix in ('_search', '_context')]
            row.update(status='completed', error_code=None, search_id=search['id'], context_id=context['id'],
                search_created_at=search['created_at'], context_created_at=context['created_at'], search_cached=search['cached'],
                context_cached=context['cached'], context_mode=context['mode'], **projections,
                timing_ms={'search': search_op['elapsed_ms'], 'context': context_op['elapsed_ms'],
                    'pipeline': (context_op['monotonic_finished'] - search_op['monotonic_started']) * 1000},
                usage=retrieval_usage(search, context, account['before']['total_usd'], after['total_usd']))
            if not eligible:
                assert context['mode'] == 'empty' and row['usage']['embedding_calls'] == row['usage']['rerank_calls'] == 0
                assert row['usage']['new_cost_usd'] == 0
        finally:
            if 'after' not in account:
                try:
                    observed = self.adapter.budget()
                    checker.number(observed['total_usd'])
                    assert observed['utc_day'] == account['before']['utc_day']
                    assert observed['total_usd'] >= account['before']['total_usd'] - 1e-9
                    account['after'] = observed
                except (Exception, KeyboardInterrupt) as error:
                    account['after_unavailable'] = {'failure_type': type(error).__name__}
            after_total = account.get('after', {}).get('total_usd')
            try: row['usage'] = retrieval_usage(search, context, account['before']['total_usd'], after_total)
            except AssertionError:
                account['after_invalid'] = True; after_total = None
                row['usage'] = retrieval_usage(search, context, account['before']['total_usd'], None)
            raw['accounting'] = {'status': 'observed_budget_delta' if after_total is not None else 'unavailable_known_usage_lower_bound',
                'before': account['before'], 'after': account.get('after'),
                'unresolved_operations': [name for name in (label + '_search', label + '_context')
                    if name in self.report['operations'] and self.report['operations'][name]['phase'] == 'submitted'],
                'uncertainty_basis': 'Known uncertain reservations plus unattributed observed workspace budget delta; unavailable accounting remains a lower bound.'}
            row['raw_sha256'] = digest(raw); self.report['raw'][label] = raw
            self.report['rows'].append(row); self.save()

    def generation(self):
        prep = self.load_preparation(); self.budget()
        source, proof = self.adapter.source(self.benchmark); assert source == prep['sources'][0]
        self.report['source_before_generation'] = proof; self.save()
        prepared = next(c for c in prep['configs'] if c['config_id'] == 'baseline')
        for case in generation_order(self.benchmark):
            if any(r['kind'] == 'generation' and r['case_id'] == case['case_id'] for r in self.report['rows']): continue
            self.generation_case(case, self.questions[case['question_id']], prepared)
        source, proof = self.adapter.source(self.benchmark); assert source == prep['sources'][0]
        self.report['source_after_generation'] = proof; self.save()

    def generation_case(self, case, question, prepared):
        self.report.setdefault('incomplete_cases', {})[case['case_id']] = {'status': 'running',
            'question_id': question['question_id'], 'case_id': case['case_id'], 'freeze_sha256': self.benchmark['freeze_sha256']}
        self.save()
        try:
            self._generation_case(case, question, prepared)
            del self.report['incomplete_cases'][case['case_id']]
            self.report.get('partial_generation', {}).pop(case['case_id'], None)
            self.save()
        except (Exception, KeyboardInterrupt) as error:
            self.report['incomplete_cases'][case['case_id']].update(status='failed', failure_type=type(error).__name__,
                safe_error='Required case is incomplete; preserve original run and request keys. Do not resample.')
            self.save(); raise

    def observe_generation(self, case, field, value):
        assert field in ('admission', 'run', 'scope', 'audit', 'evidence', 'overlap', 'source_pins', 'search', 'context', 'details')
        checker.bounded_json(value, MAXIMUM)
        self.report.setdefault('partial_generation', {}).setdefault(case['case_id'], {})[field] = value
        self.save()

    def _generation_case(self, case, question, prepared):
        label = 'generation_' + case['case_id'].replace('-', '_'); account = self.before_case(label, .25)
        expected_eligible = sorted(c['chunk_id'] for c in self.core.eligible_chunks(self.benchmark, self.preparation, 'baseline', question['filters']))
        admitted = self.journal.once(label + '_admit', 'POST', '/api/runs', {'question': question['text'],
            'corpus_snapshot_id': prepared['hybrid_snapshot_id'], 'filters': question['filters'],
            'include_open_targets': False, 'profile_id': 'papers-m11-v1'})
        self.observe_generation(case, 'admission', admitted)
        run_id = admitted['run_id']; checker.identity(run_id)
        self.journal.once(label + '_worker', 'LOCAL', '/workflow/run_once/' + run_id, {})
        run = self.adapter.get_run(run_id); self.observe_generation(case, 'run', run); checker.verify_run(run)
        assert run['status'] in checker.TERMINAL, 'Run remains unresolved; do not admit a replacement'
        assert run['corpus_snapshot_id'] == prepared['hybrid_snapshot_id']
        assert run['configuration_hash'] == self.configs['baseline']['workflow_profile_sha256']
        assert run['query_hash'] == normalized_query_hash(question['text'])
        scope = self.adapter.run_scope(run_id); self.observe_generation(case, 'scope', scope)
        assert sorted(scope['scope']['eligible_chunk_ids']) == expected_eligible
        assert scope['input']['question'] == question['text'] and scope['input']['filters'] == question['filters']
        audit = self.adapter.capture(run_id, require_checkpoint=False)
        self.observe_generation(case, 'audit', audit)
        assert audit['run'] == run
        verify_generation_audit(audit)
        evidence = self.adapter.json('GET', '/api/runs/' + run_id + '/evidence')
        self.observe_generation(case, 'evidence', evidence)
        overlap = self.adapter.json('GET', '/api/runs/' + run_id + '/overlap')
        self.observe_generation(case, 'overlap', overlap)
        pins = self.adapter.source_pins(run_id)
        self.observe_generation(case, 'source_pins', pins)
        verify_generation_pins(run, pins, prepared)
        search = self.adapter.json('GET', '/api/hybrid/searches/' + run['search_id']) if run['search_id'] else None
        self.observe_generation(case, 'search', search)
        context = self.adapter.json('GET', '/api/contexts/' + run['context_id']) if run['context_id'] else None
        self.observe_generation(case, 'context', context)
        details = {identity: self.adapter.json('GET', '/api/chunks/' + identity) for identity in context['context_chunk_ids']} if context else {}
        self.observe_generation(case, 'details', details)
        if search and context: project_rankings(question, self.configs['baseline'], prepared, search, context, expected_eligible)
        verified = checker.verify_evidence(run, evidence, context=context, details=details, source_pins=pins)
        verify_failed_evidence(run, evidence)
        verify_run_overlap(run, overlap, evidence['assessment'])
        draft = evidence['draft']; citations_valid = verified['scope'] == 'source_bindings' if draft else evidence['availability'] == 'empty' if run['status'] == 'insufficient' else None
        if draft:
            span_map = {s['source_span_id']: s['text'] for s in self.preparation['sources'][0]['spans']}
            for citation in draft['citations']:
                assert span_map[citation['source_span_id']][citation['source_start']:citation['source_end']] == citation['quote']
                assert citation['metadata_revision_id'] == METADATA_ID
        after = self.budget(); account['after'] = after; u = run['usage']
        cache = generation_cache(scope, run)
        answer = '\n'.join([c['claim_text'] for c in draft['claims']] + draft['unanswered_questions'] + draft['limitations']) if draft else None
        raw = {'kind': 'actual_generation', 'question_id': question['question_id'], 'case_id': case['case_id'], 'run': run, 'audit': audit, 'scope': scope, 'evidence': evidence,
            'overlap': overlap, 'source_pins': pins, 'search': search, 'context': context, 'details': details}
        op = self.report['operations'][label + '_worker']
        row = {'kind': 'generation', **case, 'split': question['split'], 'freeze_sha256': self.benchmark['freeze_sha256'],
            'preparation_sha256': self.preparation['sha256'], 'snapshot_id': prepared['hybrid_snapshot_id'], 'filters': question['filters'],
            'status': run['status'] if run['status'] in ('failed', 'cancelled') else 'completed',
            'error_code': run['error']['code'] if run['error'] else 'CANCELLED' if run['status'] == 'cancelled' else None, 'run_id': run_id, 'draft_id': run['draft_id'],
            'context_id': run['context_id'], 'assessment_id': run['assessment_id'],
            'registry_snapshot_id': run['evidence_registry_snapshot_id'], 'registry_revision': run['registry_revision'],
            'run_status': run['status'], 'answer_status': run['answer_status'] if run['answer_status'] in ('supported', 'partial', 'insufficient') else None,
            'answer_text': answer, 'generation_calls': u['generation_calls'], 'empty_scope': not expected_eligible,
            **cache,
            'timing_ms': {'workflow': op['elapsed_ms']},
            'usage': {'recorded_estimate_usd': u['new_estimated_usd'] + u['reused_estimated_usd'],
                'new_cost_usd': u['new_estimated_usd'], 'uncertain_reserved_usd': u['uncertain_usd'],
                'embedding_calls': u['embedding_calls'], 'rerank_calls': u['rerank_calls'],
                'read_units': 0 if not search or cache['retrieval_cached'] else search['usage']['read_units'],
                'write_units': 0 if not search or cache['retrieval_cached'] else search['usage']['write_units'], 'cost_status': 'partial'},
            'checks': initial_semantic_checks(question, citations_valid=citations_valid, source_scope_valid=True,
                empty_scope=not expected_eligible, generation_calls=u['generation_calls'], answer_status=run['answer_status']),
            'raw_sha256': digest(raw)}
        assert abs(after['total_usd'] - account['before']['total_usd'] - u['new_estimated_usd'] - u['uncertain_usd']) < .0000001
        self.report['raw'][label] = raw; self.report['rows'].append(row); self.save()
        assert row['checks']['expected_behavior'] != 'fail', 'Deterministic source/no-answer safety failure'
        assert not u['uncertain'], 'Uncertain provider outcome requires inspection'

    def graph(self):
        self.load_preparation(); self.check_frozen(); self.budget()
        comparisons = []
        for question_id in self.benchmark['manifest']['graph_question_ids']:
            row = next(r for r in self.report['rows'] if r['kind'] == 'generation' and r['case_id'] == question_id + '-1')
            raw = self.report['raw']['generation_' + question_id + '_1']
            current = self.adapter.json('GET', '/api/runs/' + row['run_id'] + '/overlap')
            assert current == raw['overlap'], 'Current graph sidecar differs from original question basis'
            comparisons.append(real_graph_comparison(row, raw))
        self.report['real_graph_comparisons'] = comparisons; self.save()
        verify_graph_reports(self.benchmark, self.report)
        for spec in SYNTHETIC_GRAPH_CASES:
            name, identity = spec['name'], spec['assessment_id']
            if name in self.report.setdefault('synthetic_graph', {}): continue
            preflight = {'current_status': self.adapter.json('GET', '/api/graph/assessments/' + identity),
                'assessment': self.adapter.json('GET', '/api/registry/assessments/' + identity),
                'historical_result': self.adapter.json('GET', '/api/graph/results/' + spec['historical_result_id'])}
            verify_graph_preflight(spec, preflight)
            self.report.setdefault('synthetic_graph_preflight', {})[name] = preflight; self.save()
            result = self.journal.once('synthetic_graph_' + name, 'POST', '/api/graph/query', graph_request(spec))
            readback = self.adapter.json('GET', '/api/graph/results/' + result['id'])
            self.report['synthetic_graph'][name] = synthetic_graph_diagnostic(spec, preflight, result, readback)
            self.save()


    def execute(self, phase):
        order = ('prepare', 'retrieval', 'generation', 'graph')
        assert phase in order and self.report['phases'] == list(order[:len(self.report['phases'])])
        if phase in self.report['phases']: return self.report
        assert len(self.report['phases']) == order.index(phase), 'Execute milestone phases sequentially'
        self.report.update(status='running', checking_phase=phase); self.save()
        try:
            getattr(self, phase)()
            if phase != 'prepare':
                self.report['scores'] = replay(self.benchmark, self.preparation, self.report, require_graph_complete=phase == 'graph')
            self.report['phases'].append(phase)
            self.report.update(status='phase_complete', finished_at=m11.now(), final_budget=self.budget())
            self.save(); return self.report
        except (Exception, KeyboardInterrupt):
            self.report.update(status='failed', failed_phase=self.report.get('checking_phase'), finished_at=m11.now(),
                safe_error='M13 stopped. Inspect preserved evidence; uncertain operations must never be repeated.')
            self.save(); raise


def real_graph_comparison(row, raw):
    run = raw['run']; assert run['run_id'] == row['run_id']
    for field in ('draft_id', 'context_id', 'assessment_id'): assert run[field] == row[field]
    assert run['evidence_registry_snapshot_id'] == row['registry_snapshot_id'] and run['registry_revision'] == row['registry_revision']
    assert row['question_id'] in ('D07', 'D08', 'D10') and raw['question_id'] == row['question_id']
    evidence, overlap = raw['evidence'], raw['overlap']
    assert evidence['run_id'] == overlap['run_id'] == row['run_id']
    verify_run_overlap(run, overlap, evidence['assessment'])
    dense_ids = [h['chunk_id'] for h in raw['search']['branches']['dense']['hits']] if raw['search'] else []
    if evidence['assessment']:
        checker._assessment(run, evidence['assessment'])
        for summary in evidence['assessment']['summaries']:
            if summary['unit'] in ('independent_studies', 'unique_participants'): assert summary['value'] is None
    return {'question_id': row['question_id'], 'run_id': row['run_id'], 'draft_id': row['draft_id'],
        'context_id': row['context_id'], 'assessment_id': row['assessment_id'], 'registry_snapshot_id': row['registry_snapshot_id'],
        'registry_revision': row['registry_revision'], 'dense_passage_ids': dense_ids, 'sidecar_status': overlap['status'],
        'sidecar_coverage': overlap['coverage'], 'graph_result_ids': [r['id'] for r in overlap['results']],
        'independent_studies': None, 'unique_participants': None, 'measured_semantic_benefit': None,
        'conclusion': 'No human-reviewed independence or participant total established; real-paper graph benefit unmeasured.',
        'human_review_status': 'pending', 'raw_sha256': digest(raw)}


def graph_request(spec):
    return {'assessment_id': spec['assessment_id'], 'template': spec['template'],
        'root_ids': spec['root_ids'], 'max_nodes': 100}


def verify_graph_preflight(spec, preflight):
    checker.closed(preflight, ('current_status', 'assessment', 'historical_result'))
    checker.bounded_json(preflight, MAXIMUM)
    status, assessment, historical = (preflight[k] for k in ('current_status', 'assessment', 'historical_result'))
    assert status['assessment_id'] == assessment['id'] == historical['assessment_id'] == spec['assessment_id']
    assert historical['id'] == spec['historical_result_id'] and digest(historical) == spec['historical_sha256']
    assert historical['template'] == spec['template'] and historical['root_ids'] == spec['root_ids']
    assert historical['max_nodes'] == 100 and historical['state'] in ('ready', 'stale') and historical['truncated'] is False
    assert assessment['basis'] == 'illustrative' and status['dataset']['kind'] == 'illustrative'
    assert status['dataset']['id'] == assessment['dataset_id']
    assert status['evidence_registry_snapshot_id'] == assessment['evidence_registry_snapshot_id']
    assert status['registry_revision'] == status['projection_revision'] == assessment['registry_revision']
    assert status['current_registry_revision'] >= status['registry_revision']
    assert status['state'] == ('ready' if status['current_registry_revision'] == status['registry_revision'] else 'stale')
    available = [r['id'] for r in status['roots'][spec['template']]]
    assert len(available) == len(set(available)) and set(spec['root_ids']) <= set(available)
    matches = [r for r in status['saved_results'] if r['id'] == spec['historical_result_id']]
    assert len(matches) <= 1
    if matches:
        assert matches[0] == {k: historical[k] for k in ('id', 'template', 'root_ids', 'created_at')}
    else:
        # The canonical status caps history at twenty; the exact immutable GET
        # above still proves an older pinned result without choosing another one.
        assert len(status['saved_results']) == 20 and 'Older saved query results omitted; retrieve them by ID.' in status['warnings']
    graph_checker = _module('m13_graph_preflight_checker', 'm10_smoke.py')
    graph_checker.verify_graph(historical, assessment)


def synthetic_graph_diagnostic(spec, preflight, result, readback):
    verify_graph_preflight(spec, preflight)
    status, assessment, historical = (preflight[k] for k in ('current_status', 'assessment', 'historical_result'))
    assert result == readback
    assert result['assessment_id'] == spec['assessment_id'] and result['template'] == spec['template']
    assert result['root_ids'] == spec['root_ids'] and result['max_nodes'] == 100
    assert result['state'] == status['state'] and result['truncated'] is False
    assert result['current_registry_revision'] == status['current_registry_revision']
    # A repeat traversal of the same frozen fixture must preserve every source,
    # review, relationship, count and bound. Only query-time fields can change.
    dynamic = {'id', 'created_at', 'current_registry_revision', 'state', 'warnings'}
    assert {k:v for k,v in result.items() if k not in dynamic} == {k:v for k,v in historical.items() if k not in dynamic}
    graph_checker = _module('m13_graph_result_checker', 'm10_smoke.py')
    proof = graph_checker.verify_graph(result, assessment)
    return {'label': 'synthetic_fixture_relationship_diagnostic',
        'baseline': 'source_assertions_without_traversal_not_vector_retrieval', **preflight,
        'result': result, 'result_readback': readback, 'verification': proof,
        'source_assertion_ids': [a['id'] for a in result['assertions']],
        'relationships': [{'type': e['type'], 'relation': e['relation']} for e in result['edges']],
        'independent_studies': None, 'unique_participants': None, 'safe_to_sum': False,
        'measured_semantic_benefit': None, 'human_review_status': 'pending'}


def verify_graph_reports(benchmark, report, *, require_complete=False):
    wanted = benchmark['manifest']['graph_question_ids']
    comparisons = report.get('real_graph_comparisons', [])
    assert isinstance(comparisons, list) and len(comparisons) <= len(wanted)
    seen = set()
    for comparison in comparisons:
        identity = comparison['question_id']; assert identity in wanted and identity not in seen; seen.add(identity)
        rows = [r for r in report['rows'] if r['kind'] == 'generation' and r['case_id'] == identity + '-1']
        assert len(rows) == 1
        raw = report['raw']['generation_' + identity + '_1']
        assert digest(raw) == rows[0]['raw_sha256']
        assert comparison == real_graph_comparison(rows[0], raw)
    specs = {s['name']:s for s in SYNTHETIC_GRAPH_CASES}
    preflights = report.get('synthetic_graph_preflight', {})
    diagnostics = report.get('synthetic_graph', {})
    assert isinstance(preflights, dict) and isinstance(diagnostics, dict)
    assert diagnostics.keys() <= preflights.keys() <= specs.keys()
    operations = {k.removeprefix('synthetic_graph_'):v for k,v in report['operations'].items() if k.startswith('synthetic_graph_')}
    assert operations.keys() <= preflights.keys()
    for name, preflight in preflights.items():
        spec = specs[name]; verify_graph_preflight(spec, preflight)
        if name in operations:
            operation = verify_operation(report, 'synthetic_graph_' + name, 'POST', '/api/graph/query',
                graph_request(spec), allow_submitted=name not in diagnostics and not require_complete)
            if operation['phase'] == 'received':
                response = operation['response']
                synthetic_graph_diagnostic(spec, preflight, response, response)
        if name in diagnostics:
            assert name in operations
            diagnostic = diagnostics[name]
            assert diagnostic == synthetic_graph_diagnostic(spec, preflight, diagnostic['result'], diagnostic['result_readback'])
            assert operations[name]['phase'] == 'received' and operations[name]['response'] == diagnostic['result']
    complete = seen == set(wanted) and diagnostics.keys() == specs.keys()
    if require_complete: assert complete, 'Graph completion requires all three own-question comparisons and four bound fixture results'
    return {'status': 'verified_complete' if complete else 'partial', 'real_required': len(wanted), 'real_present': len(seen),
        'synthetic_required': len(specs), 'synthetic_present': len(diagnostics),
        'measured_semantic_benefit': None, 'human_review_status': 'pending'}


def verify_run_overlap(run, overlap, assessment):
    """Early failed/cancelled runs legitimately have no graph stage or sidecar."""
    if run['status'] in ('failed', 'cancelled') and not run['graph_result_ids'] and not overlap['results']:
        assert overlap['run_id'] == run['run_id'] and overlap['assessment_id'] == run['assessment_id']
        assert overlap['evidence_registry_snapshot_id'] == run['evidence_registry_snapshot_id']
        assert (overlap['status'], overlap['coverage']) in (('unavailable', 'unavailable'), ('not_assessed', 'not_assessable'))
    else: checker.verify_overlap(run, overlap, assessment=assessment)


def generation_cache(scope, run):
    """GET returns original durable flags; only this workflow's stages prove reuse."""
    stages = scope['cache_stages']; result = {}
    for output, field, first, second in [('retrieval_cached', 'search_id', 'prepare_retrieval', 'fuse'),
                                         ('context_cached', 'context_id', 'rerank', 'select_context')]:
        if run[field] is None:
            result[output] = None; continue
        a, b = stages[first], stages[second]
        assert a[field] == b[field] == run[field]
        assert type(a['cached']) is bool and a['cached'] == b['cached']
        result[output] = a['cached']
    return result


def verify_operation(report, label, method, path, body, *, response=None, allow_submitted=False):
    operation = report['operations'][label]
    validate_route(method, path); checker.identity(operation['key'])
    assert (operation['method'], operation['path'], operation['body']) == (method, path, body)
    assert operation['request_hash'] == m12.request_hash(method, path, body)
    assert operation['phase'] in (('submitted', 'received') if allow_submitted else ('received',))
    if operation['phase'] == 'received':
        assert digest(operation['response']) == operation['response_hash']
        if response is not None: assert operation['response'] == response
        checker.number(operation['elapsed_ms'])
    else: assert response is None
    return operation


def replay(benchmark, preparation, report, *, require_graph_complete=False):
    """Offline verification never constructs a live adapter or allocates keys."""
    assert report['freeze_sha256'] == benchmark['freeze_sha256'] and report['preparation_sha256'] == preparation['sha256']
    configs = {c['config_id']: c for c in benchmark['configs']}
    prepared = {c['config_id']: c for c in preparation['configs']}
    questions = {q['question_id']: q for q in benchmark['questions']}
    core = _module('m13_core_for_replay', 'm13_evaluation.py')
    keys = [operation['key'] for operation in report['operations'].values()]
    assert len(keys) == len(set(keys))
    for key in keys: checker.identity(key)
    for row in report['rows']:
        label = row['question_id'] + '_' + row['config_id'] if row['kind'] == 'retrieval' else 'generation_' + row['case_id'].replace('-', '_')
        raw = report['raw'][label]; assert digest(raw) == row['raw_sha256']
        if row['kind'] == 'retrieval':
            search, context = raw.get('search'), raw.get('context')
            question = questions[row['question_id']]; config = configs[row['config_id']]; prepared_config = prepared[row['config_id']]
            verify_operation(report, label + '_search', 'POST', '/api/hybrid/search',
                {'snapshot_id': prepared_config['hybrid_snapshot_id'], 'question': question['text'],
                 'filters': question['filters'], 'parameters': config['retrieval_parameters']},
                response=search, allow_submitted=row['status'] != 'completed')
            if label + '_context' in report['operations']:
                assert search is not None
                verify_operation(report, label + '_context', 'POST', '/api/contexts',
                    {'search_id': search['id'], 'question': question['text']}, response=context,
                    allow_submitted=row['status'] != 'completed')
            if search:
                search_rankings = _search_projection(question, config, prepared_config, search, row['eligible_chunk_ids'])[0]
                assert all(row['rankings'][name] == ranking for name, ranking in search_rankings.items())
            if context:
                projection = project_rankings(question, config, prepared_config, search, context, row['eligible_chunk_ids'])
                assert projection['rankings'] == row['rankings'] and projection['selected_context'] == row['selected_context']
            for name, value in [('search', search), ('context', context)]:
                for field in ('id', 'created_at', 'cached'): assert row[name + '_' + field] == (value[field] if value else None)
            assert row['context_mode'] == (context['mode'] if context else None)
            account = report['case_accounting'][label]
            assert raw['accounting']['before'] == account['before'] and raw['accounting']['after'] == account.get('after')
            after_total = account.get('after', {}).get('total_usd') if not account.get('after_invalid') else None
            assert raw['accounting']['status'] == ('observed_budget_delta' if after_total is not None else 'unavailable_known_usage_lower_bound')
            assert row['usage'] == retrieval_usage(search, context, account['before']['total_usd'], after_total)
            first = report['operations'][label + '_search']; last = report['operations'].get(label + '_context')
            assert row['timing_ms'] == {'search': first['elapsed_ms'] if search else None,
                'context': last['elapsed_ms'] if context else None,
                'pipeline': (last['monotonic_finished'] - first['monotonic_started']) * 1000 if context else None}
        elif row['kind'] == 'generation':
            assert raw['run']['run_id'] == row['run_id'] and raw['run']['status'] == row['run_status']
            run = raw['run']; question = questions[row['question_id']]; config = prepared['baseline']
            assert raw['audit']['run'] == run
            verify_generation_audit(raw['audit'])
            verify_generation_pins(run, raw['source_pins'], config)
            admission = verify_operation(report, label + '_admit', 'POST', '/api/runs',
                {'question': question['text'], 'corpus_snapshot_id': config['hybrid_snapshot_id'], 'filters': question['filters'],
                 'include_open_targets': False, 'profile_id': 'papers-m11-v1'})
            assert admission['response']['run_id'] == run['run_id'] and admission['response']['reused'] is False
            worker = verify_operation(report, label + '_worker', 'LOCAL', '/workflow/run_once/' + run['run_id'], {})
            assert worker['response'] == {'run_id': run['run_id'], 'returncode': 0, 'targeted': True}
            assert raw['question_id'] == row['question_id'] and raw['case_id'] == row['case_id']
            for field in ('draft_id', 'context_id', 'assessment_id', 'registry_revision'): assert row[field] == run[field]
            assert row['registry_snapshot_id'] == run['evidence_registry_snapshot_id']
            assert row['snapshot_id'] == run['corpus_snapshot_id'] == config['hybrid_snapshot_id']
            assert run['configuration_hash'] == configs['baseline']['workflow_profile_sha256']
            assert run['query_hash'] == normalized_query_hash(question['text'])
            assert raw['scope']['input']['question'] == raw['evidence']['input']['question'] == question['text']
            assert raw['scope']['input']['filters'] == raw['evidence']['input']['filters'] == question['filters']
            assert sorted(raw['scope']['scope']['eligible_chunk_ids']) == sorted(c['chunk_id'] for c in core.eligible_chunks(benchmark, preparation, 'baseline', question['filters']))
            cache = generation_cache(raw['scope'], run)
            assert all(row[field] == value for field, value in cache.items())
            u = run['usage']; search = raw['search']
            assert row['generation_calls'] == u['generation_calls']
            assert row['answer_status'] == (run['answer_status'] if run['answer_status'] in ('supported', 'partial', 'insufficient') else None)
            draft = raw['evidence']['draft']
            answer = '\n'.join([c['claim_text'] for c in draft['claims']] + draft['unanswered_questions'] + draft['limitations']) if draft else None
            assert row['answer_text'] == answer
            assert row['usage'] == {'recorded_estimate_usd': u['new_estimated_usd'] + u['reused_estimated_usd'],
                'new_cost_usd': u['new_estimated_usd'], 'uncertain_reserved_usd': u['uncertain_usd'],
                'embedding_calls': u['embedding_calls'], 'rerank_calls': u['rerank_calls'],
                'read_units': 0 if not search or cache['retrieval_cached'] else search['usage']['read_units'],
                'write_units': 0 if not search or cache['retrieval_cached'] else search['usage']['write_units'], 'cost_status': 'partial'}
            assert row['timing_ms']['workflow'] == report['operations'][label + '_worker']['elapsed_ms']
            checker.verify_evidence(raw['run'], raw['evidence'], context=raw['context'], details=raw['details'], source_pins=raw['source_pins'])
            verify_failed_evidence(run, raw['evidence'])
            verify_run_overlap(raw['run'], raw['overlap'], raw['evidence']['assessment'])
    graph_diagnostics = verify_graph_reports(benchmark, report, require_complete=require_graph_complete or 'graph' in report.get('phases', []))
    scores = core.score_results(benchmark, report['rows'], preparation)
    scores['graph_diagnostics'] = graph_diagnostics
    missing_accounting = [label for label, raw in report['raw'].items()
        if raw.get('accounting', {}).get('status') == 'unavailable_known_usage_lower_bound']
    incomplete_generation = sorted(report.get('incomplete_cases', {}))
    if missing_accounting or incomplete_generation:
        known = []; unavailable = []
        scored_ids = {r['run_id'] for r in report['rows'] if r['kind'] == 'generation' and r['run_id']}
        for case_id in incomplete_generation:
            partial = report.get('partial_generation', {}).get(case_id, {})
            run = partial.get('run')
            if not run:
                unavailable.append(case_id); continue
            try:
                checker.verify_run(run)
                case = next(c for c in benchmark['manifest']['generation_cases'] if c['case_id'] == case_id)
                question = questions[case['question_id']]
                operation = verify_operation(report, 'generation_' + case_id.replace('-', '_') + '_admit', 'POST', '/api/runs',
                    {'question': question['text'], 'corpus_snapshot_id': prepared['baseline']['hybrid_snapshot_id'],
                     'filters': question['filters'], 'include_open_targets': False, 'profile_id': 'papers-m11-v1'})
                assert operation['response']['run_id'] == run['run_id'] and operation['response']['reused'] is False
                if run['run_id'] in scored_ids: continue
                assert run['run_id'] not in {r['run_id'] for r in known}
                usage = run['usage']
                known.append({'case_id': case_id, 'run_id': run['run_id'], 'generation_calls': usage['generation_calls'],
                    'new_estimated_usd': usage['new_estimated_usd'], 'uncertain_usd': usage['uncertain_usd'],
                    'reserved_usd': usage['reserved_usd'], 'cost_status': usage['cost_status']})
            except (AssertionError, KeyError, StopIteration): unavailable.append(case_id)
        scores['cost']['scope'] = 'scored_rows_only_excludes_reported_incomplete_cases'
        scores['execution_accounting'] = {'status': 'incomplete_known_usage_lower_bound', 'case_ids': missing_accounting,
            'incomplete_generation_case_ids': incomplete_generation, 'known_unscored_generation_usage': known,
            'unmeasured_generation_case_ids': unavailable,
            'known_new_cost_lower_bound_usd': scores['cost']['new_cost_usd'] + sum(r['new_estimated_usd'] for r in known),
            'unknown_cost_is_zero': False}
        scores['limitations'].append('Failed-case accounting is incomplete. Scored-row costs exclude separately reported known unscored generation usage; the combined amount is a lower bound, not zero unknown spending.')
    return scores


def main(argv=None):
    import argparse
    import fcntl
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--continue-confirmed', action='store_true')
    parser.add_argument('--phase', choices=('prepare', 'retrieval', 'generation', 'graph', 'replay'), required=True)
    parser.add_argument('--benchmark', type=Path, default=ROOT / 'evals')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--preparation', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.phase != 'replay' and not args.live: parser.error('--live is required; no live action ran')
    report = adapter = output = None; mutated = False
    try:
        core = _module('m13_core_cli', 'm13_evaluation.py')
        benchmark = core.load_benchmark(args.benchmark)
        output = m11.validate_output(args.output); preparation_path = m11.validate_output(args.preparation)
        assert output != preparation_path
        if args.phase == 'replay':
            report, _ = read_private(output); preparation = core.load_preparation(preparation_path, benchmark)
            scores = replay(benchmark, preparation, report)
            print(json.dumps(scores, ensure_ascii=False, allow_nan=False)); return 0
        output.parent.mkdir(parents=True, exist_ok=True)
        lock_path = output.with_name(output.name + '.lock')
        lock = os.open(lock_path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            assert stat.S_ISREG(os.fstat(lock).st_mode)
            os.fchmod(lock, 0o600); fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if output.exists():
                if not args.continue_confirmed:
                    print(json.dumps(inspect_existing(output, benchmark['freeze_sha256']))); return 0
                report, fingerprint = read_private(output)
                confirmed_continuation(report, benchmark['freeze_sha256'])
                assert report['benchmark_path'] == str(args.benchmark.resolve())
                assert report['evaluator_sha256'] == sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest()
                backup = output.with_name(output.stem + '.before-continue-' + fingerprint + '.json')
                if not backup.exists(): os.link(output, backup, follow_symlinks=False)
                else: assert read_private(backup)[1] == fingerprint
                report.setdefault('continuations', []).append({'prior_report_sha256': fingerprint, 'at': m11.now(), 'phase': args.phase})
                mutated = True; save_private(output, report)
            else:
                assert args.phase == 'prepare' and not args.continue_confirmed
                report = new_report(benchmark['freeze_sha256'])
                report.update(benchmark_path=str(args.benchmark.resolve()),
                    evaluator_sha256=sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest(),
                    environment={'concurrency': 1, 'origin': BASE, 'human_review_status': 'pending',
                        'retrieval_latency': 'serial_search_request_then_context_request_monotonic',
                        'workflow_latency': 'targeted_worker_command_including_startup_and_trace_delivery',
                        'prices': 'existing_repository_dated_estimates_partial_pinecone_fees_unknown'})
                save_private(output, report, exclusive=True); mutated = True
            adapter = ActualLocal(output)
            result = Harness(adapter, output, report, benchmark, preparation_path).execute(args.phase)
            print(json.dumps({'status': result['status'], 'phases': result['phases'], 'rows': len(result['rows']),
                'release': 'withheld', 'human_review_status': 'pending'})); return 0
        finally: os.close(lock)
    except (Exception, KeyboardInterrupt):
        if mutated and report is not None and output is not None and report.get('status') != 'failed':
            report.update(status='failed', failed_phase=report.get('checking_phase'), finished_at=m11.now(),
                safe_error='M13 stopped; preserve this report and inspect before further action.')
            save_private(output, report)
        print(json.dumps({'status': 'failed', 'safe_error': 'M13 stopped. Inspect the private report; no uncertain operation may be repeated.'}))
        return 1
    finally:
        if adapter: adapter.close()


if __name__ == '__main__': raise SystemExit(main())
