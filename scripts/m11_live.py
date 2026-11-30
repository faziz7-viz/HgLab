"""Opt-in PRIVATE M11 acceptance runner; importing this module performs no I/O.

Run only after reviewing the backend/CLI and stopping other review workers:
  uv run --project services/api python scripts/m11_live.py --live \
    --snapshot UUID --output .local/m11-live-PRIVATE.json

A new output file is explicit authorization for three bounded admissions. Existing
reports are inspection-only: never automatically retry an ambiguous POST, resume a
run, allocate another key, or repeat paid work. The runner uses the web same-origin
proxy, real worker subprocesses, scoped read-only PostgreSQL and private LangSmith
readback. Unit doubles test control flow only and cannot prove this integration.

response_ref in audit proofs is a documented UUID5 LOGICAL reference to the actual
(workspace,run,operation,revision) journal row, not a claimed database response ID.
submission_count counts durable journal rows, not provider billing acknowledgments.
"""
from datetime import datetime, timezone
from hashlib import sha256
from fractions import Fraction
from contextlib import contextmanager
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import sys
import tempfile
import threading
import time
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:3000'
QUESTION = 'Which genetic model was described as most robust for predicting advanced and significant fibrosis when added to well-known clinical factors?'
FILTERS = {'year_min': None, 'year_max': None, 'source_types': [], 'full_text_only': False,
           'human_status': None, 'target_ids': [], 'phenotype_ids': [], 'ancestries': [], 'include_unknown': False}
OPERATIONS = {'embedding', 'dense_query', 'rerank', 'extract', 'draft', 'support', 'repair', 'recheck'}
CALL_CAPS = {'embedding': (1, .0008), 'dense_query': (1, 0), 'rerank': (1, .002),
             'extract': (1, .039), 'draft': (1, .039), 'support': (1, .039), 'repair': (2, .039), 'recheck': (2, .039)}
_SPEC = importlib.util.spec_from_file_location('m11_independent_checker', ROOT / 'scripts/m11_smoke.py')
checker = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(checker)


class HarnessFailure(RuntimeError):
    """Only static safe messages cross the command-line boundary."""


def now():
    return datetime.now(timezone.utc).isoformat()


def save_private(path, value, *, exclusive=False):
    """Atomic, fsynced owner-only reports; never follow an output symlink."""
    path = Path(path)
    assert not path.is_symlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(value, allow_nan=False, ensure_ascii=False, indent=2) + '\n').encode()
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(encoded); stream.flush(); os.fsync(stream.fileno())
        if exclusive:
            os.link(temporary, path)
            os.unlink(temporary)
        else:
            assert not path.is_symlink()
            os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try: os.fsync(directory)
        finally: os.close(directory)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def new_report(snapshot):
    checker.identity(snapshot)
    cases = {}
    for name in ('source_grounded', 'queued_cancel', 'empty_scope'):
        filters = dict(FILTERS)
        if name == 'empty_scope': filters.update(year_min=2200, year_max=2200)
        cases[name] = {'phase': 'prepared', 'create_key': str(uuid4()), 'run_id': None,
                       'payload': {'question': QUESTION, 'corpus_snapshot_id': snapshot, 'filters': filters,
                                   'include_open_targets': False, 'profile_id': 'papers-m11-v1'}}
    cases['source_grounded']['resume_key'] = str(uuid4())
    return {'schema_version': 'm11-live-private-v1', 'milestone': 'M11', 'snapshot_id': snapshot,
            'status': 'prepared', 'started_at': now(), 'cases': cases,
            'proof_notes': {'response_ref': 'UUID5 logical journal-row reference; not a database response ID',
                            'submission_count': 'durable unique journal row count; not exactly-once provider billing',
                            'unit_doubles_are_live_evidence': False}}


def verify_admission(value):
    checker.closed(value, ('run_id', 'status', 'reused', 'status_url', 'events_url', 'evidence_url', 'overlap_url'))
    checker.identity(value['run_id'])
    assert value['status'] == 'queued' and value['reused'] is False
    for endpoint in ('status', 'events', 'evidence', 'overlap'):
        assert value[endpoint + '_url'] == '/api/v1/runs/' + value['run_id'] + ('' if endpoint == 'status' else '/' + endpoint)


def verify_barrier(value, run_id):
    checker.closed(value, ('event', 'run_id', 'stage', 'checkpoint_id'))
    assert value['event'] == 'acceptance_barrier' and value['run_id'] == run_id and value['stage'] == 'fuse'
    checker.identity(value['checkpoint_id'])


def worker_command(run_id, *, pause=False, recover=False):
    checker.identity(run_id)
    assert not (pause and recover)
    command = ['uv', 'run', '--project', str(ROOT / 'services/api'), 'python', '-m', 'app.workflows.worker', '--run-id', run_id]
    command += ['--recover-only'] if recover else ['--once']
    if pause: command += ['--pause-after', 'fuse']
    return command


def response_reference(workspace_id, run_id, operation, revision):
    checker.identity(workspace_id); checker.identity(run_id)
    assert operation in OPERATIONS and revision in (1, 2)
    return str(uuid5(NAMESPACE_URL, f'm11-journal-response:{workspace_id}:{run_id}:{operation}:{revision}'))


STATE_FIELDS = set('schema_version run_id workspace_id input_ref profile_id configuration_hash corpus_snapshot_id registry_snapshot_id registry_revision scope_ref prepared_search_id dense_result_ref lexical_result_ref search_id rerank_response_ref context_id draft_id assessment_id extraction_ref draft_proposal_ref verification_ref overlap_ref graph_result_ids reconciliation_ref revision repair_count outcome_ref usage_ref'.split())


def _reference_values(values):
    assert isinstance(values, dict) and set(values) <= STATE_FIELDS
    checker.bounded_json(values, 32768)
    for key, value in values.items():
        if key == 'schema_version': assert value == 'm11-state-v1'
        elif key == 'profile_id': assert value == 'papers-m11-v1'
        elif key == 'configuration_hash': checker.fingerprint(value)
        elif key in ('registry_revision', 'repair_count', 'revision'):
            checker.number(value, {'registry_revision': 2147483647, 'repair_count': 1, 'revision': 2}[key], integer=True)
            if key == 'revision': assert value >= 1
        elif key == 'graph_result_ids': checker.distinct(value, 3)
        else: checker.identity(value)


def project_checkpoint(channels, *, run=None, pending_writes=()):
    """Reject unknown application channels; only allow known graph bookkeeping."""
    assert isinstance(channels, dict)
    join = 'join:retrieve_dense+retrieve_lexical:fuse'
    normalized = dict(channels)
    if join in normalized:
        assert type(normalized[join]) is set and not normalized[join]
        normalized[join] = []  # validated empty framework bookkeeping only
    checker.bounded_json(normalized, 32768)
    state = {}
    initial = {}
    for key, value in channels.items():
        if key in STATE_FIELDS:
            state[key] = value
        elif key == '__start__':
            _reference_values(value)
            initial = value
        elif key == join:
            assert type(value) is set and not value
        else:
            assert key.startswith('branch:to:') and key[10:] in checker.STAGES and value is None
    _reference_values(state)
    pins = ('schema_version', 'profile_id', 'run_id', 'workspace_id', 'configuration_hash',
            'corpus_snapshot_id', 'registry_snapshot_id', 'registry_revision', 'input_ref', 'scope_ref')
    for key in set(pins) & initial.keys() & state.keys(): assert initial[key] == state[key]
    if run is not None:
        for values in (initial, state):
            for field, wire in [('run_id', 'run_id'), ('configuration_hash', 'configuration_hash'),
                                ('corpus_snapshot_id', 'corpus_snapshot_id'), ('registry_snapshot_id', 'evidence_registry_snapshot_id'),
                                ('registry_revision', 'registry_revision'), ('profile_id', 'profile_id')]:
                if field in values: assert values[field] == run[wire]
    assert isinstance(pending_writes, (list, tuple)) and len(pending_writes) <= 100
    checker.bounded_json(pending_writes, 32768)
    for write in pending_writes:
        assert isinstance(write, (list, tuple)) and len(write) == 3
        task_id, channel, value = write; checker.identity(task_id)
        if channel in STATE_FIELDS:
            _reference_values({channel: value})
            if channel in pins and channel in state: assert value == state[channel]
        else:
            assert channel.startswith('branch:to:') and channel[10:] in checker.STAGES and value is None
    return state


def verify_journal_payload(row):
    if row['state'] == 'received':
        payload = {'response': row['response'], 'usage': row['usage']}
        encoded = json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
        assert len(encoded) <= 134000 and sha256(encoded).hexdigest() == row['response_hash']
        assert isinstance(row['response'], dict) and isinstance(row['usage'], dict)
    else:
        assert row['state'] == 'submitted' and row['response'] is None and row['usage'] is None and row['response_hash'] is None


def verify_retrieval(search, scope, run):
    """Hand-derived RRF and branch scope checks, without production fusion code."""
    assert search['id'] == run['search_id'] and search['snapshot_id'] == run['corpus_snapshot_id']
    assert search['query_hash'] == run['query_hash']
    assert search['parameters'] == {'dense_top_k': 40, 'lexical_top_k': 40, 'fused_top_k': 80, 'rrf_k': 60}
    assert scope['branch_scope_hashes'] == {'dense': scope['scope_hash'], 'lexical': scope['scope_hash']}
    checker.distinct(scope['eligible_chunk_ids'], 5000)
    branches = {}
    for name in ('dense', 'lexical'):
        branch = search['branches'][name]
        assert branch['status'] == 'succeeded'
        checker.distinct([hit['chunk_id'] for hit in branch['hits']], 40)
        assert [hit['rank'] for hit in branch['hits']] == list(range(1, len(branch['hits']) + 1))
        assert all(hit['chunk_id'] in scope['eligible_chunk_ids'] for hit in branch['hits'])
        branches[name] = {hit['chunk_id']: hit for hit in branch['hits']}
    all_ids = branches['dense'].keys() | branches['lexical'].keys()
    scores = {identity: sum((Fraction(1, 60 + branch[identity]['rank']) if identity in branch else 0) for branch in branches.values()) for identity in all_ids}
    expected = sorted(all_ids, key=lambda identity: (-scores[identity], identity))
    assert search['candidate_count'] == len(all_ids) <= 80
    assert [row['chunk_id'] for row in search['results']] == expected
    for rank, row in enumerate(search['results'], 1):
        assert row['rank'] == rank and math.isclose(row['score'], float(scores[row['chunk_id']]), rel_tol=1e-12)
        for name, branch in branches.items():
            hit = branch.get(row['chunk_id'])
            assert row[name + '_rank'] == (hit['rank'] if hit else None)
            assert row[name + '_score'] == (hit['score'] if hit else None)
    return {'scope': 'retrieval_rrf', 'search_id': search['id'], 'scope_hash': scope['scope_hash'], 'candidates': len(expected)}


def project_accounting(*, workspace_id, run_id, journal, budgets, envelope, run_status='running'):
    """Pure projection of actual selected rows; never replace usage to force parity."""
    checker.identity(workspace_id); checker.identity(run_id)
    assert run_status in checker.STATUSES
    checker.closed(envelope, ('admission_day', 'remaining_usd'))
    day = str(envelope['admission_day'])
    assert re.fullmatch(r'\d{4}-\d{2}-\d{2}', day)
    amount = float(envelope['remaining_usd']); checker.number(amount, .25)
    indexed = {}
    for budget in budgets:
        key = (budget['operation'], budget['revision'])
        assert key not in indexed and key[0] in OPERATIONS and type(key[1]) is int
        expected_revision, cap = CALL_CAPS[key[0]]
        assert key[1] == expected_revision
        assert math.isclose(float(budget['reserved_usd']), cap, rel_tol=0, abs_tol=1e-10)
        assert str(budget['admission_day']) == day
        indexed[key] = budget
    seen, calls = set(), []
    reserved, settled, uncertain = amount, 0., 0.
    for row in journal:
        key = (row['operation'], row['revision'])
        assert key not in seen and key in indexed
        seen.add(key)
        budget = indexed[key]
        hold, actual = float(budget['reserved_usd']), budget['actual_usd']
        checker.number(hold, .25)
        if actual is not None:
            actual = float(actual); checker.number(actual, hold)
        assert row['state'] in ('received', 'submitted')
        checker.fingerprint(row['request_hash'])
        if row['state'] == 'received': checker.fingerprint(row['response_hash'])
        else: assert row['response_hash'] is None and actual is None
        unsettled = hold if actual is None else 0.
        # A saved active response is known and can be parsed safely on resume.
        # An unparsed terminal response retains conservative charge uncertainty.
        uncertain_hold = unsettled if row['state'] == 'submitted' or run_status in checker.TERMINAL else 0.
        calls.append({'operation': key[0], 'revision': key[1], 'request_hash': row['request_hash'],
                      'state': row['state'], 'submission_count': 1,
                      'response_ref': response_reference(workspace_id, run_id, *key) if row['state'] == 'received' else None,
                      'response_hash': row['response_hash'], 'reserved_usd': unsettled,
                      'estimated_usd': actual or 0., 'uncertain_usd': uncertain_hold})
        reserved += unsettled; settled += actual or 0.; uncertain += uncertain_hold
    # An orphan budget could hide a prepared call; do not silently discard it.
    assert seen == indexed.keys() and reserved + settled <= .25 + 1e-9
    return calls, {'admission_day': day, 'envelope_id': run_id, 'admission_count': 1,
                   'reserved_usd': reserved, 'settled_usd': settled, 'uncertain_usd': uncertain}


def inspect_existing(adapter, output, report):
    """Read-only after any earlier attempt, including failures and ambiguous POSTs."""
    report['inspection'] = {'scope': 'read_only', 'at': now(), 'automatic_paid_retry': False}
    for case in report['cases'].values():
        if case['run_id'] is None and case['phase'] == 'create_submitted':
            case['run_id'] = adapter.find_admitted(case['create_key'])
        if case['run_id']:
            case['inspection_run'] = adapter.get_run(case['run_id'])
    save_private(output, report)
    return report


def validate_tail_prepared(adapter, report):
    """Read-only gate for a root-controlled copy of the known failed report.

    No file is written and no create/resume/worker action is performed here.
    Root must preserve the original failure/hash and use a distinct new report.
    """
    assert report['status'] == 'failed'
    assert set(report['cases']) == {'source_grounded', 'queued_cancel', 'empty_scope'}
    source = report['cases']['source_grounded']
    run_id = source['run_id']; checker.identity(run_id)
    checker.identity(source['create_key'])
    saved = source['final_audit']['run']; checker.verify_run(saved)
    assert saved['run_id'] == run_id and saved['status'] in ('completed', 'degraded')
    assert source['phase'] == 'resumed_worker_submitted'
    keys = {source['create_key']}
    for name in ('queued_cancel', 'empty_scope'):
        case = report['cases'][name]
        assert case['phase'] == 'prepared' and case['run_id'] is None
        checker.identity(case['create_key'])
        assert case['create_key'] not in keys
        keys.add(case['create_key'])
        expected = {**source['payload'], 'filters': dict(source['payload']['filters'])}
        if name == 'empty_scope': expected['filters'].update(year_min=2200, year_max=2200)
        assert case['payload'] == expected
        assert case['payload']['corpus_snapshot_id'] == report['snapshot_id']
    current = adapter.get_run(run_id); checker.verify_run(current)
    for field in ('run_id', 'status', 'answer_status', 'created_at', 'execution_started_at', 'deadline_at', 'finished_at',
                  'configuration_hash', 'query_hash', 'filter_hash', 'corpus_snapshot_id', 'evidence_registry_snapshot_id',
                  'registry_revision', 'search_id', 'context_id', 'draft_id', 'assessment_id', 'graph_result_ids', 'usage'):
        assert current[field] == saved[field]
    for name in ('queued_cancel', 'empty_scope'):
        assert adapter.find_admitted(report['cases'][name]['create_key']) is None
    return {'scope': 'prepared_tail_readonly_validation', 'source_run_id': run_id, 'unbound_tail_keys': 2}


TRACE_ID_FIELDS = set('run_id workspace_id trace_id request_id corpus_snapshot_id snapshot_id evidence_registry_snapshot_id assessment_id draft_id context_id search_id'.split())
TRACE_HASH_FIELDS = set('configuration_hash profile_hash query_hash filter_hash prompt_hash schema_hash'.split())
TRACE_COUNT_CAPS = {'registry_revision': 2147483647, 'projection_revision': 2147483647,
    'retry_count': 2, 'attempt': 3, 'cache_hits': 80, 'generation_calls': 5, 'embedding_calls': 1,
    'rerank_calls': 1, 'repair_count': 1, 'graph_queries': 3, 'input_tokens': 200000, 'output_tokens': 10000,
    'candidate_count': 80, 'context_count': 8, 'evidence_count': 8, 'claim_count': 8, 'supported_claims': 8,
    'rejected_count': 1600, 'returned_count': 2000, 'elapsed_ms': 2147483647, 'execution_ms': 120000, 'remaining_ms': 120000}
TRACE_BOOLS = {'diagnostics_redacted', 'cached', 'reused', 'uncertain'}
TRACE_COSTS = {'new_estimated_usd', 'reused_estimated_usd', 'reserved_usd', 'uncertain_usd'}
TRACE_SERVICE_COUNTS = {'ls_run_depth': 99}  # observed server-enriched readback only
TRACE_ENUMS = {'milestone': {'M11'}, 'profile_id': {'papers-m11-v1'}, 'stage': set(checker.STAGES),
    'operation': OPERATIONS | {'evidence_review'},
    'status': checker.STATUSES | {'succeeded', 'skipped', 'pending', 'ready', 'stale', 'unavailable', 'truncated', 'not_assessed'},
    'cost_status': {'partial', 'unknown'}, 'answer_status': {'pending', 'supported', 'partial', 'insufficient'},
    'terminal_status': checker.TERMINAL, 'graph_status': {'pending', 'ready', 'stale', 'unavailable', 'truncated', 'not_assessed'},
    'model': {'gpt-5.4-mini-2026-03-17', 'text-embedding-3-small', 'bge-reranker-v2-m3'}, 'checker_version': {'m08-v4'}}


def _trace_metadata(metadata, run_id):
    allowed = TRACE_ID_FIELDS | TRACE_HASH_FIELDS | TRACE_COUNT_CAPS.keys() | TRACE_SERVICE_COUNTS.keys() | TRACE_BOOLS | TRACE_COSTS | TRACE_ENUMS.keys() | {'candidate_ids', 'evidence_ids', 'candidate_ranks', 'dense_ranks', 'lexical_ranks'}
    assert isinstance(metadata, dict) and set(metadata) <= allowed
    assert metadata.get('milestone') == 'M11' and metadata.get('run_id') == run_id and metadata.get('diagnostics_redacted') is True
    for key, value in metadata.items():
        if value is None:
            assert key in TRACE_ID_FIELDS - {'run_id'} or key == 'projection_revision'
        elif key in TRACE_ID_FIELDS: checker.identity(value)
        elif key in TRACE_HASH_FIELDS: checker.fingerprint(value)
        elif key in TRACE_COUNT_CAPS: checker.number(value, TRACE_COUNT_CAPS[key], integer=True)
        elif key in TRACE_SERVICE_COUNTS: checker.number(value, TRACE_SERVICE_COUNTS[key], integer=True)
        elif key in TRACE_BOOLS: assert type(value) is bool
        elif key in TRACE_COSTS: checker.number(value, 5)
        elif key in TRACE_ENUMS: assert isinstance(value, str) and value in TRACE_ENUMS[key]
        elif key in ('candidate_ids', 'evidence_ids'): checker.distinct(value, 80 if key == 'candidate_ids' else 8)
        else:
            assert isinstance(value, list) and len(value) <= 80
            assert all(item is None or type(item) is int and 1 <= item <= 80 for item in value)


def _trace_timestamp(value):
    """REST service UTC times, including the SDK's explicit naive-UTC case.

    LangSmith Run.__init__ assigns UTC to naive service start/end timestamps.
    This rule is trace-service-only; workflow/RunView timestamps stay strict.
    """
    assert isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|\+00:00)?', value)
    normalized = value if value.endswith(('Z', '+00:00')) else value + '+00:00'
    return checker.timestamp(normalized)


def _trace_service_fields(row):
    """Explicit installed LangSmith Run fields; no arbitrary content passthrough."""
    base = set('id name start_time run_type end_time extra error serialized events inputs outputs reference_example_id parent_run_id tags attachments s3_urls trace_id'.split())
    service = set('session_id child_run_ids child_runs feedback_stats app_path manifest_id status prompt_tokens completion_tokens total_tokens prompt_token_details completion_token_details first_token_time total_cost prompt_cost completion_cost prompt_cost_details completion_cost_details parent_run_ids dotted_order in_dataset inputs_preview outputs_preview execution_order manifest_s3_id inputs_s3_urls outputs_s3_urls trace_min_start_time trace_max_start_time direct_child_run_ids price_model_id messages last_queued_at share_token trace_tier trace_first_received_at ttl_seconds trace_upgrade reference_dataset_id thread_id'.split())
    assert isinstance(row, dict) and set(row) <= base | service
    for key in ('inputs', 'outputs', 'serialized', 'attachments', 's3_urls', 'feedback_stats'):
        assert row.get(key) is None or row[key] == {}
    for key in ('tags', 'events', 'child_runs'):
        assert row.get(key) is None or row[key] == []
    for key in ('inputs_preview', 'outputs_preview', 'messages', 'inputs_s3_urls', 'outputs_s3_urls'):
        value = row.get(key)
        assert value is None or type(value) is str and value in ('', '{}') or type(value) in (list, dict) and not value
    assert row.get('share_token') is None  # private readback must remain unshared
    assert row.get('trace_tier') is None  # only the observed null service tier is supported
    if row.get('run_type') is not None: assert row['run_type'] in ('chain', 'tool', 'llm', 'retriever', 'embedding')
    if row.get('error') is not None: assert row['error'] in checker.ERRORS
    for key in ('session_id', 'reference_example_id', 'manifest_id', 'manifest_s3_id', 'price_model_id', 'reference_dataset_id', 'thread_id'):
        if row.get(key) is not None: checker.identity(row[key])
    for key in ('child_run_ids', 'parent_run_ids', 'direct_child_run_ids'):
        if row.get(key) is not None: checker.distinct(row[key], 100)
    if row.get('status') is not None: assert row['status'] in checker.STATUSES | {'success', 'error', 'pending'}
    if row.get('in_dataset') is not None: assert type(row['in_dataset']) is bool
    if row.get('trace_upgrade') is not None: assert type(row['trace_upgrade']) is bool
    if row.get('execution_order') is not None:
        checker.number(row['execution_order'], 2147483647, integer=True)
        assert row['execution_order'] >= 1
    if row.get('ttl_seconds') is not None: checker.number(row['ttl_seconds'], 2147483647, integer=True)
    for key in ('first_token_time', 'trace_min_start_time', 'trace_max_start_time', 'trace_first_received_at', 'last_queued_at'):
        if row.get(key) is not None: _trace_timestamp(row[key])
    if row.get('trace_min_start_time') is not None and row.get('trace_max_start_time') is not None:
        assert _trace_timestamp(row['trace_min_start_time']) <= _trace_timestamp(row['trace_max_start_time'])
    for key in ('prompt_tokens', 'completion_tokens', 'total_tokens'):
        if row.get(key) is not None: checker.number(row[key], 1000000, integer=True)
    detail_keys = {'cache_read', 'cache_creation', 'cache_write', 'audio', 'image', 'reasoning', 'text', 'input', 'output'}
    for key in ('prompt_token_details', 'completion_token_details', 'prompt_cost_details', 'completion_cost_details'):
        value = row.get(key)
        if value is None: continue
        assert isinstance(value, dict) and set(value) <= detail_keys
        for amount in value.values(): _trace_service_amount(amount, integer='token' in key)
    for key in ('total_cost', 'prompt_cost', 'completion_cost'):
        if row.get(key) is not None: _trace_service_amount(row[key])
    if row.get('app_path') is not None:
        from urllib.parse import urlsplit, parse_qs
        uuid_pattern = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
        parts = urlsplit(row['app_path'])
        assert not parts.scheme and not parts.netloc and not parts.fragment
        assert re.fullmatch(r'(?:/o/' + uuid_pattern + r')?/projects/p/' + uuid_pattern + r'/r/' + re.escape(row['id']), parts.path)
        if parts.query:
            query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
            assert set(query) == {'trace_id', 'start_time'} and all(len(values) == 1 for values in query.values())
            checker.identity(query['trace_id'][0])
            assert query['trace_id'][0] == row['trace_id']
            assert _trace_timestamp(query['start_time'][0]) == _trace_timestamp(row['start_time'])
    if row.get('dotted_order'):
        for part in row['dotted_order'].split('.'):
            assert re.fullmatch(r'\d{8}T\d{6,15}Z[0-9a-f-]{36}', part)
            checker.identity(part[-36:])


def _trace_service_amount(value, *, integer=False):
    # LangSmith JSON decimal costs may be strings, never arbitrary prose.
    if isinstance(value, str):
        assert not integer and re.fullmatch(r'\d+(?:\.\d+)?', value)
        value = float(value)
    checker.number(value, 1000000, integer=integer)


def verify_trace_rows(rows, *, trace_id, run_id, forbidden, expected_nodes=None):
    """Independent bounded private readback; inspect every nested returned field."""
    checker.identity(trace_id); checker.identity(run_id)
    assert isinstance(rows, list) and 1 <= len(rows) <= 100
    checker.bounded_json(rows, 2000000)
    encoded = json.dumps(rows, allow_nan=False)
    assert all(value not in encoded for value in forbidden if isinstance(value, str) and value)
    indexed = {str(row['id']): row for row in rows}
    assert len(indexed) == len(rows) and trace_id in indexed
    if expected_nodes is not None:
        assert set(indexed) == set(expected_nodes)
        for identity, expected in expected_nodes.items():
            checker.identity(identity)
            assert indexed[identity]['name'] == expected['name']
            assert indexed[identity].get('parent_run_id') == expected['parent_run_id']
    root = indexed[trace_id]
    assert root['name'] == 'evidence_review' and root.get('parent_run_id') is None
    for row in rows:
        _trace_service_fields(row)
        identity = str(row['id']); checker.identity(identity)
        assert str(row['trace_id']) == trace_id
        if identity != trace_id: assert row['name'] in set(checker.STAGES) | OPERATIONS
        started, ended = _trace_timestamp(row['start_time']), _trace_timestamp(row['end_time'])
        assert ended >= started
        depth = 0
        if identity != trace_id:
            parent = str(row.get('parent_run_id')); assert parent in indexed and parent != identity
            seen = {identity}
            depth = 1
            while parent != trace_id:
                assert parent not in seen
                seen.add(parent); parent = str(indexed[parent].get('parent_run_id')); assert parent in indexed
                depth += 1
        extra = row.get('extra', {})
        assert isinstance(extra, dict) and set(extra) <= {'metadata'}
        metadata = extra.get('metadata', {})
        _trace_metadata(metadata, run_id)
        assert type(metadata.get('ls_run_depth')) is int and metadata['ls_run_depth'] == depth
    names = {row['name'] for row in rows if str(row['id']) != trace_id}
    assert {'retrieve_dense', 'retrieve_lexical', 'extract_evidence', 'draft_answer', 'verify_citations', 'finalize'} <= names
    dense = next(row for row in rows if row['name'] == 'retrieve_dense')
    lexical = next(row for row in rows if row['name'] == 'retrieve_lexical')
    assert max(_trace_timestamp(dense['start_time']), _trace_timestamp(lexical['start_time'])) < min(_trace_timestamp(dense['end_time']), _trace_timestamp(lexical['end_time']))
    return {'scope': 'private_trace_readback', 'trace_id': trace_id, 'children': len(rows) - 1,
            'empty_payloads': True, 'sentinels_absent': True, 'parallel_branch_timing': True,
            'expected_nodes_verified': len(expected_nodes) if expected_nodes is not None else None}


def verify_terminal_events(events, run):
    """Final source-case replay; the library's prefix mode remains separate."""
    checker.verify_run(run)
    assert run['status'] in ('completed', 'degraded')
    assert isinstance(events, list) and len(events) == run['progress']['last_event_seq'] > 0
    assert all(event['run_id'] == run['run_id'] for event in events)
    checker.verify_stage_order(events)
    terminal = [event for event in events if event['type'] in ('completed', 'failed', 'cancelled')]
    assert len(terminal) == 1 and terminal[0] is events[-1]
    assert events[-1]['type'] == 'completed' and events[-1]['status'] == run['status']
    completed = {event['stage']: event for event in events if event['type'] == 'stage_completed'}
    assert set(completed) == set(run['progress']['completed_stages'])
    required = {'validate_scope', 'normalize_query', 'prepare_retrieval', 'retrieve_dense', 'retrieve_lexical',
                'fuse', 'rerank', 'select_context', 'bind_draft', 'extract_evidence', 'reconcile_evidence',
                'draft_answer', 'verify_citations', 'finalize'}
    assert required <= completed.keys()
    assert all(completed[stage]['stage_status'] == 'succeeded' for stage in required)
    assert 'check_overlap' in completed
    overlap = completed['check_overlap']
    assert overlap['stage_status'] == 'succeeded' or overlap['stage_status'] == 'skipped' and overlap['code'] == 'GRAPH_NOT_ASSESSABLE'
    for stage in ('repair', 'recheck'):
        assert stage in completed
        result = completed[stage]
        assert result['stage_status'] == 'succeeded' or result['stage_status'] == 'skipped' and result['code'] in ('REPAIR_NOT_NEEDED', 'REPAIR_BUDGET_UNAVAILABLE', 'NO_SUPPORTED_CLAIMS')
    return {'scope': 'terminal_stage_replay', 'run_id': run['run_id'], 'events': len(events), 'terminal_status': run['status']}


@contextmanager
def _aggregate_deadline(seconds, active_deadline=None):
    """One main-thread POSIX wall-clock bound, including a blocked sync read.

    HTTPX's read timeout alone restarts for every chunk. The timer is armed to
    the remaining aggregate monotonic allowance, never a new attempt budget.
    This CLI owns no other alarm and fails closed in an unsupported context.
    """
    assert threading.current_thread() is threading.main_thread()
    end = time.monotonic() + seconds
    if active_deadline is not None: end = min(end, active_deadline)
    remaining = end - time.monotonic()
    assert remaining > 0
    assert signal.getitimer(signal.ITIMER_REAL) == (0., 0.)
    previous = signal.getsignal(signal.SIGALRM)
    def expired(_signum, _frame): raise HarnessFailure('Bounded HTTP operation exceeded its aggregate deadline')
    signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, remaining)
    try:
        yield end
        _remaining(end)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _remaining(end):
    remaining = end - time.monotonic()
    assert remaining > 0, 'Aggregate HTTP deadline exhausted'
    return remaining


def _bounded_chunks(response, end, maximum):
    assert response.headers.get('Content-Encoding', 'identity').lower() == 'identity'
    length = response.headers.get('Content-Length')
    if length is not None: assert length.isascii() and length.isdecimal() and int(length) <= maximum
    total = 0
    iterator = response.iter_raw()
    while True:
        # A blocking network read also receives only the remaining wall-clock
        # allowance through SIGALRM, even if HTTP core cached its read timeout.
        signal.setitimer(signal.ITIMER_REAL, _remaining(end))
        try: chunk = next(iterator)
        except StopIteration: break
        _remaining(end)
        assert isinstance(chunk, bytes)
        total += len(chunk)
        assert total <= maximum, 'HTTP response exceeded its byte cap'
        yield chunk
    _remaining(end)
    if length is not None: assert total == int(length)


READBACK_URL = 'https://api.smith.langchain.com/runs/query'
# Installed SDK default selection plus explicit serialized-content inspection.
# REST retains raw s3_urls instead of SDK attachment normalization.
READBACK_SELECT = 'app_path completion_cost completion_tokens dotted_order end_time error events extra feedback_stats first_token_time id inputs name outputs parent_run_id parent_run_ids prompt_cost prompt_tokens reference_example_id run_type s3_urls serialized session_id start_time status tags total_cost total_tokens trace_id'.split()


def _readback_cursor(value):
    assert isinstance(value, str) and 1 <= len(value) <= 2048 and value.isascii()
    assert all(32 <= ord(character) < 127 for character in value)


def readback_client(*, transport=None):
    """Independent REST transport: no SDK/Requests/PYO3/proxy route exists."""
    import httpx
    class FixedReadbackTransport(httpx.BaseTransport):
        def __init__(self):
            self.inner = transport if transport is not None else httpx.HTTPTransport(trust_env=False, retries=0)
        def handle_request(self, request):
            assert request.method == 'POST' and str(request.url) == READBACK_URL
            body = json.loads(request.content)
            assert isinstance(body, dict) and {'trace', 'select', 'limit'} <= set(body) <= {'trace', 'select', 'limit', 'cursor'}
            checker.identity(body['trace'])
            assert body['select'] == READBACK_SELECT
            assert type(body['limit']) is int and 1 <= body['limit'] <= 100
            if 'cursor' in body: _readback_cursor(body['cursor'])
            assert request.headers.get('Accept-Encoding') == 'identity'
            response = self.inner.handle_request(request)
            if 300 <= response.status_code < 400:
                # Reject before the HTTP client's redirect machinery can create
                # a next request or attempt a hidden redirect-body read.
                response.close()
                raise AssertionError('Private trace redirect refused')
            return response
        def close(self): self.inner.close()
    return httpx.Client(transport=FixedReadbackTransport(), trust_env=False, follow_redirects=False,
                        headers={'Accept-Encoding': 'identity'}, timeout=20)


def read_private_trace(trace_id, api_key, *, transport=None, artifact=None):
    """Official SDK REST query schema, bounded across the whole collection.

    At most two pages, 101 rows and 2 MB total are read within one 20-second
    aggregate deadline. There are no retries. Current or cached PYO3 SDK flags
    cannot alter this independent transport because no SDK is constructed.
    """
    import httpx
    checker.identity(trace_id)
    assert isinstance(api_key, str) and api_key
    rows, pages, seen_ids, cursors = [], [], set(), set()
    private = {'schema_version': 'm11-private-trace-pages-v1', 'trace_id': trace_id, 'status': 'reading', 'pages': pages}
    remaining_bytes, cursor = 2000000, None
    try:
        with _aggregate_deadline(20) as end:
            with readback_client(transport=transport) as client:
                for page_index in range(2):
                    body = {'trace': trace_id, 'select': READBACK_SELECT, 'limit': min(100, 101 - len(rows))}
                    assert body['limit'] > 0 and remaining_bytes > 0
                    if cursor is not None: body['cursor'] = cursor
                    remaining = _remaining(end)
                    with client.stream('POST', READBACK_URL, json=body, headers={'x-api-key': api_key},
                                       timeout=httpx.Timeout(remaining, connect=min(3, remaining), read=min(20, remaining), write=min(3, remaining), pool=min(3, remaining))) as response:
                        assert response.status_code == 200, 'Private trace readback failed'
                        raw = bytearray()
                        for chunk in _bounded_chunks(response, end, remaining_bytes): raw.extend(chunk)
                    remaining_bytes -= len(raw)
                    page = json.loads(raw)
                    pages.append(page)
                    if artifact is not None: save_private(artifact, private)
                    assert isinstance(page, dict) and {'runs'} <= set(page) <= {'runs', 'cursors', 'search_cursors', 'parsed_query'}
                    assert page.get('search_cursors') is None and page.get('parsed_query') is None
                    page_rows = page['runs']
                    assert isinstance(page_rows, list) and len(rows) + len(page_rows) <= 101
                    for row in page_rows:
                        assert isinstance(row, dict)
                        checker.identity(row['id']); checker.identity(row['trace_id'])
                        assert row['trace_id'] == trace_id and row['id'] not in seen_ids
                        seen_ids.add(row['id']); rows.append(row)
                    next_cursors = page.get('cursors') or {}
                    assert isinstance(next_cursors, dict) and set(next_cursors) <= {'next', 'prev'}
                    for value in next_cursors.values():
                        if value is not None: _readback_cursor(value)
                    cursor = next_cursors.get('next')
                    _remaining(end)
                    if cursor is None:
                        private['status'] = 'complete'
                        if artifact is not None: save_private(artifact, private)
                        return rows
                    assert page_rows and cursor not in cursors and page_index == 0 and len(rows) < 101
                    cursors.add(cursor)
        raise AssertionError('Private trace collection incomplete')
    except BaseException:
        private['status'] = 'failed'
        if artifact is not None: save_private(artifact, private)
        raise


def trace_expected_nodes(run, attempts, calls):
    """Derive complete child identities from scoped durable metadata only.

    UUID5 is the documented trace child identity scheme, not a claimed stage
    row UUID. No production trace projector or validator is imported.
    """
    root = run['trace']['id']; checker.identity(root); checker.identity(run['run_id'])
    assert isinstance(attempts, list) and len(attempts) <= 17
    assert isinstance(calls, list) and len(calls) <= 8
    expected = {root: {'name': 'evidence_review', 'parent_run_id': None}}
    stages = {}
    for attempt in attempts:
        stage, revision = attempt['stage'], attempt['revision']
        assert stage in checker.STAGES and stage not in stages
        assert type(revision) is int and revision == (2 if stage in ('repair', 'recheck') else 1)
        assert attempt['stage_status'] in ('succeeded', 'skipped')
        child = str(uuid5(UUID(root), f'{stage}:{revision}'))
        stages[stage] = child
        expected[child] = {'name': stage, 'parent_run_id': root}
    assert set(stages) == set(run['progress']['completed_stages'])
    parents = {'embedding': 'retrieve_dense', 'dense_query': 'retrieve_dense', 'rerank': 'rerank',
               'extract': 'extract_evidence', 'draft': 'draft_answer', 'support': 'verify_citations', 'repair': 'repair', 'recheck': 'recheck'}
    operations = set()
    for call in calls:
        operation, revision = call['operation'], call['revision']
        assert operation in CALL_CAPS and operation not in operations
        assert type(revision) is int and revision == CALL_CAPS[operation][0] and call['state'] == 'received'
        operations.add(operation)
        assert parents[operation] in stages
        expected[str(uuid5(UUID(root), f'call:{operation}:{revision}'))] = {'name': operation, 'parent_run_id': stages[parents[operation]]}
    assert run['usage']['generation_calls'] == len(operations & {'extract', 'draft', 'support', 'repair', 'recheck'})
    assert run['usage']['embedding_calls'] == int('embedding' in operations)
    assert run['usage']['rerank_calls'] == int('rerank' in operations)
    assert run['usage']['repair_count'] == int('repair' in operations)
    return expected


class Harness:
    def __init__(self, adapter, output, report):
        self.adapter, self.output, self.report = adapter, Path(output), report
        self.active_worker = None

    def persist(self, phase):
        self.report['checking_phase'] = phase
        save_private(self.output, self.report)

    def create_case(self, name):
        case = self.report['cases'][name]
        assert case['phase'] == 'prepared' and case['run_id'] is None
        case['phase'] = 'create_submitted'; self.persist(name + ':create_submitted')
        admission = self.adapter.create(case['payload'], case['create_key'])
        verify_admission(admission)
        case.update(run_id=admission['run_id'], admission=admission, phase='admitted')
        self.persist(name + ':admitted')
        return case

    def source(self):
        case = self.create_case('source_grounded'); run_id = case['run_id']
        case['phase'] = 'barrier_worker_submitted'; self.persist('source_grounded:barrier_worker_submitted')
        self.active_worker = self.adapter.start_worker(run_id, pause=True)
        barrier = self.adapter.wait_barrier(self.active_worker, run_id)
        verify_barrier(barrier, run_id)
        before = self.adapter.capture(run_id)
        assert before['checkpoint_id'] == barrier['checkpoint_id']
        assert {'retrieve_dense', 'retrieve_lexical', 'fuse'} <= {stage['stage'] for stage in before['stages']}
        assert not any(call['operation'] in {'rerank', 'extract', 'draft', 'support', 'repair', 'recheck'} for call in before['calls'])
        checker.verify_recovery(before, before)
        search_before = self.adapter.search(before['run']['search_id'])
        frozen_scope = self.adapter.retrieval_scope(run_id)
        case['retrieval_verification'] = verify_retrieval(search_before, frozen_scope, before['run'])
        assert search_before['filters'] == case['payload']['filters']
        case['retrieval_before_termination'] = search_before
        case['frozen_retrieval_scope'] = frozen_scope
        case.update(barrier=barrier, before_termination=before, phase='kill_submitted')
        self.persist('source_grounded:kill_submitted')
        case['killed_worker'] = self.adapter.kill_worker(self.active_worker)
        assert case['killed_worker']['returncode'] < 0
        self.active_worker = None
        case['phase'] = 'recover_submitted'; self.persist('source_grounded:recover_submitted')
        case['recover_command'] = self.adapter.recover(run_id)
        recovered = self.adapter.capture(run_id)
        checker.verify_recovery(before, recovered)
        assert before['calls'] == recovered['calls'] and before['stages'] == recovered['stages']
        assert recovered['run']['status'] == 'interrupted' and recovered['run']['resume_allowed']
        assert recovered['run']['remaining_ms'] > 20000
        case.update(after_recovery=recovered, phase='resume_submitted')
        self.persist('source_grounded:resume_submitted')
        resumed = self.adapter.resume(run_id, case['resume_key'])
        assert resumed['run']['run_id'] == run_id and resumed['run']['status'] == 'queued' and resumed['reused'] is False
        checker.verify_run(resumed['run'])
        case['resume_response'] = resumed
        case['phase'] = 'resumed_worker_submitted'; self.persist('source_grounded:resumed_worker_submitted')
        case['worker_command'] = self.adapter.worker_once(run_id, recovered['run']['deadline_at'])
        final = self.adapter.capture(run_id)
        case['final_audit'] = final
        self.source_readback(case)

    def source_readback(self, case):
        """Revalidate only an already terminal source; no remote mutation/worker.

        A controlled caller must copy/hash the failed report separately before
        using this method. It never admits, restarts, recovers or resumes work.
        Existing CLI reports remain inspection-only; no retry mode is added.
        """
        assert case is self.report['cases']['source_grounded'] and self.active_worker is None
        run_id = case['run_id']; checker.identity(run_id)
        before, saved_final = case['before_termination'], case['final_audit']
        assert before['run']['run_id'] == saved_final['run']['run_id'] == run_id
        assert saved_final['run']['status'] in ('completed', 'degraded')
        checker.verify_recovery(before, saved_final)
        final = self.adapter.capture(run_id)
        assert final['run']['run_id'] == run_id and final['run']['status'] == saved_final['run']['status']
        checker.verify_recovery(saved_final, final)
        for field in ('stages', 'calls', 'budget', 'evidence_ids', 'citation_ids'):
            assert final[field] == saved_final[field]
        for field in ('created_at', 'finished_at', 'answer_status', 'search_id', 'context_id', 'draft_id', 'assessment_id'):
            assert final['run'][field] == saved_final['run'][field]
        case['source_readback_audit'] = final
        search_before, frozen_scope = case['retrieval_before_termination'], case['frozen_retrieval_scope']
        case['recovery_verification'] = checker.verify_recovery(before, final)
        search_after = self.adapter.search(final['run']['search_id'])
        verify_retrieval(search_after, frozen_scope, final['run'])
        for field in ('id', 'snapshot_id', 'query_hash', 'filters', 'parameters', 'branches', 'results'):
            assert search_after[field] == search_before[field]
        case['retrieval_after_resume'] = search_after
        assert final['run']['status'] in ('completed', 'degraded') and not final['run']['usage']['uncertain']
        received = {call['operation'] for call in final['calls'] if call['state'] == 'received' and call['submission_count'] == 1}
        assert {'extract', 'draft', 'support'} <= received
        ownership = self.adapter.owned_draft(run_id)
        assert ownership and ownership['workflow_run_id'] == run_id and ownership['id'] == final['run']['draft_id']
        assert checker.timestamp(ownership['created_at']) >= checker.timestamp(final['run']['created_at'])
        evidence = self.adapter.evidence(run_id)
        context, details = self.adapter.sources(final['run']['context_id'])
        source_pins = self.adapter.source_pins(run_id)
        case['source_verification'] = checker.verify_evidence(final['run'], evidence, context=context, details=details, source_pins=source_pins)
        assert case['source_verification']['scope'] == 'source_bindings' and case['source_verification']['supported_claims'] >= 1
        overlap = self.adapter.overlap(run_id)
        case['overlap_verification'] = checker.verify_overlap(final['run'], overlap, assessment=evidence['assessment'])
        events = self.adapter.events(run_id, run=final['run'])
        case['stage_verification'] = verify_terminal_events(events, final['run'])
        case.update(ownership=ownership, actual_evidence=evidence, actual_context=context, actual_source_pins=source_pins,
                    actual_source_details=details, actual_overlap=overlap, actual_events=events)
        case['cache_attribution'] = self.adapter.cache_attribution(run_id)
        self.persist('source_grounded:private_trace_readback')
        case['trace_verification'] = self.adapter.trace(final['run'], evidence, context, details, overlap)
        case['phase'] = 'verified'; self.persist('source_grounded:verified')

    def cancel(self):
        case = self.create_case('queued_cancel'); run_id = case['run_id']
        before = self.adapter.capture(run_id, require_checkpoint=False)
        assert before['run']['status'] == 'queued' and before['run']['execution_started_at'] is None and not before['calls']
        case['before_cancel'] = before; case['phase'] = 'cancel_submitted'; self.persist('queued_cancel:cancel_submitted')
        result = self.adapter.cancel(run_id)
        assert result['run']['status'] == 'cancelled' and result['run']['run_id'] == run_id and result['cancel_requested'] is True
        case['cancel_response'] = result
        # A targeted dispatcher attempt must respect the persisted terminal run.
        case['worker_command'] = self.adapter.worker_once(run_id, None)
        after = self.adapter.capture(run_id, require_checkpoint=False)
        assert after['run']['status'] == 'cancelled' and after['run']['cancel_requested_at'] and not after['calls']
        assert after['run']['usage']['generation_calls'] == after['run']['usage']['embedding_calls'] == after['run']['usage']['rerank_calls'] == 0
        assert after['budget']['reserved_usd'] == 0 and after['budget']['settled_usd'] == 0
        case.update(after_cancel=after, phase='verified'); self.persist('queued_cancel:verified')

    def empty(self):
        case = self.create_case('empty_scope'); run_id = case['run_id']
        assert self.adapter.scope_count(run_id) == 0
        case['phase'] = 'empty_worker_submitted'; self.persist('empty_scope:empty_worker_submitted')
        case['worker_command'] = self.adapter.worker_once(run_id, None)
        final = self.adapter.capture(run_id)
        assert final['run']['status'] == 'insufficient' and not final['calls']
        assert all(final['run']['usage'][field] == 0 for field in ('generation_calls', 'embedding_calls', 'rerank_calls', 'graph_queries'))
        evidence, overlap = self.adapter.evidence(run_id), self.adapter.overlap(run_id)
        checker.verify_evidence(final['run'], evidence)
        checker.verify_overlap(final['run'], overlap)
        assert evidence['availability'] == 'empty' and overlap['coverage'] == 'not_assessable'
        case.update(final_audit=final, actual_evidence=evidence, actual_overlap=overlap, phase='verified')
        self.persist('empty_scope:verified')

    def execute(self):
        try:
            self.report['status'] = 'running'; self.persist('preflight')
            self.report['preflight'] = self.adapter.preflight(self.report['snapshot_id'])
            self.source(); self.cancel(); self.empty()
            assert all(case['phase'] == 'verified' for case in self.report['cases'].values())
            self.report.update(status='passed', finished_at=now()); self.persist('verified')
            return self.report
        except BaseException as failure:
            self.report.update(status='failed', failed_phase=self.report.get('checking_phase'), finished_at=now(),
                               safe_error='Required M11 acceptance did not complete. Preserve IDs and inspect before any new paid attempt.')
            try:
                if self.active_worker is not None:
                    self.report['cleanup_worker'] = self.adapter.cleanup_worker(self.active_worker)
            finally:
                save_private(self.output, self.report)
            if isinstance(failure, (KeyboardInterrupt, SystemExit)): raise
            raise HarnessFailure(self.report['safe_error']) from None


class ActualLocal:
    """Real adapters, constructed only by the explicitly opted-in CLI."""
    def __init__(self, output):
        sys.path.insert(0, str(ROOT / 'services/api'))
        from app.config import Settings
        import httpx
        self.settings = Settings()
        self.output = Path(output)
        self.http = httpx.Client(base_url=BASE, headers={'Origin': BASE, 'Accept-Encoding': 'identity'}, trust_env=False,
                                 timeout=httpx.Timeout(12, connect=3), follow_redirects=False)

    def request(self, method, path, *, body=None, key=None):
        import httpx
        assert re.fullmatch(r'/api/(?:runs(?:/[0-9a-f-]{36}(?:/(?:resume|cancel|evidence|overlap))?)?|hybrid/(?:snapshots|searches)/[0-9a-f-]{36}|contexts/[0-9a-f-]{36}|chunks/[0-9a-f-]{36})', path)
        assert method in ('GET', 'POST')
        if method == 'POST': assert path == '/api/runs' or path.endswith(('/resume', '/cancel'))
        if path.endswith(('/resume', '/cancel')): assert body is None
        headers = {'Accept-Encoding': 'identity', **({'Idempotency-Key': key} if key else {})}
        maximum = 6100000 if path.endswith('/overlap') else 2000000 if path.endswith('/evidence') or not path.startswith('/api/runs') else 65536
        with _aggregate_deadline(12, getattr(self, 'active_http_deadline', None)) as end:
            remaining = _remaining(end)
            kwargs = {'headers': headers, 'timeout': httpx.Timeout(remaining, connect=min(3, remaining), read=min(12, remaining), write=min(3, remaining), pool=min(3, remaining))}
            if body is not None: kwargs['json'] = body
            with self.http.stream(method, path, **kwargs) as response:
                assert response.status_code in ((200, 202) if method == 'POST' else (200,)), 'Required same-origin HTTP operation failed'
                raw = bytearray()
                for chunk in _bounded_chunks(response, end, maximum): raw.extend(chunk)
                return json.loads(raw)

    def preflight(self, snapshot):
        assert self.settings.openai_api_key and self.settings.pinecone_api_key
        assert self.settings.langsmith_enabled and self.settings.langsmith_api_key
        assert (ROOT / 'services/api/app/workflows/worker.py').is_file(), 'Worker CLI is not implemented'
        value = self.request('GET', '/api/hybrid/snapshots/' + snapshot)
        assert value['id'] == snapshot and value['status'] == 'ready'
        return {'snapshot_id': snapshot, 'hybrid_ready': True, 'providers_configured': True,
                'trace_readback_required': True, 'worker_interface': 'app.workflows.worker',
                'origin': BASE, 'price_cap_usd_per_run': .25, 'workspace_day_cap_usd': 5}

    def create(self, payload, key): return self.request('POST', '/api/runs', body=payload, key=key)
    def get_run(self, run_id):
        value = self.request('GET', '/api/runs/' + run_id)
        if value.get('deadline_at') and value.get('status') not in checker.TERMINAL:
            remaining = (checker.timestamp(value['deadline_at']) - datetime.now(timezone.utc)).total_seconds()
            end = time.monotonic() + remaining
            previous = getattr(self, 'active_http_deadline', None)
            self.active_http_deadline = min(previous, end) if previous is not None else end
        else: self.active_http_deadline = None
        return value
    def resume(self, run_id, key): return self.request('POST', f'/api/runs/{run_id}/resume', key=key)
    def cancel(self, run_id): return self.request('POST', f'/api/runs/{run_id}/cancel')
    def evidence(self, run_id): return self.request('GET', f'/api/runs/{run_id}/evidence')
    def overlap(self, run_id): return self.request('GET', f'/api/runs/{run_id}/overlap')
    def search(self, search_id): return self.request('GET', f'/api/hybrid/searches/{search_id}')

    def connection(self):
        import psycopg
        from psycopg.rows import dict_row
        return psycopg.connect(self.settings.database_url.get_secret_value(), row_factory=dict_row, connect_timeout=2,
                               options='-c statement_timeout=3000 -c lock_timeout=1000 -c default_transaction_read_only=on')

    def find_admitted(self, key):
        checker.identity(key)
        with self.connection() as connection:
            row = connection.execute('SELECT run_id FROM review_run_keys WHERE workspace_id=%s AND key=%s',
                                     (self.settings.workspace_id, key)).fetchone()
        return str(row['run_id']) if row else None

    def scope_count(self, run_id):
        with self.connection() as connection:
            row = connection.execute("SELECT jsonb_array_length(scope->'eligible_chunk_ids') AS n FROM review_runs WHERE workspace_id=%s AND id=%s",
                                     (self.settings.workspace_id, run_id)).fetchone()
        assert row and type(row['n']) is int
        return row['n']

    def owned_draft(self, run_id):
        with self.connection() as connection:
            rows = connection.execute('SELECT id,workflow_run_id,created_at FROM evidence_drafts WHERE workspace_id=%s AND workflow_run_id=%s LIMIT 2',
                                      (self.settings.workspace_id, run_id)).fetchall()
        assert len(rows) <= 1
        if not rows: return None
        row = rows[0]
        created = row['created_at']
        assert isinstance(created, datetime) and created.tzinfo is not None and created.utcoffset() is not None
        result = {'id': str(row['id']), 'workflow_run_id': str(row['workflow_run_id']),
                  'created_at': created.astimezone(timezone.utc).isoformat()}
        checker.identity(result['id']); checker.identity(result['workflow_run_id'])
        return result

    def source_pins(self, run_id):
        """Opaque source identities frozen at admission, never candidate claims."""
        checker.identity(run_id)
        with self.connection() as connection:
            row = connection.execute('SELECT r.corpus_snapshot_id,r.scope,h.dense_snapshot_id '
                'FROM review_runs r JOIN hybrid_snapshots h ON h.workspace_id=r.workspace_id AND h.id=r.corpus_snapshot_id '
                'WHERE r.workspace_id=%s AND r.id=%s', (self.settings.workspace_id, run_id)).fetchone()
        assert row and isinstance(row['scope'], dict) and isinstance(row['scope'].get('parent'), dict)
        parent = row['scope']['parent']
        assert 'id' in parent and isinstance(parent.get('members'), list) and len(parent['members']) <= 100
        corpus_id, dense_id = str(row['corpus_snapshot_id']), str(row['dense_snapshot_id'])
        checker.identity(corpus_id); checker.identity(dense_id); checker.identity(parent['id'])
        assert parent['id'] == dense_id
        fields = ('document_id', 'version_id', 'metadata_revision_id', 'chunk_set_id')
        members = []
        for member in parent['members']:
            assert isinstance(member, dict) and set(fields) <= member.keys()
            projected = {key: member[key] for key in fields}
            for value in projected.values(): checker.identity(value)
            members.append(projected)
        checker.distinct([member['chunk_set_id'] for member in members], 100)
        return {'run_id': run_id, 'corpus_snapshot_id': corpus_id, 'dense_snapshot_id': dense_id, 'members': members}

    def retrieval_scope(self, run_id):
        with self.connection() as connection:
            run = connection.execute('SELECT scope FROM review_runs WHERE workspace_id=%s AND id=%s',
                                     (self.settings.workspace_id, run_id)).fetchone()
            rows = connection.execute("SELECT stage,payload,output_hash FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage IN ('prepare_retrieval','retrieve_dense','retrieve_lexical') AND revision=1",
                                      (self.settings.workspace_id, run_id)).fetchall()
        assert run and len(rows) == 3
        indexed = {}
        for row in rows:
            payload = row['payload']
            assert sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest() == row['output_hash']
            indexed[row['stage']] = payload
        scope = run['scope']
        assert sha256(json.dumps(scope['eligible_chunk_ids'], sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest() == scope['scope_hash']
        assert indexed['prepare_retrieval']['scope_hash'] == scope['scope_hash']
        return {'eligible_chunk_ids': scope['eligible_chunk_ids'], 'scope_hash': scope['scope_hash'],
                'branch_scope_hashes': {name: indexed['retrieve_' + name]['scope_hash'] for name in ('dense', 'lexical')}}

    def capture(self, run_id, *, require_checkpoint=True):
        checker.identity(run_id)
        run = self.get_run(run_id); checker.verify_run(run)
        from langgraph.checkpoint.postgres import PostgresSaver
        os.environ['LANGGRAPH_STRICT_MSGPACK'] = 'true'
        with self.connection() as connection:
            connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            row = connection.execute("""SELECT id,workspace_id,corpus_snapshot_id,registry_snapshot_id,registry_revision,
                configuration_hash,input->>'query_hash' AS query_hash,input->>'filter_hash' AS filter_hash
                FROM review_runs WHERE workspace_id=%s AND id=%s""", (self.settings.workspace_id, run_id)).fetchone()
            assert row and str(row['id']) == run_id
            for field, wire in [('corpus_snapshot_id', 'corpus_snapshot_id'), ('registry_snapshot_id', 'evidence_registry_snapshot_id'),
                                ('configuration_hash', 'configuration_hash'), ('query_hash', 'query_hash'), ('filter_hash', 'filter_hash')]:
                assert str(row[field]) == run[wire]
            assert row['registry_revision'] == run['registry_revision']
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
            drafts = connection.execute('SELECT id,result FROM evidence_drafts WHERE workspace_id=%s AND workflow_run_id=%s LIMIT 2',
                                        (self.settings.workspace_id, run_id)).fetchall()
        assert len(stages) <= 34 and len(journal) <= 9 and len(budgets) <= 9 and len(drafts) <= 1 and envelope
        for row in journal:
            verify_journal_payload(row)
        calls, budget = project_accounting(workspace_id=str(self.settings.workspace_id), run_id=run_id,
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
        if drafts:
            draft = drafts[0]['result']
            assert str(drafts[0]['id']) == run['draft_id']
            result['evidence_ids'] = [item['id'] for item in draft['evidence']]
            result['citation_ids'] = [item['id'] for item in draft['citations']]
        if checkpoint:
            result['checkpoint_id'] = checkpoint.checkpoint['id']
            channels = checkpoint.checkpoint['channel_values']
            result['checkpoint_state'] = project_checkpoint(channels, run=run, pending_writes=checkpoint.pending_writes or ())
            assert result['checkpoint_state']['workspace_id'] == str(self.settings.workspace_id)
            assert str(checkpoint.config['configurable']['thread_id']) == run_id
        elif require_checkpoint:
            raise HarnessFailure('Expected actual PostgreSQL checkpoint is absent')
        return result

    def private_log(self, suffix):
        path = self.output.with_name(self.output.name + suffix)
        assert not path.is_symlink()
        descriptor = os.open(path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        os.fchmod(descriptor, 0o600)
        return os.fdopen(descriptor, 'ab', buffering=0)

    def start_worker(self, run_id, *, pause=False):
        command = worker_command(run_id, pause=pause)
        with self.private_log('.worker-stderr.log') as stderr:
            process = subprocess.Popen(command, cwd=ROOT / 'services/api', stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=stderr, shell=False, start_new_session=True)
        return process

    def wait_barrier(self, process, run_id):
        deadline = time.monotonic() + 110
        buffer = b''
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                if process.poll() is not None: raise HarnessFailure('Worker ended before the durable fuse barrier')
                if not selector.select(timeout=min(.25, deadline - time.monotonic())): continue
                fragment = os.read(process.stdout.fileno(), 4096)
                assert fragment, 'Worker barrier stream ended early'
                buffer += fragment
                assert len(buffer) <= 8192
                while b'\n' in buffer:
                    line, buffer = buffer.split(b'\n', 1)
                    assert len(line) <= 4096
                    value = json.loads(line)
                    verify_barrier(value, run_id)
                    return value
        raise HarnessFailure('Worker did not reach its durable fuse barrier within the original bounded execution')

    def kill_worker(self, process):
        assert process.poll() is None, 'A naturally completed worker is not an interruption proof'
        assert os.getpgid(process.pid) == process.pid
        os.killpg(process.pid, signal.SIGKILL)
        output, _ = process.communicate(timeout=3)
        assert not output.strip() and process.returncode < 0
        return {'pid': process.pid, 'returncode': process.returncode, 'method': 'owned_isolated_process_group_kill', 'at': now()}

    def cleanup_worker(self, process):
        if process.poll() is None:
            assert os.getpgid(process.pid) == process.pid
            os.killpg(process.pid, signal.SIGKILL); process.communicate(timeout=3)
        return {'pid': process.pid, 'returncode': process.returncode, 'cleanup_only': True}

    def run_command(self, run_id, *, recover=False, deadline=None):
        command = worker_command(run_id, recover=recover)
        remaining = (checker.timestamp(deadline) - datetime.now(timezone.utc)).total_seconds() if deadline else (5 if recover else 125)
        assert remaining > 0
        with self.private_log('.worker-stdout.log') as stdout, self.private_log('.worker-stderr.log') as stderr:
            process = subprocess.Popen(command, cwd=ROOT / 'services/api', stdin=subprocess.DEVNULL,
                                       stdout=stdout, stderr=stderr, shell=False, start_new_session=True)
            try:
                process.wait(timeout=min(125, remaining + 5))
            except BaseException:
                self.cleanup_worker(process)
                raise
        assert process.returncode == 0, 'Required targeted worker command failed'
        return {'command': command, 'returncode': process.returncode}

    def recover(self, run_id): return self.run_command(run_id, recover=True)
    def worker_once(self, run_id, deadline):
        try: return self.run_command(run_id, deadline=deadline)
        finally: self.active_http_deadline = None  # terminal audit reads have their own bounded window

    def sources(self, context_id):
        context = self.request('GET', '/api/contexts/' + context_id)
        assert len(context['context_chunk_ids']) <= 8
        details = {identity: self.request('GET', '/api/chunks/' + identity) for identity in context['context_chunk_ids']}
        return context, details

    def cache_attribution(self, run_id):
        with self.connection() as connection:
            rows = connection.execute("SELECT stage,payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage IN ('prepare_retrieval','fuse','select_context') ORDER BY stage",
                                      (self.settings.workspace_id, run_id)).fetchall()
        return [{'stage': row['stage'], 'cached': row['payload'].get('cached'),
                 'attribution': 'Saved artifact provenance; cached retrieval/context is not a new generation call'} for row in rows]

    def events(self, run_id, *, run):
        import httpx
        assert run['run_id'] == run_id
        events, current, pending = [], {}, b''
        with _aggregate_deadline(60) as end:
            remaining = _remaining(end)
            with self.http.stream('GET', f'/api/runs/{run_id}/events?after=0',
                                  headers={'Last-Event-ID': '0', 'Origin': BASE, 'Accept-Encoding': 'identity'},
                                  timeout=httpx.Timeout(remaining, connect=min(3, remaining), read=min(12, remaining))) as response:
                assert response.status_code == 200 and response.headers.get('content-type', '').startswith('text/event-stream')
                for chunk in _bounded_chunks(response, end, 2200000):
                    for offset in range(0, len(chunk), 1024):
                        pending += chunk[offset:offset + 1024]
                        while b'\n' in pending:
                            raw_line, pending = pending.split(b'\n', 1)
                            assert len(raw_line) <= 4103
                            line = raw_line.removesuffix(b'\r').decode('utf-8')
                            if line == '':
                                if 'data' in current:
                                    event = json.loads(current['data'])
                                    checker.bounded_json(event, 4096)
                                    assert event['run_id'] == run_id
                                    assert current.get('id') == str(event['seq']) and current.get('event') == event['type']
                                    events.append(event); assert len(events) <= 500
                                current = {}
                            elif not line.startswith(':'):
                                field, separator, value = line.partition(':')
                                assert separator and field in ('id', 'event', 'data') and field not in current
                                current[field] = value.removeprefix(' ')
                        assert len(pending) <= 4103, 'SSE pending line exceeded its byte cap'
        assert not pending and not current and events
        verify_terminal_events(events, run)
        return events

    def trace(self, run, evidence, context, details, overlap):
        assert run['trace']['delivery_status'] == 'submitted'
        secret = self.settings.langsmith_api_key.get_secret_value()
        with self.connection() as connection:
            args = (self.settings.workspace_id, run['run_id'])
            attempts = connection.execute('SELECT stage,revision,stage_status FROM review_stage_attempts WHERE workspace_id=%s AND run_id=%s ORDER BY stage,revision LIMIT 18', args).fetchall()
            calls = connection.execute('SELECT operation,revision,state FROM review_call_journal WHERE workspace_id=%s AND run_id=%s ORDER BY operation,revision LIMIT 9', args).fetchall()
        expected_nodes = trace_expected_nodes(run, attempts, calls)
        rows = read_private_trace(run['trace']['id'], secret,
                                  artifact=self.output.with_name(self.output.name + '.private-trace-pages.json'))
        forbidden = ['M01_FAKE_SECRET_DO_NOT_SEND', 'FAKE_SECRET', 'HSD17B13', 'PNPLA3',
                     evidence['input']['question'], evidence['input']['normalized_question']]
        for key in (self.settings.openai_api_key, self.settings.pinecone_api_key, self.settings.langsmith_api_key):
            if key: forbidden.append(key.get_secret_value())
        forbidden.extend(claim['claim_text'] for claim in evidence['draft']['claims'])
        forbidden.extend(citation['quote'] for citation in evidence['draft']['citations'])
        forbidden.extend(span['context_text'] for detail in details.values() for span in detail['source_excerpts'])
        forbidden.extend(node['label'] for result in overlap['results'] for node in result['nodes'] if node.get('label'))
        # Keep the actual private readback available for root review without
        # printing it or creating a publicly shared trace.
        save_private(self.output.with_name(self.output.name + '.private-trace.json'), rows)
        proof = verify_trace_rows(rows, trace_id=run['trace']['id'], run_id=run['run_id'], forbidden=forbidden, expected_nodes=expected_nodes)
        return proof

    def close(self): self.http.close()


def validate_output(path):
    path = Path(path).absolute()
    private = ROOT / '.local'
    assert not path.is_symlink() and path.resolve().is_relative_to(private.resolve())
    assert path.suffix == '.json' and path.name not in ('.json',)
    result = subprocess.run(['git', 'check-ignore', '--quiet', '--', str(path)], cwd=ROOT, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3, shell=False)
    assert result.returncode == 0, 'Acceptance output must be a private ignored .local JSON path'
    return path


def main(argv=None):
    import argparse
    import fcntl
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--snapshot', type=UUID, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.live: parser.error('--live is required; no live check ran')
    adapter = None
    report, output, existing = None, None, False
    try:
        output = validate_output(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        lock_path = output.with_name(output.name + '.lock')
        assert not lock_path.is_symlink()
        lock = os.open(lock_path, os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if output.exists():
                existing = True
                report = json.loads(output.read_text())
                assert report['schema_version'] == 'm11-live-private-v1' and report['snapshot_id'] == str(args.snapshot)
                adapter = ActualLocal(output)
                inspect_existing(adapter, output, report)
                print(json.dumps({'status': report['status'], 'scope': 'read_only_inspection', 'report': str(output),
                                  'run_ids': [case['run_id'] for case in report['cases'].values() if case['run_id']],
                                  'automatic_paid_retry': False}))
                return 0 if report['status'] == 'passed' else 1
            report = new_report(str(args.snapshot))
            save_private(output, report, exclusive=True)
            report['checking_phase'] = 'dependency_setup'
            adapter = ActualLocal(output)
            result = Harness(adapter, output, report).execute()
            print(json.dumps({'status': result['status'], 'report': str(output),
                              'run_ids': [case['run_id'] for case in result['cases'].values()],
                              'usage': result['cases']['source_grounded']['final_audit']['run']['usage']}))
            return 0
        finally:
            os.close(lock)
    except (Exception, KeyboardInterrupt):
        if report is not None and output is not None and not existing and report.get('status') != 'failed':
            report.update(status='failed', failed_phase=report.get('checking_phase'), finished_at=now(),
                          safe_error='M11 acceptance stopped; preserve IDs and inspect before further work.')
            save_private(output, report)
        # No exception/provider output can escape through traceback or stdout.
        print(json.dumps({'status': 'failed', 'safe_error': 'M11 acceptance stopped; inspect the preserved private report before further work.'}))
        return 1
    finally:
        if adapter: adapter.close()


if __name__ == '__main__':
    raise SystemExit(main())
