"""Operator acceptance admission tests; no database or provider calls."""
import fcntl
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from hashlib import sha256
from uuid import uuid4
import pytest

SCRIPT = Path(__file__).resolve().parents[3] / 'scripts/m16_acceptance.py'


def load_script(name='m16_acceptance.py'):
    spec = importlib.util.spec_from_file_location(name.removesuffix('.py'), SCRIPT.with_name(name))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invoke(tmp_path, report, *extra):
    return subprocess.run(
        [sys.executable, str(SCRIPT), '--checkout', str(tmp_path / 'absent-checkout'),
         '--report', str(report), '--workspace-id', str(uuid4()),
         '--prior-project-spend-usd', '0', *extra],
        env={name: os.environ[name] for name in ('PATH', 'HOME') if name in os.environ},
        capture_output=True, text=True, timeout=5,
    )


def test_inspection_never_reexecutes_an_existing_attempt(tmp_path):
    report = tmp_path / 'prior.json'
    original = json.dumps({'phase': 'worker_submitted', 'workspace_id': str(uuid4())}).encode()
    report.write_bytes(original)
    result = invoke(tmp_path, report, '--execute')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['mode'] == 'inspection_only'
    assert report.read_bytes() == original
    assert sorted(p.name for p in tmp_path.iterdir()) == ['prior.json']


def test_fresh_attempt_requires_explicit_execution_and_creates_no_state(tmp_path):
    result = invoke(tmp_path, tmp_path / 'new.json')
    assert result.returncode == 1
    assert 'NO_AUTOMATIC_RETRY' in result.stderr
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize('name', ['m16_acceptance.py', 'm16_launch_acceptance.py'])
def test_optimized_python_refuses_before_admission_or_side_effects(tmp_path, name):
    result = subprocess.run([sys.executable, '-O', str(SCRIPT.with_name(name))],
                            cwd=tmp_path, capture_output=True, text=True, timeout=5)
    assert result.returncode == 1
    assert 'OPTIMIZED_EXECUTION_DISABLED' in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_zero_citations_cannot_satisfy_the_citation_walkthrough():
    module = load_script()
    cases = {'paper': {'citation_checks': []}, 'enriched': {'citation_checks': [{'exact_quote': True}]}}
    result = module.citation_coverage(cases)
    assert result == {'counts': {'paper': 0, 'enriched': 1}, 'unexercised': ['paper'], 'status': 'incomplete'}
    cases['paper']['citation_checks'] = [{'exact_quote': True}]
    assert module.citation_coverage(cases)['status'] == 'passed'


@pytest.fixture
def failed_acquisition(tmp_path):
    checkout = tmp_path / '.local/m16-clean/archive/repo'
    checkout.mkdir(parents=True)
    parent = tmp_path / '.local/m16-clean-live.json'
    launch = parent.with_name('m16-clean-launch.json')
    workspace, document, job = (str(uuid4()) for _ in range(3))
    path = '/api/v1/jobs/' + job

    def received(method, path, status, response, body=None, key=None):
        return dict(phase='received', method=method, path=path, status=status, response=response, body=body, key=key)

    failure = dict(id=job, document_id=document, status='failed', stage='received', attempt=1, max_attempts=3,
                   retryable=True, error_code='FETCH_FAILED', version_id=None, duplicate=False,
                   trace_delivery_status='disabled', trace_id=str(uuid4()), events=[
                       dict(stage='validate', status='succeeded', error_code=None),
                       dict(stage='acquire', status='failed', error_code='FETCH_FAILED'),
                   ])
    report = dict(schema_version='m16-clean-live-private-v1', workspace_id=workspace, checkout=str(checkout),
                  phase='import_submitted', document_id=document, job_id=job, prior_project_spend_usd=0,
                  tracing='disabled', human_review=False, new_max_known_reservations_usd=1.5, operations={
                      'empty_library': received('GET', '/api/v1/documents', 200, {'items': [], 'next_cursor': None}),
                      'import': received('POST', '/api/v1/documents', 202, dict(document_id=document, job_id=job,
                          status='received', status_url=path, reused_request=False),
                          {'kind': 'preset', 'preset_id': 'hsd17b13-first'}, str(uuid4())),
                      'import_job': received('GET', path, 200, failure),
                  }, cases={})
    launch.write_text(json.dumps(dict(workspace_id=workspace, checkout=str(checkout), prior_project_usd=0,
                                      max_new_known_reservations_usd=1.5)))
    launch.chmod(0o600)
    return parent, launch, checkout, report, failure


def write_approved_parent(module, monkeypatch, fixture):
    parent, launch, _, report, _ = fixture
    parent.write_text(json.dumps(report))
    parent.chmod(0o600)
    monkeypatch.setattr(module, 'APPROVED_PARENT_SHA256', sha256(parent.read_bytes()).hexdigest())
    monkeypatch.setattr(module, 'APPROVED_LAUNCH_SHA256', sha256(launch.read_bytes()).hexdigest())


def test_continuation_binds_exact_parent_job_and_checkout(failed_acquisition, monkeypatch):
    module = load_script()
    parent, _, checkout, report, job = failed_acquisition
    write_approved_parent(module, monkeypatch, failed_acquisition)
    binding, failure = module.load_continuation(parent, checkout)
    assert failure == job
    assert binding['parent_sha256'] == sha256(parent.read_bytes()).hexdigest()
    assert binding['workspace_id'] == report['workspace_id']
    assert binding['job_id'] == job['id'] and binding['document_id'] == job['document_id']
    assert binding['artifact_root'] == str(checkout / '.local/acceptance-artifacts')
    with pytest.raises(AssertionError):
        module.load_continuation(parent, checkout.parent / 'different')
    parent.write_bytes(parent.read_bytes() + b'\n')
    with pytest.raises(AssertionError):
        module.load_continuation(parent, checkout)


@pytest.mark.parametrize('alteration', ['submitted', 'extra_operation', 'uncertain', 'downstream', 'retry_used'])
def test_continuation_rejects_parent_with_work_beyond_failed_acquisition(failed_acquisition, monkeypatch, alteration):
    module = load_script()
    parent, _, checkout, report, failure = failed_acquisition
    if alteration == 'submitted':
        report['operations']['import_job']['phase'] = 'submitted'
    elif alteration == 'extra_operation':
        report['operations']['paid'] = {'phase': 'received'}
    elif alteration == 'uncertain':
        failure['events'][-1]['status'] = 'running'
    elif alteration == 'downstream':
        report['cases']['paper'] = {'phase': 'worker_submitted'}
    else:
        failure['attempt'] = 2
    write_approved_parent(module, monkeypatch, failed_acquisition)
    with pytest.raises(AssertionError):
        module.load_continuation(parent, checkout)


@pytest.mark.parametrize('files', [('continuation.claim.json',), ('continuation.json',), ('continuation.log',)])
def test_reentering_continuation_is_inspection_only(failed_acquisition, monkeypatch, capsys, files):
    parent, _, checkout, report, _ = failed_acquisition
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    module = load_script('m16_launch_acceptance.py')
    monkeypatch.setattr(module, 'ROOT', parent.parent.parent)
    parent.write_text(json.dumps(report))
    for suffix in files:
        parent.with_suffix('.' + suffix).write_text(json.dumps(report))
    before = {p: p.read_bytes() for p in parent.parent.iterdir() if p.is_file()}
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), str(checkout), '--continue-failed-acquisition', '--execute'])
    module.main()
    assert json.loads(capsys.readouterr().out)['mode'] == 'inspection_only'
    assert {p: p.read_bytes() for p in parent.parent.iterdir() if p.is_file()} == before


@pytest.mark.parametrize('already_has_log', [False, True])
def test_direct_child_continuation_cannot_enter_using_caller_budget(failed_acquisition, monkeypatch, capsys, already_has_log):
    module = load_script()
    parent, _, checkout, report, _ = failed_acquisition
    write_approved_parent(module, monkeypatch, failed_acquisition)
    monkeypatch.setattr(module, 'ROOT', parent.parent.parent)
    if already_has_log:
        parent.with_suffix('.continuation.log').write_text('prior launch stopped')
    before = {p: p.read_bytes() for p in parent.parent.iterdir() if p.is_file()}
    monkeypatch.setattr(sys, 'argv', [str(SCRIPT), '--checkout', str(checkout), '--report', str(parent),
        '--workspace-id', report['workspace_id'], '--prior-project-spend-usd', '0',
        '--continue-failed-acquisition', '--execute'])
    module.main()
    assert json.loads(capsys.readouterr().out)['mode'] == 'inspection_only'
    assert {p: p.read_bytes() for p in parent.parent.iterdir() if p.is_file()} == before


@pytest.mark.parametrize('locked', [False, True])
def test_handoff_requires_an_active_launch_lock(tmp_path, locked):
    log = tmp_path / 'continuation.log'
    read_fd, write_fd = os.pipe()
    with os.fdopen(write_fd, 'w') as sender:
        json.dump({'prior_project_spend_usd': 1.25}, sender)
    command = [sys.executable, '-c',
        'import sys, json; from pathlib import Path; sys.path.insert(0, sys.argv[1]); '
        'from m16_acceptance import read_launch_handoff; '
        'print(json.dumps(read_launch_handoff(int(sys.argv[2]), Path(sys.argv[3]))))',
        str(SCRIPT.parent), str(read_fd), str(log)]
    with os.fdopen(read_fd, 'rb'), os.fdopen(os.open(log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as output:
        if locked:
            fcntl.flock(output, fcntl.LOCK_EX | fcntl.LOCK_NB)
        completed = subprocess.run(command, pass_fds=(read_fd,), stdout=output, stderr=subprocess.PIPE, text=True, timeout=5)
    if locked:
        assert completed.returncode == 0, completed.stderr
        assert json.loads(log.read_bytes()) == {'prior_project_spend_usd': 1.25}
    else:
        assert completed.returncode != 0
        assert 'Missing active launcher lock' in completed.stderr
        assert log.read_bytes() == b''
