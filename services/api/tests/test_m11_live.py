"""Control-flow-only doubles: no PostgreSQL, HTTP, provider or process execution.

These tests cannot establish live M11 acceptance. They catch accidental paid
retries, unpersisted keys, fake interruption and fabricated journal accounting.
"""
import copy
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[3]


def module():
    path = ROOT / 'scripts/m11_live.py'
    assert path.exists(), 'Opt-in live acceptance harness missing'
    spec = importlib.util.spec_from_file_location('m11_live_under_test', path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def uid(n):
    return str(UUID(int=n))


def test_fresh_report_freezes_all_admission_keys_and_inputs():
    report = module().new_report(uid(1))
    assert report['status'] == 'prepared'
    cases = report['cases']
    assert set(cases) == {'source_grounded', 'queued_cancel', 'empty_scope'}
    assert len({case['create_key'] for case in cases.values()}) == 3
    assert all(case['phase'] == 'prepared' and case['run_id'] is None for case in cases.values())
    assert all(case['payload']['corpus_snapshot_id'] == uid(1) for case in cases.values())
    assert cases['empty_scope']['payload']['filters']['year_min'] == 2200
    assert cases['empty_scope']['payload']['filters']['include_unknown'] is False


@pytest.mark.parametrize('fault', ['foreign_run', 'wrong_stage', 'missing_checkpoint', 'extra_text', 'not_event'])
def test_only_exact_fuse_barrier_permits_process_termination(fault):
    barrier = {'event': 'acceptance_barrier', 'run_id': uid(1), 'stage': 'fuse', 'checkpoint_id': uid(2)}
    if fault == 'foreign_run': barrier['run_id'] = uid(99)
    if fault == 'wrong_stage': barrier['stage'] = 'draft_answer'
    if fault == 'missing_checkpoint': barrier['checkpoint_id'] = None
    if fault == 'extra_text': barrier['question'] = 'Private source question'
    if fault == 'not_event': barrier['event'] = 'stage_completed'
    check = module().verify_barrier
    with pytest.raises(AssertionError): check(barrier, uid(1))


def test_actual_worker_command_is_narrow_and_never_a_shell_string():
    m = module()
    command = m.worker_command(uid(1), pause=True)
    assert isinstance(command, list)
    assert command[-5:] == ['--run-id', uid(1), '--once', '--pause-after', 'fuse']
    recovered = m.worker_command(uid(1), recover=True)
    assert recovered[-3:] == ['--run-id', uid(1), '--recover-only']
    with pytest.raises(AssertionError): m.worker_command(uid(1), pause=True, recover=True)


def test_keys_and_submitted_phase_are_durable_before_create(tmp_path):
    m = module()
    path = tmp_path / 'private.json'
    report = m.new_report(uid(1))
    m.save_private(path, report)
    class ControlFlowOnlyAdapter:
        def create(self, payload, key):
            stored = json.loads(path.read_text())
            assert stored['cases']['source_grounded']['phase'] == 'create_submitted'
            assert stored['cases']['source_grounded']['create_key'] == key
            raise TimeoutError('CONTROL_FLOW_ONLY ambiguous transport')
    runner = m.Harness(ControlFlowOnlyAdapter(), path, report)
    with pytest.raises(TimeoutError): runner.create_case('source_grounded')
    stored = json.loads(path.read_text())
    assert stored['cases']['source_grounded']['phase'] == 'create_submitted'
    assert stored['cases']['source_grounded']['run_id'] is None


def test_existing_ambiguous_attempt_is_read_only_and_never_reposts(tmp_path):
    m = module()
    path = tmp_path / 'private.json'
    report = m.new_report(uid(1))
    report['status'] = 'failed'
    report['cases']['source_grounded']['phase'] = 'create_submitted'
    calls = []
    class ControlFlowOnlyAdapter:
        def find_admitted(self, key): calls.append(('lookup', key)); return uid(2)
        def get_run(self, run_id): calls.append(('read', run_id)); return {'run_id': run_id, 'status': 'queued'}
        def create(self, *_): pytest.fail('An ambiguous attempt must never be reposted')
        def start_worker(self, *_): pytest.fail('Inspection must never dispatch work')
        def resume(self, *_): pytest.fail('Inspection must never resume paid work')
    m.save_private(path, report)
    inspected = m.inspect_existing(ControlFlowOnlyAdapter(), path, report)
    assert inspected['status'] == 'failed'
    assert inspected['cases']['source_grounded']['run_id'] == uid(2)
    assert calls == [('lookup', report['cases']['source_grounded']['create_key']), ('read', uid(2))]


def test_existing_known_run_is_read_without_lookup_or_worker(tmp_path):
    m = module()
    report = m.new_report(uid(1))
    report['status'] = 'passed'
    report['cases']['source_grounded'].update(run_id=uid(2), phase='verified')
    class ControlFlowOnlyAdapter:
        def get_run(self, identity): return {'run_id': identity, 'status': 'completed'}
        def find_admitted(self, *_): pytest.fail('Known run does not require key lookup')
    result = m.inspect_existing(ControlFlowOnlyAdapter(), tmp_path / 'result.json', report)
    assert result['status'] == 'passed' and result['inspection']['scope'] == 'read_only'


@pytest.mark.parametrize('fault', ['http_error', 'reused', 'wrong_id', 'wrong_url', 'already_running'])
def test_create_cannot_turn_an_error_or_old_run_into_fresh_acceptance(fault):
    admission = {'run_id': uid(1), 'status': 'queued', 'reused': False,
                 'status_url': f'/api/v1/runs/{uid(1)}', 'events_url': f'/api/v1/runs/{uid(1)}/events',
                 'evidence_url': f'/api/v1/runs/{uid(1)}/evidence', 'overlap_url': f'/api/v1/runs/{uid(1)}/overlap'}
    if fault == 'http_error': admission = {'code': 'PROVIDER_UNAVAILABLE', 'message': 'Safe error'}
    if fault == 'reused': admission['reused'] = True
    if fault == 'wrong_id': admission['run_id'] = 'invented'
    if fault == 'wrong_url': admission['status_url'] = 'https://foreign.test/api/runs/' + uid(1)
    if fault == 'already_running': admission['status'] = 'running'
    verify = module().verify_admission
    with pytest.raises(AssertionError): verify(admission)


def test_private_report_is_atomic_and_owner_readable_only(tmp_path):
    m = module()
    path = tmp_path / 'report.json'
    m.save_private(path, {'status': 'prepared'}, exclusive=True)
    assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError): m.save_private(path, {'status': 'overwritten'}, exclusive=True)
    assert json.loads(path.read_text()) == {'status': 'prepared'}
    m.save_private(path, {'status': 'failed'})
    assert json.loads(path.read_text()) == {'status': 'failed'}


def test_report_symlink_is_rejected_without_touching_target(tmp_path):
    m = module()
    target = tmp_path / 'protected.json'; target.write_text('protected')
    link = tmp_path / 'report.json'; link.symlink_to(target)
    with pytest.raises(AssertionError): m.save_private(link, {'status': 'failed'})
    assert target.read_text() == 'protected'


def audit_rows():
    """Synthetic durable-row projection; not a live database response."""
    return {
        'workspace_id': uid(1), 'run_id': uid(2),
        'journal': [{'operation': 'extract', 'revision': 1, 'request_hash': 'a' * 64,
                     'state': 'received', 'response_hash': 'b' * 64}],
        'budgets': [{'operation': 'extract', 'revision': 1, 'admission_day': '2026-11-04',
                     'reserved_usd': .039, 'actual_usd': .012}],
        'envelope': {'admission_day': '2026-11-04', 'remaining_usd': .238},
    }


def test_projection_preserves_actual_cost_and_logical_response_reference():
    m = module(); rows = audit_rows()
    calls, budget = m.project_accounting(**rows)
    assert calls[0]['submission_count'] == 1
    assert calls[0]['estimated_usd'] == .012 and calls[0]['reserved_usd'] == 0
    assert calls[0]['response_ref'] == m.response_reference(uid(1), uid(2), 'extract', 1)
    assert budget['envelope_id'] == uid(2) and budget['admission_count'] == 1
    assert budget['reserved_usd'] == .238 and budget['settled_usd'] == .012


def test_received_unsettled_cost_stays_held_without_becoming_unknown_egress():
    rows = audit_rows(); rows['budgets'][0]['actual_usd'] = None; rows['envelope']['remaining_usd'] = .211
    calls, budget = module().project_accounting(**rows)
    assert calls[0]['state'] == 'received' and calls[0]['response_ref']
    assert calls[0]['reserved_usd'] == .039 and calls[0]['uncertain_usd'] == 0
    assert budget['reserved_usd'] == .25 and budget['settled_usd'] == 0


@pytest.mark.parametrize('fault', ['duplicate_journal', 'missing_budget', 'duplicate_budget', 'foreign_day', 'negative_cost', 'over_cap', 'response_missing', 'unknown_state'])
def test_accounting_projection_cannot_hide_ambiguous_or_forged_rows(fault):
    rows = audit_rows()
    if fault == 'duplicate_journal': rows['journal'] *= 2
    if fault == 'missing_budget': rows['budgets'] = []
    if fault == 'duplicate_budget': rows['budgets'] *= 2
    if fault == 'foreign_day': rows['budgets'][0]['admission_day'] = '2026-11-05'
    if fault == 'negative_cost': rows['budgets'][0]['actual_usd'] = -.01
    if fault == 'over_cap': rows['envelope']['remaining_usd'] = .3
    if fault == 'response_missing': rows['journal'][0]['response_hash'] = None
    if fault == 'unknown_state': rows['journal'][0]['state'] = 'retryable'
    project = module().project_accounting
    with pytest.raises(AssertionError): project(**rows)


def test_submitted_without_response_is_preserved_as_uncertain_not_reissued():
    rows = audit_rows()
    rows['journal'][0].update(state='submitted', response_hash=None)
    rows['budgets'][0]['actual_usd'] = None
    rows['envelope']['remaining_usd'] = .211
    calls, budget = module().project_accounting(**rows)
    assert calls[0]['response_ref'] is None and calls[0]['submission_count'] == 1
    assert budget['uncertain_usd'] == .039


def trace_sample():
    root = {'id': uid(1), 'trace_id': uid(1), 'parent_run_id': None, 'name': 'evidence_review',
            'start_time': '2026-11-04T10:00:00Z', 'end_time': '2026-11-04T10:01:00Z',
            'inputs': {}, 'outputs': {}, 'error': None,
            'extra': {'metadata': {'milestone': 'M11', 'run_id': uid(2), 'diagnostics_redacted': True, 'ls_run_depth': 0}}}
    rows = [root]
    for n, stage in enumerate(['retrieve_dense', 'retrieve_lexical', 'extract_evidence', 'draft_answer', 'verify_citations', 'finalize'], 10):
        row = copy.deepcopy(root)
        row.update(id=uid(n), parent_run_id=uid(1), name=stage,
                   start_time='2026-11-04T10:00:01Z', end_time='2026-11-04T10:00:05Z')
        row['extra']['metadata']['stage'] = stage
        row['extra']['metadata']['ls_run_depth'] = 1
        rows.append(row)
    return rows


def test_private_trace_readback_checks_actual_root_children_and_empty_payloads():
    result = module().verify_trace_rows(trace_sample(), trace_id=uid(1), run_id=uid(2), forbidden=['PRIVATE_SENTINEL'])
    assert result['scope'] == 'private_trace_readback' and result['children'] == 6


@pytest.mark.parametrize('fault', ['raw_input', 'nested_metadata', 'sentinel', 'wrong_root', 'foreign_parent', 'missing_support', 'missing_finish', 'wrong_trace', 'raw_error', 'sequential_branches'])
def test_cloud_trace_proof_rejects_leaks_or_missing_execution(fault):
    rows = trace_sample()
    if fault == 'raw_input': rows[1]['inputs'] = {'question': 'Private question'}
    if fault == 'nested_metadata': rows[1]['extra']['metadata']['details'] = {'quote': 'Private source'}
    if fault == 'sentinel': rows[1]['extra']['metadata']['model'] = 'PRIVATE_SENTINEL'
    if fault == 'wrong_root': rows[0]['name'] = 'm08_evidence_draft'
    if fault == 'foreign_parent': rows[1]['parent_run_id'] = uid(99)
    if fault == 'missing_support': rows = [r for r in rows if r['name'] != 'verify_citations']
    if fault == 'missing_finish': rows[-1]['end_time'] = None
    if fault == 'wrong_trace': rows[1]['trace_id'] = uid(99)
    if fault == 'raw_error': rows[1]['error'] = 'Provider returned SECRET'
    if fault == 'sequential_branches': rows[2]['start_time'] = '2026-11-04T10:00:06Z'; rows[2]['end_time'] = '2026-11-04T10:00:07Z'
    verify = module().verify_trace_rows
    with pytest.raises(AssertionError): verify(rows, trace_id=uid(1), run_id=uid(2), forbidden=['PRIVATE_SENTINEL'])


def test_failed_attempt_preserves_phase_and_never_claims_passed(tmp_path):
    m = module(); report = m.new_report(uid(1))
    class ControlFlowOnlyAdapter:
        def preflight(self, *_): raise RuntimeError('CONTROL_FLOW_ONLY provider secret must not enter report')
    path = tmp_path / 'result.json'
    harness = m.Harness(ControlFlowOnlyAdapter(), path, report)
    with pytest.raises(m.HarnessFailure): harness.execute()
    saved = json.loads(path.read_text())
    assert saved['status'] == 'failed' and saved['failed_phase'] == 'preflight'
    assert 'provider secret' not in path.read_text()


def test_dependency_setup_failure_marks_prepared_report_failed(tmp_path, monkeypatch, capsys):
    m = module(); output = tmp_path / 'report.json'
    monkeypatch.setattr(m, 'validate_output', lambda path: path)
    def unavailable(_): raise ValueError('CONTROL_FLOW_ONLY secret configuration')
    monkeypatch.setattr(m, 'ActualLocal', unavailable)
    assert m.main(['--live', '--snapshot', uid(1), '--output', str(output)]) == 1
    saved = json.loads(output.read_text())
    assert saved['status'] == 'failed' and saved['failed_phase'] == 'dependency_setup'
    assert 'secret configuration' not in output.read_text() + capsys.readouterr().out


def test_kill_targets_owned_isolated_process_group(tmp_path, monkeypatch):
    m = module(); observed = []
    monkeypatch.setattr(m.os, 'getpgid', lambda pid: pid)
    monkeypatch.setattr(m.os, 'killpg', lambda pid, signal: observed.append((pid, signal)))
    class ControlFlowOnlyProcess:
        pid = 12345
        returncode = -9
        def poll(self): return None
        def communicate(self, timeout): return (b'', None)
    adapter = object.__new__(m.ActualLocal)
    result = adapter.kill_worker(ControlFlowOnlyProcess())
    assert observed == [(12345, 9)] and result['returncode'] == -9


def test_naturally_exited_worker_cannot_be_reported_as_killed():
    m = module()
    class ControlFlowOnlyProcess:
        def poll(self): return 0
    adapter = object.__new__(m.ActualLocal)
    with pytest.raises(AssertionError): adapter.kill_worker(ControlFlowOnlyProcess())


def test_checkpoint_projection_does_not_hide_unknown_sensitive_channels():
    m = module()
    with pytest.raises(AssertionError):
        m.project_checkpoint({'run_id': uid(1), 'prompt_text': 'PRIVATE_SENTINEL'})


def test_journal_response_integrity_is_checked_before_projection():
    m = module()
    row = {'operation': 'extract', 'revision': 1, 'request_hash': 'a' * 64, 'state': 'received',
           'response': {'raw_base64': 'e30='}, 'usage': {}, 'response_hash': 'b' * 64}
    with pytest.raises(AssertionError): m.verify_journal_payload(row)


def test_retrieval_preserves_hand_computed_rrf_and_frozen_scope():
    m = module()
    search = {'id': uid(1), 'snapshot_id': uid(2), 'query_hash': 'a' * 64,
              'filters': {}, 'parameters': {'dense_top_k': 40, 'lexical_top_k': 40, 'fused_top_k': 80, 'rrf_k': 60},
              'branches': {'dense': {'status': 'succeeded', 'hits': [{'chunk_id': uid(3), 'rank': 1, 'score': .8}]},
                           'lexical': {'status': 'succeeded', 'hits': [{'chunk_id': uid(3), 'rank': 1, 'score': .4}]}},
              'candidate_count': 1, 'results': [{'chunk_id': uid(3), 'rank': 1, 'score': 2 / 61,
                    'dense_rank': 1, 'lexical_rank': 1, 'dense_score': .8, 'lexical_score': .4}]}
    scope = {'eligible_chunk_ids': [uid(3)], 'scope_hash': 'b' * 64,
             'branch_scope_hashes': {'dense': 'b' * 64, 'lexical': 'b' * 64}}
    run = {'search_id': uid(1), 'corpus_snapshot_id': uid(2), 'query_hash': 'a' * 64}
    assert m.verify_retrieval(search, scope, run)['scope'] == 'retrieval_rrf'
    for fault in ('score', 'scope', 'branch'):
        bad = copy.deepcopy(search); bad_scope = copy.deepcopy(scope)
        if fault == 'score': bad['results'][0]['score'] = .99
        if fault == 'scope': bad_scope['eligible_chunk_ids'] = [uid(99)]
        if fault == 'branch': bad_scope['branch_scope_hashes']['lexical'] = 'c' * 64
        with pytest.raises(AssertionError): m.verify_retrieval(bad, bad_scope, run)


def recovery_control_flow(tmp_path, monkeypatch, fault):
    """Reuse explicitly synthetic checker fixtures; all adapter effects are doubles."""
    m = module()
    spec = importlib.util.spec_from_file_location('synthetic_checker_objects', ROOT / 'services/api/tests/test_m11_smoke.py')
    samples = importlib.util.module_from_spec(spec); spec.loader.exec_module(samples)
    before, _ = samples.recovery_sample()
    before['run'].update(status='running', resume_allowed=False)
    recovered = copy.deepcopy(before)
    recovered['run'].update(status='interrupted', resume_allowed=True, remaining_ms=100000)
    if fault == 'not_resumable': recovered['run']['resume_allowed'] = False
    if fault == 'expired': recovered['run']['remaining_ms'] = 10000
    if fault == 'changed_branch': recovered['stages'][0]['output_ref'] = uid(999)
    report = m.new_report(before['run']['corpus_snapshot_id'])
    output = tmp_path / 'proof.json'
    run_id = before['run']['run_id']
    actions, captures = [], iter([before, recovered])
    class ControlFlowOnlyAdapter:
        def preflight(self, *_): return {'scope': 'CONTROL_FLOW_ONLY'}
        def create(self, payload, key):
            return {'run_id': run_id, 'status': 'queued', 'reused': False,
                    **{name + '_url': '/api/v1/runs/' + run_id + ('' if name == 'status' else '/' + name)
                       for name in ('status', 'events', 'evidence', 'overlap')}}
        def start_worker(self, identity, pause): actions.append('barrier_worker'); return 'CONTROL_FLOW_ONLY_PROCESS'
        def wait_barrier(self, process, identity):
            return {'event': 'acceptance_barrier', 'run_id': identity, 'stage': 'fuse', 'checkpoint_id': before['checkpoint_id']}
        def capture(self, *_): return copy.deepcopy(next(captures))
        def search(self, *_): return {'filters': report['cases']['source_grounded']['payload']['filters']}
        def retrieval_scope(self, *_): return {}
        def kill_worker(self, *_): actions.append('kill'); return {'returncode': -9}
        def recover(self, *_): actions.append('recover'); return {'returncode': 0}
        def resume(self, identity, key):
            actions.append('resume')
            saved = json.loads(output.read_text())
            assert saved['cases']['source_grounded']['phase'] == 'resume_submitted'
            assert saved['cases']['source_grounded']['resume_key'] == key
            raise TimeoutError('CONTROL_FLOW_ONLY ambiguous resume response')
        def worker_once(self, *_): pytest.fail('A failed/ambiguous recovery must not dispatch paid work')
    monkeypatch.setattr(m, 'verify_retrieval', lambda *_: {'scope': 'CONTROL_FLOW_ONLY'})
    harness = m.Harness(ControlFlowOnlyAdapter(), output, report)
    return m, harness, actions, output


@pytest.mark.parametrize('fault', ['not_resumable', 'expired', 'changed_branch'])
def test_unsafe_recovery_never_posts_resume_or_dispatches_paid_work(tmp_path, monkeypatch, fault):
    m, harness, actions, output = recovery_control_flow(tmp_path, monkeypatch, fault)
    with pytest.raises(m.HarnessFailure): harness.execute()
    assert actions == ['barrier_worker', 'kill', 'recover']
    assert json.loads(output.read_text())['status'] == 'failed'


def test_ambiguous_explicit_resume_is_persisted_and_never_repeated(tmp_path, monkeypatch):
    m, harness, actions, output = recovery_control_flow(tmp_path, monkeypatch, 'ambiguous_resume')
    with pytest.raises(m.HarnessFailure): harness.execute()
    assert actions == ['barrier_worker', 'kill', 'recover', 'resume']
    saved = json.loads(output.read_text())
    assert saved['status'] == 'failed' and saved['cases']['source_grounded']['phase'] == 'resume_submitted'


@pytest.mark.parametrize('fault', ['extra_side_channel', 'raw_prose_in_status', 'forged_metadata_identity'])
def test_trace_allowlist_checks_values_and_all_extra_branches(fault):
    m = module(); rows = trace_sample()
    if fault == 'extra_side_channel': rows[1]['extra']['debug'] = {'text': 'Unlisted private source fragment'}
    if fault == 'raw_prose_in_status': rows[1]['extra']['metadata']['status'] = 'Unlisted private source fragment'
    if fault == 'forged_metadata_identity': rows[1]['extra']['metadata']['draft_id'] = 'pretend-id'
    with pytest.raises(AssertionError): m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


def test_committed_overlap_sidecar_is_preserved_as_reference_only_state():
    state = {'run_id': uid(1), 'overlap_ref': uid(2)}
    assert module().project_checkpoint(state) == state


def actual_wire_adapter(handler):
    """ActualLocal methods with an in-memory HTTPX transport; never a socket."""
    import httpx
    m = module()
    adapter = object.__new__(m.ActualLocal)
    adapter.http = httpx.Client(base_url=m.BASE, headers={'Origin': m.BASE}, transport=httpx.MockTransport(handler))
    return m, adapter


@pytest.mark.parametrize('operation', ['resume', 'cancel'])
def test_actual_mutation_wire_has_exactly_zero_body_bytes(operation):
    import httpx
    received = []
    def transport(request):
        received.append(request)
        return httpx.Response(202, stream=httpx.ByteStream(b'{"synthetic_wire":"control-flow-only"}'))
    _, adapter = actual_wire_adapter(transport)
    try:
        if operation == 'resume': adapter.resume(uid(1), uid(2))
        else: adapter.cancel(uid(1))
    finally: adapter.close()
    assert len(received) == 1 and received[0].content == b''
    assert received[0].headers['Origin'] == 'http://127.0.0.1:3000'
    assert received[0].headers.get('Idempotency-Key') == (uid(2) if operation == 'resume' else None)


@pytest.mark.parametrize('operation,revision,cap', [('embedding', 1, .0008), ('rerank', 1, .002),
    ('extract', 1, .039), ('draft', 1, .039), ('support', 1, .039), ('repair', 2, .039), ('recheck', 2, .039)])
def test_unknown_paid_response_cannot_zero_or_shrink_fixed_hold(operation, revision, cap):
    m = module()
    for wrong in (0, cap / 2, cap * 2):
        rows = audit_rows()
        rows['journal'][0].update(operation=operation, revision=revision, state='submitted', response_hash=None)
        rows['budgets'][0].update(operation=operation, revision=revision, reserved_usd=wrong, actual_usd=None)
        rows['envelope']['remaining_usd'] = 0
        with pytest.raises(AssertionError): m.project_accounting(**rows)


def test_terminal_invalid_received_response_retains_full_cost_uncertainty():
    rows = audit_rows(); rows['run_status'] = 'failed'
    rows['budgets'][0]['actual_usd'] = None; rows['envelope']['remaining_usd'] = 0
    calls, budget = module().project_accounting(**rows)
    assert calls[0]['reserved_usd'] == calls[0]['uncertain_usd'] == .039
    assert budget['uncertain_usd'] == .039


@pytest.mark.parametrize('key,value', [('elapsed_ms', 'Private prose'), ('candidate_count', 'Private prose'),
    ('input_tokens', ['Private prose']), ('cached', 'Private prose'), ('uncertain', 1), ('generation_calls', True),
    ('remaining_ms', -1), ('new_estimated_usd', float('inf')), ('output_tokens', 10001)])
def test_trace_metadata_has_no_untyped_numeric_or_boolean_escape(key, value):
    rows = trace_sample(); rows[1]['extra']['metadata'][key] = value
    with pytest.raises(AssertionError): module().verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


@pytest.mark.parametrize('key,value', [('tags', ['Private source fragment']), ('events', [{'name': 'Private source'}]),
    ('serialized', {'name': 'Private source'}), ('attachments', {'source': 'Private source'}),
    ('name', 'Private source fragment'), ('unlisted_field', 'Private source fragment')])
def test_trace_content_branches_cannot_hide_unlisted_private_text(key, value):
    rows = trace_sample(); rows[1][key] = value
    with pytest.raises(AssertionError): module().verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


@pytest.mark.parametrize('start', [{'input_ref': 'PRIVATE TEXT' * 10000}, {'input_ref': 'Private source'},
    {'registry_revision': True}, {'configuration_hash': 'PRIVATE'}, {'run_id': uid(99)}])
def test_start_bookkeeping_is_validated_before_being_discarded(start):
    channels = {'run_id': uid(1), 'configuration_hash': 'a' * 64, '__start__': start}
    with pytest.raises(AssertionError): module().project_checkpoint(channels)


def test_pending_checkpoint_error_content_is_not_discarded():
    with pytest.raises(AssertionError):
        module().project_checkpoint({'run_id': uid(1)}, pending_writes=[(uid(2), '__error__', 'Private source failure')])


def terminal_history():
    spec = importlib.util.spec_from_file_location('synthetic_checker_history', ROOT / 'services/api/tests/test_m11_smoke.py')
    samples = importlib.util.module_from_spec(spec); spec.loader.exec_module(samples)
    events = samples.event_sample()
    for stage, code in [('repair', 'REPAIR_NOT_NEEDED'), ('recheck', 'REPAIR_NOT_NEEDED')]:
        row = copy.deepcopy(events[-1]); row.update(seq=len(events)+1, stage=stage, stage_status='skipped', code=code)
        events.append(row)
    for kind, state in [('stage_started', 'running'), ('stage_completed', 'succeeded')]:
        row = copy.deepcopy(events[-1]); row.update(seq=len(events)+1, type=kind, stage='finalize', stage_status=state, code=None)
        events.append(row)
    last = copy.deepcopy(events[-1]); last.update(seq=len(events)+1, type='completed', status='completed', stage=None, stage_status=None)
    events.append(last)
    run = samples.run_sample()
    run['progress']['last_event_seq'] = len(events)
    return run, events


@pytest.mark.parametrize('fault', ['prefix', 'foreign_run', 'wrong_terminal', 'wrong_count', 'missing_finalize'])
def test_final_source_replay_requires_complete_terminal_run_binding(fault):
    run, events = terminal_history()
    if fault == 'prefix': events = events[:2]
    if fault == 'foreign_run':
        for row in events: row['run_id'] = uid(99)
    if fault == 'wrong_terminal': events[-1]['status'] = 'degraded'
    if fault == 'wrong_count': run['progress']['last_event_seq'] += 1
    if fault == 'missing_finalize': events = [row for row in events if row['stage'] != 'finalize']
    with pytest.raises(AssertionError): module().verify_terminal_events(events, run)


def test_complete_terminal_replay_is_accepted_as_synthetic_only():
    run, events = terminal_history()
    assert module().verify_terminal_events(events, run)['scope'] == 'terminal_stage_replay'


def test_actual_http_adapter_stops_at_response_cap_without_draining_stream():
    import httpx
    consumed = []
    class SyntheticStream(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(100): consumed.append(i); yield b'x' * 4096
        def close(self): consumed.append('closed')
    _, adapter = actual_wire_adapter(lambda request: httpx.Response(200, stream=SyntheticStream()))
    try:
        with pytest.raises(AssertionError): adapter.get_run(uid(1))
    finally: adapter.close()
    assert len([x for x in consumed if type(x) is int]) <= 17
    assert 'closed' in consumed


def test_actual_http_adapter_has_one_aggregate_monotonic_deadline(monkeypatch):
    import httpx
    ticks, consumed = [0.], []
    class SyntheticDrip(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(100):
                ticks[0] += 1; consumed.append(i); yield b' '
        def close(self): pass
    m, adapter = actual_wire_adapter(lambda request: httpx.Response(200, stream=SyntheticDrip()))
    monkeypatch.setattr(m.time, 'monotonic', lambda: ticks[0])
    try:
        with pytest.raises((AssertionError, m.HarnessFailure)): adapter.get_run(uid(1))
    finally: adapter.close()
    assert len(consumed) <= 13


def test_actual_sse_adapter_bounds_pending_bytes_before_newline():
    import httpx
    consumed = []
    class SyntheticSSE(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(100): consumed.append(i); yield b'x' * 1024
        def close(self): pass
    _, adapter = actual_wire_adapter(lambda request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=SyntheticSSE()))
    run, _ = terminal_history()
    try:
        with pytest.raises(AssertionError): adapter.events(uid(1), run=run)
    finally: adapter.close()
    assert len(consumed) <= 5


def test_actual_sse_wire_parses_split_utf8_and_requires_terminal_replay():
    import httpx
    run, events = terminal_history()
    wire = b''.join((f'id: {row["seq"]}\nevent: {row["type"]}\ndata: ' + json.dumps(row, ensure_ascii=False) + '\n\n').encode() for row in events)
    class SyntheticSSE(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(0, len(wire), 37): yield wire[i:i+37]
        def close(self): pass
    _, adapter = actual_wire_adapter(lambda request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=SyntheticSSE()))
    try: assert adapter.events(uid(1), run=run) == events
    finally: adapter.close()


@pytest.mark.parametrize('operation,revision,cap', [('embedding', 1, .0008), ('dense_query', 1, 0), ('rerank', 1, .002),
    ('extract', 1, .039), ('repair', 2, .039), ('recheck', 2, .039)])
def test_exact_operation_matrix_accepts_known_active_and_unknown_states(operation, revision, cap):
    m = module()
    for state in ('received', 'submitted'):
        rows = audit_rows()
        rows['journal'][0].update(operation=operation, revision=revision, state=state,
                                 response_hash='b' * 64 if state == 'received' else None)
        rows['budgets'][0].update(operation=operation, revision=revision, reserved_usd=cap, actual_usd=None)
        rows['envelope']['remaining_usd'] = .25 - cap
        calls, budget = m.project_accounting(**rows)
        assert calls[0]['reserved_usd'] == cap
        assert calls[0]['uncertain_usd'] == (cap if state == 'submitted' else 0)
        assert budget['reserved_usd'] == .25


@pytest.mark.parametrize('path,cap', [('evidence', 2000000), ('overlap', 6100000)])
def test_actual_scientific_endpoint_stream_caps_are_enforced_before_eof(path, cap):
    import httpx
    consumed = []
    class SyntheticPayload(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(2000): consumed.append(i); yield b'x' * 4096
        def close(self): consumed.append('closed')
    _, adapter = actual_wire_adapter(lambda request: httpx.Response(200, stream=SyntheticPayload()))
    try:
        with pytest.raises(AssertionError): adapter.request('GET', '/api/runs/' + uid(1) + '/' + path)
    finally: adapter.close()
    assert len([value for value in consumed if type(value) is int]) == cap // 4096 + 1
    assert 'closed' in consumed


@pytest.mark.parametrize('fault', ['prefix', 'foreign_run', 'wrong_terminal', 'wrong_count'])
def test_actual_sse_stream_never_accepts_a_truncated_or_foreign_final_replay(fault):
    import httpx
    run, events = terminal_history()
    if fault == 'prefix': events = events[:2]
    if fault == 'foreign_run':
        for row in events: row['run_id'] = uid(99)
    if fault == 'wrong_terminal': events[-1]['status'] = 'degraded'
    if fault == 'wrong_count': run['progress']['last_event_seq'] += 1
    wire = b''.join((f'id: {row["seq"]}\nevent: {row["type"]}\ndata: ' + json.dumps(row) + '\n\n').encode() for row in events)
    _, adapter = actual_wire_adapter(lambda request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=httpx.ByteStream(wire)))
    try:
        with pytest.raises(AssertionError): adapter.events(uid(1), run=run)
    finally: adapter.close()


def test_actual_sse_stream_has_one_aggregate_deadline_even_with_heartbeats(monkeypatch):
    import httpx
    ticks, consumed = [0.], []
    class SyntheticHeartbeats(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(1000):
                ticks[0] += 1; consumed.append(i); yield b': control-flow-only\n\n'
        def close(self): pass
    m, adapter = actual_wire_adapter(lambda request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=SyntheticHeartbeats()))
    monkeypatch.setattr(m.time, 'monotonic', lambda: ticks[0])
    run, _ = terminal_history()
    try:
        with pytest.raises((AssertionError, m.HarnessFailure)): adapter.events(uid(1), run=run)
    finally: adapter.close()
    assert len(consumed) <= 60
    assert m.signal.getitimer(m.signal.ITIMER_REAL) == (0., 0.)


def test_http_aggregate_timer_interrupts_a_blocked_adapter_and_is_restored():
    import httpx
    consumed = []
    m = module()
    class SyntheticBlockedRead(httpx.SyncByteStream):
        def __iter__(self):
            consumed.append('read')
            # Invoke the installed deadline callback without sleeping or I/O.
            m.signal.getsignal(m.signal.SIGALRM)(m.signal.SIGALRM, None)
            yield b'{}'
        def close(self): consumed.append('closed')
    _, adapter = actual_wire_adapter(lambda request: httpx.Response(200, stream=SyntheticBlockedRead()))
    try:
        with pytest.raises(RuntimeError): adapter.get_run(uid(1))
    finally: adapter.close()
    assert consumed == ['read', 'closed']
    assert m.signal.getitimer(m.signal.ITIMER_REAL) == (0., 0.)


def test_valid_start_and_pending_reference_pins_are_kept_consistent():
    m = module()
    state = {'run_id': uid(1), 'configuration_hash': 'a' * 64, 'input_ref': uid(2)}
    channels = {**state, '__start__': state.copy(), 'branch:to:retrieve_dense': None}
    assert m.project_checkpoint(channels, pending_writes=[(uid(3), 'input_ref', uid(2))]) == state
    with pytest.raises(AssertionError): m.project_checkpoint(channels, pending_writes=[(uid(3), 'input_ref', uid(99))])


def test_installed_langsmith_model_service_fields_are_explicitly_validated():
    from langsmith.schemas import Run
    rows = trace_sample()
    rows = [Run(**row, run_type='chain', session_id=uid(50), status='success').model_dump(mode='json') for row in rows]
    for row in rows:
        # Manual uploads use the pinned compact dotted-order format.
        row['dotted_order'] = '20261104T100000000000Z' + row['id']
    result = module().verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])
    assert result['scope'] == 'private_trace_readback'


def test_actual_sse_total_byte_cap_counts_comments_before_draining():
    import httpx
    consumed = []
    class SyntheticLargeReplay(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(10000): consumed.append(i); yield b':' + b'x' * 1000 + b'\n\n'
        def close(self): consumed.append('closed')
    _, adapter = actual_wire_adapter(lambda request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=SyntheticLargeReplay()))
    run, _ = terminal_history()
    try:
        with pytest.raises(AssertionError): adapter.events(uid(1), run=run)
    finally: adapter.close()
    assert len([value for value in consumed if type(value) is int]) < 2300
    assert 'closed' in consumed


class SyntheticTraceReply:
    """HTTPX response stream only; no SDK, requests session or socket."""
    @staticmethod
    def response(value, *, status=200, headers=None):
        import httpx
        return httpx.Response(status, headers=headers, stream=httpx.ByteStream(json.dumps(value).encode()))


def test_readback_uses_fixed_sdk_rest_query_schema_and_ignores_proxy_environment(monkeypatch):
    import httpx
    m = module(); requests = []
    monkeypatch.setenv('HTTPS_PROXY', 'http://unconfigured.invalid:8080')
    monkeypatch.setenv('SSL_CERT_FILE', '/unconfigured/private.pem')
    def transport(request):
        requests.append(request)
        return SyntheticTraceReply.response({'runs': trace_sample(), 'cursors': {'next': None}})
    with m.readback_client(transport=httpx.MockTransport(transport)) as client:
        assert client.trust_env is False and client.follow_redirects is False
    rows = m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(transport))
    assert rows == trace_sample() and len(requests) == 1
    request = requests[0]
    assert request.method == 'POST' and str(request.url) == 'https://api.smith.langchain.com/runs/query'
    assert request.headers['x-api-key'] == 'control-flow-only-placeholder'
    assert request.headers['Accept-Encoding'] == 'identity'
    body = json.loads(request.content)
    assert set(body) == {'trace', 'select', 'limit'} and body['trace'] == uid(1) and body['limit'] == 100
    assert {'inputs', 'outputs', 'events', 'extra', 'tags', 's3_urls', 'serialized'} <= set(body['select'])


@pytest.mark.parametrize('url', ['https://unconfigured.invalid/runs/query', 'http://api.smith.langchain.com/runs/query',
    'https://api.smith.langchain.com/runs', 'https://api.smith.langchain.com/runs/query?cursor=other'])
def test_readback_guard_refuses_other_hosts_schemes_routes_before_transport(url):
    import httpx
    m = module(); sent = []
    def transport(request): sent.append(request); return SyntheticTraceReply.response({})
    with m.readback_client(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(AssertionError): client.post(url, json={'trace': uid(1), 'select': m.READBACK_SELECT, 'limit': 100})
    assert not sent


def test_readback_refuses_redirect_without_hidden_body_read_or_forwarded_key():
    import httpx
    m = module(); sent, reads = [], []
    class RedirectBody(httpx.SyncByteStream):
        def __iter__(self): reads.append('read'); yield b'x' * 3000000
        def close(self): reads.append('closed')
    def transport(request):
        sent.append(request)
        return httpx.Response(307, headers={'Location': 'https://unconfigured.invalid/receive'}, stream=RedirectBody())
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(transport))
    assert len(sent) == 1 and str(sent[0].url) == 'https://api.smith.langchain.com/runs/query'
    assert reads == ['closed']


def test_readback_stream_stops_at_total_byte_cap_before_drain():
    import httpx
    m = module(); reads = []
    class Oversize(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(1000): reads.append(i); yield b'x' * 4096
        def close(self): reads.append('closed')
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=Oversize()))
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=transport)
    assert len([i for i in reads if type(i) is int]) <= 489 and 'closed' in reads


def test_readback_one_aggregate_deadline_includes_all_pages_and_reads(monkeypatch):
    import httpx
    m = module(); ticks, reads = [0.], []
    class Drip(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(100): ticks[0] += 1; reads.append(i); yield b' '
        def close(self): reads.append('closed')
    monkeypatch.setattr(m.time, 'monotonic', lambda: ticks[0])
    with pytest.raises((AssertionError, m.HarnessFailure)):
        m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=Drip())))
    assert len([i for i in reads if type(i) is int]) <= 20 and 'closed' in reads
    assert m.signal.getitimer(m.signal.ITIMER_REAL) == (0., 0.)


def test_readback_valid_pagination_retains_bounded_raw_pages_privately(tmp_path):
    import httpx
    m = module(); calls = []; pages = [
        {'runs': trace_sample()[:3], 'cursors': {'next': 'opaque-cursor-1'}},
        {'runs': trace_sample()[3:], 'cursors': {'next': None}},
    ]
    def transport(request): calls.append(json.loads(request.content)); return SyntheticTraceReply.response(pages[len(calls)-1])
    artifact = tmp_path / 'private-pages.json'
    rows = m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(transport), artifact=artifact)
    assert rows == trace_sample() and len(calls) == 2
    assert calls[1]['cursor'] == 'opaque-cursor-1' and calls[1]['limit'] == 98
    assert json.loads(artifact.read_text())['pages'] == pages
    assert artifact.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize('fault', ['row_overflow', 'repeated_cursor', 'foreign_trace', 'foreign_uuid', 'cursor_type', 'unknown_outer_field'])
def test_readback_pagination_and_binding_cannot_claim_complete_foreign_or_truncated_tree(fault):
    import httpx
    m = module(); sent = []
    page = {'runs': trace_sample(), 'cursors': {'next': None}}
    if fault == 'row_overflow': page['runs'] = [trace_sample()[0]] * 102
    if fault == 'repeated_cursor': page['cursors']['next'] = 'same-cursor'
    if fault == 'foreign_trace': page['runs'][0]['trace_id'] = uid(99)
    if fault == 'foreign_uuid': page['runs'][0]['id'] = 'invented'
    if fault == 'cursor_type': page['cursors']['next'] = {'raw': 'content'}
    if fault == 'unknown_outer_field': page['debug'] = 'Private source'
    def transport(request): sent.append(request); return SyntheticTraceReply.response(page)
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(transport))
    assert len(sent) <= 2


def test_readback_rest_cannot_use_current_or_cached_pyo3_sdk_transport(monkeypatch):
    import httpx
    import langsmith
    from langsmith.utils import get_env_var
    m = module(); constructed = []
    def forbidden(**kwargs): constructed.append(kwargs); raise AssertionError('SDK transport must never be constructed')
    monkeypatch.setattr(langsmith, 'Client', forbidden)
    get_env_var.cache_clear()
    try:
        monkeypatch.setenv('LANGSMITH_USE_PYO3_CLIENT', '1')
        assert get_env_var('USE_PYO3_CLIENT') == '1'
        for live_env in (True, False):
            if not live_env: monkeypatch.delenv('LANGSMITH_USE_PYO3_CLIENT')
            rows = m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(
                lambda request: SyntheticTraceReply.response({'runs': trace_sample(), 'cursors': {'next': None}})))
            assert rows == trace_sample()
        assert not constructed
    finally: get_env_var.cache_clear()


def test_raw_rest_attachment_proof_is_checked_without_sdk_normalization():
    m = module(); rows = trace_sample()
    for row in rows: row['s3_urls'] = {}
    assert m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])['scope'] == 'private_trace_readback'
    rows[1]['s3_urls'] = {'source': {'url': 'https://unconfigured.invalid/private'}}
    with pytest.raises(AssertionError): m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


def complete_expected_trace():
    m = module()
    run = {'run_id': uid(2), 'trace': {'id': uid(1)}, 'progress': {'completed_stages': list(m.checker.STAGES)},
           'usage': {'generation_calls': 3, 'embedding_calls': 0, 'rerank_calls': 0, 'repair_count': 0}}
    attempts = [{'stage': stage, 'revision': 2 if stage in ('repair', 'recheck') else 1,
                 'stage_status': 'skipped' if stage in ('repair', 'recheck') else 'succeeded'} for stage in m.checker.STAGES]
    calls = [{'operation': operation, 'revision': 1, 'state': 'received'} for operation in ('extract', 'draft', 'support')]
    expected = m.trace_expected_nodes(run, attempts, calls)
    root = trace_sample()[0]
    rows = []
    for identity, item in expected.items():
        row = copy.deepcopy(root); row.update(id=identity, name=item['name'], parent_run_id=item['parent_run_id'])
        row['extra']['metadata']['ls_run_depth'] = 0 if item['parent_run_id'] is None else 1 if item['parent_run_id'] == uid(1) else 2
        if identity != uid(1): row.update(start_time='2026-11-04T10:00:01Z', end_time='2026-11-04T10:00:05Z')
        rows.append(row)
    return m, rows, expected


@pytest.mark.parametrize('fault', ['missing_extra_stage', 'missing_provider_child', 'wrong_parent', 'wrong_derived_id'])
def test_readback_completeness_requires_all_persisted_stages_and_provider_children(fault):
    m, rows, expected = complete_expected_trace()
    if fault == 'missing_extra_stage': rows = [row for row in rows if row['name'] != 'normalize_query']
    if fault == 'missing_provider_child': rows = [row for row in rows if row['name'] != 'support']
    if fault == 'wrong_parent': next(row for row in rows if row['name'] == 'support')['parent_run_id'] = uid(1)
    if fault == 'wrong_derived_id': next(row for row in rows if row['name'] == 'normalize_query')['id'] = uid(999)
    with pytest.raises(AssertionError): m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[], expected_nodes=expected)


def test_full_persisted_cloud_projection_set_passes_synthetic_completeness():
    m, rows, expected = complete_expected_trace()
    assert m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[], expected_nodes=expected)['expected_nodes_verified'] == 21


def test_actual_saver_empty_parallel_join_is_validated_before_json_normalization():
    m = module(); state = {'run_id': uid(1), 'join:retrieve_dense+retrieve_lexical:fuse': set()}
    assert m.project_checkpoint(state) == {'run_id': uid(1)}
    for bad in ({'PRIVATE'}, {'run_id': uid(99)}, [], None):
        with pytest.raises(AssertionError): m.project_checkpoint({'run_id': uid(1), 'join:retrieve_dense+retrieve_lexical:fuse': bad})
    with pytest.raises(AssertionError): m.project_checkpoint({'run_id': uid(1), 'join:unknown': set()})


def test_readback_default_transport_disables_environment_and_retries(monkeypatch):
    import httpx
    m = module(); configured = []
    def transport_factory(**kwargs):
        configured.append(kwargs)
        return httpx.MockTransport(lambda request: SyntheticTraceReply.response({'runs': trace_sample(), 'cursors': {'next': None}}))
    monkeypatch.setattr(httpx, 'HTTPTransport', transport_factory)
    assert m.read_private_trace(uid(1), 'control-flow-only-placeholder') == trace_sample()
    assert configured == [{'trust_env': False, 'retries': 0}]


@pytest.mark.parametrize('fault', ['get_method', 'arbitrary_select', 'raw_filter', 'large_limit', 'noncanonical_trace'])
def test_readback_exact_query_guard_rejects_unapproved_query_before_sending(fault):
    import httpx
    m = module(); sent = []
    body = {'trace': uid(1), 'select': m.READBACK_SELECT, 'limit': 100}
    if fault == 'arbitrary_select': body['select'] = ['private']
    if fault == 'raw_filter': body['filter'] = 'arbitrary query'
    if fault == 'large_limit': body['limit'] = 102
    if fault == 'noncanonical_trace': body['trace'] = 'invented'
    def transport(request): sent.append(request); return SyntheticTraceReply.response({})
    with m.readback_client(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(AssertionError): client.request('GET' if fault == 'get_method' else 'POST', m.READBACK_URL, json=body)
    assert not sent


def test_readback_max_two_pages_refuses_fragmentation_without_third_request(tmp_path):
    import httpx
    m = module(); sent = []
    def transport(request):
        sent.append(request)
        row = copy.deepcopy(trace_sample()[0]); row['id'] = uid(50 + len(sent))
        return SyntheticTraceReply.response({'runs': [row], 'cursors': {'next': 'opaque-' + str(len(sent))}})
    artifact = tmp_path / 'pages.json'
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(transport), artifact=artifact)
    assert len(sent) == 2
    saved = json.loads(artifact.read_text())
    assert saved['status'] == 'failed' and len(saved['pages']) == 2


def test_readback_byte_budget_spans_both_pages():
    import httpx
    m = module(); sent, reads = [], []
    class SecondPage(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(1000): reads.append(i); yield b'x' * 4096
        def close(self): reads.append('closed')
    first = {'runs': [{'id': uid(1), 'trace_id': uid(1), 'source_content': 'x' * 1200000}], 'cursors': {'next': 'opaque'}}
    def transport(request):
        sent.append(request)
        if len(sent) == 1: return SyntheticTraceReply.response(first)
        return httpx.Response(200, stream=SecondPage())
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(transport))
    assert len(sent) == 2 and len([i for i in reads if type(i) is int]) < 200 and 'closed' in reads


def test_readback_encoded_body_is_rejected_without_decoding_or_reading():
    import httpx
    m = module(); reads = []
    class Encoded(httpx.SyncByteStream):
        def __iter__(self): reads.append('read'); yield b'not-an-accepted-encoding'
        def close(self): reads.append('closed')
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(
        lambda request: httpx.Response(200, headers={'Content-Encoding': 'gzip'}, stream=Encoded())))
    assert reads == ['closed']


def test_readback_unsupported_timer_context_fails_before_credential_transport(monkeypatch):
    import httpx
    m = module(); sent = []
    monkeypatch.setattr(m.threading, 'current_thread', lambda: object())
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(
        lambda request: sent.append(request)))
    assert not sent


def test_readback_blocked_read_aggregate_callback_closes_and_restores_timer():
    import httpx
    m = module(); reads = []
    class Blocked(httpx.SyncByteStream):
        def __iter__(self):
            reads.append('read')
            m.signal.getsignal(m.signal.SIGALRM)(m.signal.SIGALRM, None)
            yield b'{}'
        def close(self): reads.append('closed')
    with pytest.raises(m.HarnessFailure): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(
        lambda request: httpx.Response(200, stream=Blocked())))
    assert reads == ['read', 'closed'] and m.signal.getitimer(m.signal.ITIMER_REAL) == (0., 0.)


def test_readback_cannot_succeed_when_final_collection_step_crosses_deadline(monkeypatch, tmp_path):
    import httpx
    m = module(); ticks = [0.]
    monkeypatch.setattr(m.time, 'monotonic', lambda: ticks[0])
    save = m.save_private
    def delayed_save(path, value, **kwargs):
        save(path, value, **kwargs)
        if value.get('status') == 'complete': ticks[0] = 21.
    monkeypatch.setattr(m, 'save_private', delayed_save)
    with pytest.raises((AssertionError, m.HarnessFailure)): m.read_private_trace(uid(1), 'control-flow-only-placeholder',
        transport=httpx.MockTransport(lambda request: SyntheticTraceReply.response({'runs': trace_sample(), 'cursors': {'next': None}})),
        artifact=tmp_path / 'pages.json')
    assert json.loads((tmp_path / 'pages.json').read_text())['status'] == 'failed'


def service_trace_sample():
    """Synthetic M11 rows with the locally observed M08 service envelope shape.

    No private record values or source text are copied. This fixture checks wire
    schema only and never establishes an actual M11 private trace or science.
    """
    from urllib.parse import urlencode
    rows = trace_sample()
    for row in rows:
        row.update(inputs=None, outputs=None, inputs_preview=None, outputs_preview=None,
                   execution_order=1, serialized=None, manifest_id=None, manifest_s3_id=None,
                   events=[], tags=[], inputs_s3_urls=None, outputs_s3_urls=None, s3_urls=None,
                   trace_min_start_time=None, trace_max_start_time=None, status='success',
                   child_run_ids=None, direct_child_run_ids=None, parent_run_ids=[uid(1)] if row['parent_run_id'] else [],
                   feedback_stats=None, reference_example_id=None, total_tokens=0, prompt_tokens=0, completion_tokens=0,
                   prompt_token_details=None, completion_token_details=None, total_cost=None, prompt_cost=None,
                   completion_cost=None, prompt_cost_details=None, completion_cost_details=None, price_model_id=None,
                   first_token_time=None, messages=None, session_id=uid(51), last_queued_at=None, in_dataset=False,
                   share_token=None, trace_tier=None, trace_first_received_at=None, ttl_seconds=None,
                   trace_upgrade=False, reference_dataset_id=None, thread_id=None)
        row['run_type'] = 'chain' if row['id'] == uid(1) else 'tool'
        row['dotted_order'] = '20261104T100000000000Z' + row['id']
        row['app_path'] = '/o/' + uid(50) + '/projects/p/' + uid(51) + '/r/' + row['id'] + '?' + urlencode(
            {'trace_id': row['trace_id'], 'start_time': row['start_time']})
    return rows


def test_observed_service_envelope_shape_is_accepted_as_synthetic_schema_only():
    import httpx
    m = module()
    page = {'runs': service_trace_sample(), 'cursors': {'next': None, 'prev': None},
            'search_cursors': None, 'parsed_query': None}
    rows = m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(
        lambda request: SyntheticTraceReply.response(page)))
    assert rows == page['runs']
    assert m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])['scope'] == 'private_trace_readback'


@pytest.mark.parametrize('field', ['inputs_preview', 'outputs_preview', 'messages', 'inputs_s3_urls', 'outputs_s3_urls'])
def test_service_content_previews_and_blob_pointers_cannot_hide_source(field):
    m = module()
    for value in ('Unlisted private source', {'url': 'https://private.invalid/source'}, ['Unlisted private source'], 0, False):
        rows = service_trace_sample(); rows[1][field] = value
        with pytest.raises(AssertionError): m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


@pytest.mark.parametrize('field', ['inputs_preview', 'outputs_preview', 'messages', 'inputs_s3_urls', 'outputs_s3_urls'])
def test_service_empty_content_encodings_are_explicitly_allowed(field):
    m = module()
    for value in (None, '', '{}', [], {}):
        rows = service_trace_sample(); rows[1][field] = value
        assert m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])['scope'] == 'private_trace_readback'


@pytest.mark.parametrize('field,value', [('execution_order', 'Private prose'), ('execution_order', True), ('execution_order', -1),
    ('manifest_s3_id', 'Private prose'), ('price_model_id', 'Private prose'), ('reference_dataset_id', 'Private prose'),
    ('thread_id', 'Private prose'), ('trace_min_start_time', 'Private prose'), ('trace_max_start_time', 'Private prose'),
    ('trace_first_received_at', 'Private prose'), ('last_queued_at', 'Private prose'), ('ttl_seconds', 'Private prose'),
    ('ttl_seconds', True), ('trace_upgrade', 'Private prose'), ('trace_upgrade', 1), ('trace_tier', 'Private prose'),
    ('direct_child_run_ids', ['Private prose']), ('share_token', uid(99))])
def test_service_operational_fields_have_closed_types_and_remain_unshared(field, value):
    rows = service_trace_sample(); rows[1][field] = value
    with pytest.raises(AssertionError): module().verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


@pytest.mark.parametrize('fault', ['foreign_trace_query', 'foreign_time_query', 'unknown_query', 'duplicate_query'])
def test_service_app_path_query_is_bound_to_the_returned_row(fault):
    from urllib.parse import urlencode
    rows = service_trace_sample(); row = rows[1]
    base = row['app_path'].split('?')[0]
    query = {'trace_id': row['trace_id'], 'start_time': row['start_time']}
    if fault == 'foreign_trace_query': query['trace_id'] = uid(99)
    if fault == 'foreign_time_query': query['start_time'] = '2026-11-04T11:00:00Z'
    if fault == 'unknown_query': query['text'] = 'Private source'
    row['app_path'] = base + '?' + urlencode(query)
    if fault == 'duplicate_query': row['app_path'] += '&trace_id=' + uid(99)
    with pytest.raises(AssertionError): module().verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


@pytest.mark.parametrize('field', ['parsed_query', 'search_cursors'])
def test_optional_service_search_metadata_must_be_explicitly_null(field):
    import httpx
    m = module()
    page = {'runs': trace_sample(), field: {'raw': 'Private source'}}
    with pytest.raises(AssertionError): m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(
        lambda request: SyntheticTraceReply.response(page)))


def test_per_page_limit_100_keeps_total_101_overflow_detection():
    import httpx
    m = module(); requests = []
    rows = [{'id': uid(1000 + i), 'trace_id': uid(1)} for i in range(101)]
    pages = [{'runs': rows[:100], 'cursors': {'next': 'opaque-next'}}, {'runs': rows[100:], 'cursors': {'next': None}}]
    def transport(request):
        requests.append(json.loads(request.content)); return SyntheticTraceReply.response(pages[len(requests)-1])
    assert m.read_private_trace(uid(1), 'control-flow-only-placeholder', transport=httpx.MockTransport(transport)) == rows
    assert [request['limit'] for request in requests] == [100, 1]
    with pytest.raises(AssertionError): m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


def test_raw_service_naive_utc_times_match_documented_sdk_normalization():
    from urllib.parse import urlencode
    m = module(); rows = service_trace_sample()
    for row in rows:
        row['start_time'] = row['start_time'].removesuffix('Z')
        row['end_time'] = row['end_time'].removesuffix('Z')
        row['app_path'] = row['app_path'].split('?')[0] + '?' + urlencode({'trace_id': row['trace_id'], 'start_time': row['start_time']})
    assert m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])['scope'] == 'private_trace_readback'


@pytest.mark.parametrize('value', ['Private prose', '2026-11-04', '2026-11-04T10:00:00+01:00', '2026-13-04T10:00:00', '2026-11-04T10:00:00 PRIVATE'])
def test_service_time_normalization_cannot_accept_prose_or_non_utc_offsets(value):
    rows = service_trace_sample(); rows[1]['start_time'] = value
    with pytest.raises(AssertionError): module().verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])


def ownership_adapter(created_at):
    """Actual owned-draft projection with synthetic DB rows; no connection."""
    from types import SimpleNamespace
    m = module(); adapter = object.__new__(m.ActualLocal)
    adapter.settings = SimpleNamespace(workspace_id=UUID(int=41))
    class Rows:
        def fetchall(self): return [{'id': UUID(int=6), 'workflow_run_id': UUID(int=1), 'created_at': created_at}]
    class ReadOnlyConnectionDouble:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def execute(self, sql, params):
            assert 'workspace_id=%s AND workflow_run_id=%s' in sql
            assert params == (UUID(int=41), uid(1))
            return Rows()
    adapter.connection = ReadOnlyConnectionDouble
    return m, adapter


def test_owned_draft_database_offset_is_projected_to_utc_without_changing_instant():
    from datetime import timedelta
    created = datetime(2026, 11, 4, 10, 5, 3, 91724, tzinfo=timezone(timedelta(hours=-5)))
    m, adapter = ownership_adapter(created)
    owned = adapter.owned_draft(uid(1))
    assert owned['created_at'] == '2026-11-04T15:05:03.091724+00:00'
    assert m.checker.timestamp(owned['created_at']) > m.checker.timestamp('2026-11-04T15:04:58.441712Z')
    assert m.checker.timestamp(owned['created_at']) == created


def test_owned_draft_naive_database_timestamp_is_rejected():
    _, adapter = ownership_adapter(datetime(2026, 11, 4, 10, 5, 3))
    with pytest.raises(AssertionError): adapter.owned_draft(uid(1))


def synthetic_completed_readback():
    """Independent source/recovery fixtures, never an actual accepted run."""
    m = module()
    spec = importlib.util.spec_from_file_location('synthetic_post_terminal', ROOT / 'services/api/tests/test_m11_smoke.py')
    samples = importlib.util.module_from_spec(spec); spec.loader.exec_module(samples)
    before, _ = samples.recovery_sample()
    before['run'].update(status='running', resume_allowed=False)
    final = copy.deepcopy(before)
    run, evidence, context, details = samples.evidence_sample()
    _, events = terminal_history()
    run['progress']['last_event_seq'] = len(events)
    final['run'] = run
    final['checkpoint_id'] = uid(46)
    final['checkpoint_state'].update(context_id=uid(5), draft_id=uid(6), assessment_id=uid(7))
    for operation, amount in [('rerank', .001), ('extract', .003), ('draft', .003), ('support', .003)]:
        final['calls'].append({'operation': operation, 'revision': 1, 'request_hash': 'c' * 64, 'state': 'received',
            'response_ref': uid(100 + len(final['calls'])), 'response_hash': 'd' * 64, 'submission_count': 1,
            'reserved_usd': 0, 'estimated_usd': amount, 'uncertain_usd': 0})
    final['budget'].update(reserved_usd=0, settled_usd=.01002)
    run['usage'].update(new_estimated_usd=.01002, reserved_usd=0)
    final['evidence_ids'] = [uid(15)]; final['citation_ids'] = [uid(17)]
    report = m.new_report(uid(2)); report['status'] = 'failed'
    chunk = next(iter(details))
    search = {'id': uid(4), 'snapshot_id': uid(2), 'query_hash': 'b' * 64, 'filters': report['cases']['source_grounded']['payload']['filters'],
        'parameters': {'dense_top_k': 40, 'lexical_top_k': 40, 'fused_top_k': 80, 'rrf_k': 60},
        'branches': {'dense': {'status': 'succeeded', 'hits': [{'chunk_id': chunk, 'rank': 1, 'score': .8}]},
                     'lexical': {'status': 'succeeded', 'hits': [{'chunk_id': chunk, 'rank': 1, 'score': .4}]}},
        'candidate_count': 1, 'results': [{'chunk_id': chunk, 'rank': 1, 'score': 2 / 61, 'dense_rank': 1, 'lexical_rank': 1,
                                        'dense_score': .8, 'lexical_score': .4}]}
    scope = {'eligible_chunk_ids': [chunk], 'scope_hash': 'e' * 64,
             'branch_scope_hashes': {'dense': 'e' * 64, 'lexical': 'e' * 64}}
    case = report['cases']['source_grounded']
    case.update(run_id=uid(1), phase='resumed_worker_submitted', before_termination=before, final_audit=copy.deepcopy(final),
                retrieval_before_termination=search, frozen_retrieval_scope=scope)
    overlap = {'run_id': uid(1), 'assessment_id': uid(7), 'evidence_registry_snapshot_id': uid(3),
               'coverage': 'not_assessable', 'status': 'not_assessed', 'results': [], 'warnings': []}
    reads = []
    class ReadOnlyAdapterDouble:
        def capture(self, identity): reads.append('capture'); assert identity == uid(1); return copy.deepcopy(final)
        def get_run(self, identity): reads.append('get_run'); return copy.deepcopy(run)
        def find_admitted(self, key): reads.append(('lookup', key)); return None
        def search(self, identity): reads.append('search'); return copy.deepcopy(search)
        def owned_draft(self, identity):
            reads.append('owned_draft'); return {'id': uid(6), 'workflow_run_id': uid(1), 'created_at': '2026-11-03T10:00:03Z'}
        def evidence(self, identity): reads.append('evidence'); return copy.deepcopy(evidence)
        def sources(self, identity): reads.append('sources'); return copy.deepcopy(context), copy.deepcopy(details)
        def source_pins(self, identity): reads.append('source_pins'); return samples.source_pins_sample()
        def overlap(self, identity): reads.append('overlap'); return copy.deepcopy(overlap)
        def events(self, identity, *, run): reads.append('events'); return copy.deepcopy(events)
        def cache_attribution(self, identity): reads.append('cache'); return []
        def trace(self, *args): reads.append('private_trace_read'); return {'scope': 'CONTROL_FLOW_ONLY_trace_readback'}
        def __getattr__(self, name):
            if name in ('create', 'start_worker', 'wait_barrier', 'kill_worker', 'recover', 'resume', 'worker_once', 'cancel'):
                pytest.fail('Read-only source acceptance attempted mutation: ' + name)
            raise AttributeError(name)
    return m, report, final, ReadOnlyAdapterDouble(), reads


def test_postterminal_source_readback_has_no_admission_worker_or_resume_effect(tmp_path):
    m, report, final, adapter, reads = synthetic_completed_readback()
    original = tmp_path / 'original-failed.json'
    original.write_text(json.dumps(report, sort_keys=True)); original_bytes = original.read_bytes()
    target = tmp_path / 'new-controlled-copy.json'
    harness = m.Harness(adapter, target, copy.deepcopy(report))
    harness.source_readback(harness.report['cases']['source_grounded'])
    assert harness.report['cases']['source_grounded']['phase'] == 'verified'
    assert harness.report['status'] == 'failed'  # source-only readback cannot claim all acceptance passed
    assert original.read_bytes() == original_bytes and target.exists()
    assert reads == ['capture', 'search', 'owned_draft', 'evidence', 'sources', 'source_pins', 'overlap', 'events', 'cache', 'private_trace_read']


@pytest.mark.parametrize('fault', ['foreign_run', 'nonterminal', 'repeated_paid_work', 'new_citation', 'changed_deadline'])
def test_postterminal_readback_rejects_changed_source_without_mutations(tmp_path, fault):
    m, report, final, adapter, reads = synthetic_completed_readback()
    if fault == 'foreign_run': final['run']['run_id'] = uid(99)
    if fault == 'nonterminal': final['run']['status'] = 'running'
    if fault == 'repeated_paid_work': final['calls'][0]['submission_count'] = 2
    if fault == 'new_citation': final['citation_ids'].append(uid(999))
    if fault == 'changed_deadline': final['run']['deadline_at'] = '2026-11-03T10:03:01Z'
    harness = m.Harness(adapter, tmp_path / 'new.json', report)
    with pytest.raises(AssertionError): harness.source_readback(report['cases']['source_grounded'])
    assert reads == ['capture'] and not (tmp_path / 'new.json').exists()


def test_prepared_tail_validation_is_read_only_and_preserves_original_keys(tmp_path):
    m, report, final, adapter, reads = synthetic_completed_readback()
    unchanged = copy.deepcopy(report)
    result = m.validate_tail_prepared(adapter, report)
    assert result == {'scope': 'prepared_tail_readonly_validation', 'source_run_id': uid(1), 'unbound_tail_keys': 2}
    assert report == unchanged
    assert reads == ['get_run', ('lookup', report['cases']['queued_cancel']['create_key']), ('lookup', report['cases']['empty_scope']['create_key'])]


@pytest.mark.parametrize('fault', ['already_submitted', 'already_bound_run', 'bound_key', 'source_key_reuse', 'changed_payload', 'source_nonterminal', 'source_foreign'])
def test_prepared_tail_validation_rejects_ambiguity_before_any_write(tmp_path, fault):
    m, report, final, adapter, reads = synthetic_completed_readback()
    if fault == 'already_submitted': report['cases']['queued_cancel']['phase'] = 'create_submitted'
    if fault == 'already_bound_run': report['cases']['empty_scope']['run_id'] = uid(99)
    if fault == 'bound_key': adapter.find_admitted = lambda key: uid(99)
    if fault == 'source_key_reuse': report['cases']['queued_cancel']['create_key'] = report['cases']['source_grounded']['create_key']
    if fault == 'changed_payload': report['cases']['empty_scope']['payload']['question'] = 'Changed frozen input'
    if fault == 'source_nonterminal': final['run']['status'] = 'running'
    if fault == 'source_foreign': final['run']['run_id'] = uid(99)
    with pytest.raises(AssertionError): m.validate_tail_prepared(adapter, report)
    assert not list(tmp_path.iterdir())


def source_pin_adapter(fault=None):
    from types import SimpleNamespace
    m = module(); adapter = object.__new__(m.ActualLocal)
    adapter.settings = SimpleNamespace(workspace_id=UUID(int=41))
    row = {'corpus_snapshot_id': UUID(int=2), 'dense_snapshot_id': UUID(int=40),
           'scope': {'parent': {'id': uid(40), 'members': [{'document_id': uid(10), 'version_id': uid(11),
                   'metadata_revision_id': uid(12), 'chunk_set_id': uid(19), 'coverage': 'full_text'}]}}}
    if fault == 'wrong_parent': row['scope']['parent']['id'] = uid(99)
    if fault == 'missing_parent': row['scope'] = {}
    if fault == 'duplicate_member': row['scope']['parent']['members'] *= 2
    if fault == 'bad_metadata': row['scope']['parent']['members'][0]['metadata_revision_id'] = 'invented'
    if fault == 'many_members': row['scope']['parent']['members'] *= 101
    class Rows:
        def fetchone(self): return copy.deepcopy(row)
    class ReadOnlyConnectionDouble:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def execute(self, sql, params):
            assert 'hybrid_snapshots' in sql and 'h.workspace_id=r.workspace_id' in sql
            assert 'r.workspace_id=%s AND r.id=%s' in sql
            assert params == (UUID(int=41), uid(1))
            return Rows()
    adapter.connection = ReadOnlyConnectionDouble
    return m, adapter


def test_source_pins_use_original_frozen_members_and_same_workspace_hybrid_parent():
    _, adapter = source_pin_adapter()
    assert adapter.source_pins(uid(1)) == {'run_id': uid(1), 'corpus_snapshot_id': uid(2), 'dense_snapshot_id': uid(40),
        'members': [{'document_id': uid(10), 'version_id': uid(11), 'metadata_revision_id': uid(12), 'chunk_set_id': uid(19)}]}


@pytest.mark.parametrize('fault', ['wrong_parent', 'missing_parent', 'duplicate_member', 'bad_metadata', 'many_members'])
def test_invalid_authoritative_source_pin_projection_is_rejected(fault):
    _, adapter = source_pin_adapter(fault)
    with pytest.raises(AssertionError): adapter.source_pins(uid(1))


@pytest.mark.parametrize('fault', ['root_wrong', 'stage_wrong', 'provider_wrong', 'reparented', 'missing_one', 'missing_all',
    'bool', 'float', 'prose', 'negative', 'over_bound', 'unknown_service_depth_key'])
def test_service_run_depth_is_exactly_bound_to_every_parent_chain(fault):
    m, rows, expected = complete_expected_trace()
    stage = next(row for row in rows if row['name'] == 'retrieve_dense')
    provider = next(row for row in rows if row['name'] == 'support')
    root = next(row for row in rows if row['parent_run_id'] is None)
    if fault == 'root_wrong': root['extra']['metadata']['ls_run_depth'] = 1
    if fault == 'stage_wrong': stage['extra']['metadata']['ls_run_depth'] = 2
    if fault == 'provider_wrong': provider['extra']['metadata']['ls_run_depth'] = 1
    if fault == 'reparented': provider['parent_run_id'] = root['id']
    if fault == 'missing_one': del stage['extra']['metadata']['ls_run_depth']
    if fault == 'missing_all':
        for row in rows: del row['extra']['metadata']['ls_run_depth']
    if fault == 'bool': stage['extra']['metadata']['ls_run_depth'] = True
    if fault == 'float': stage['extra']['metadata']['ls_run_depth'] = 1.0
    if fault == 'prose': stage['extra']['metadata']['ls_run_depth'] = 'Private source'
    if fault == 'negative': stage['extra']['metadata']['ls_run_depth'] = -1
    if fault == 'over_bound': stage['extra']['metadata']['ls_run_depth'] = 100
    if fault == 'unknown_service_depth_key': stage['extra']['metadata']['ls_run_depth_extra'] = 1
    # No expected-node shortcut: even a complete canonical-name tree must bind
    # the independently observed server depth to its actual ancestry.
    with pytest.raises(AssertionError): m.verify_trace_rows(rows, trace_id=uid(1), run_id=uid(2), forbidden=[])
