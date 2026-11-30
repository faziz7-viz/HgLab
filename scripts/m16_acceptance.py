"""One-shot operator acceptance from an explicit clean checkout and isolated workspace.

Never resumes or repeats a paid call automatically. Existing report is read-only.
Credentials arrive only in the process environment. All work is local/private.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4

QUESTION = 'Which genetic model was described as most robust for predicting advanced and significant fibrosis when added to well-known clinical factors?'
ROOT = Path(__file__).resolve().parents[1]
PARENT_REPORT = 'm16-clean-live.json'
APPROVED_PARENT_SHA256 = '782b003042fa5485c1150be90ba9a0fe9aff6b09dde78b01b713e651dc831ab8'
APPROVED_LAUNCH_SHA256 = '03cabf9425d21b775f4c2fb43d05dd4e4a7b5a9608ae3d6175ea208d0d4725b2'


def continuation_paths(parent):
    return (parent.with_suffix('.continuation.claim.json'), parent.with_suffix('.continuation.json'),
            parent.with_suffix('.continuation.log'))


def private_json(path, expected_sha256):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as source:
        info = os.fstat(source.fileno())
        assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077 == 0
        data = source.read(1_000_001)
    assert len(data) <= 1_000_000 and sha256(data).hexdigest() == expected_sha256
    return json.loads(data)


def load_continuation(parent, checkout):
    report = private_json(parent, APPROVED_PARENT_SHA256)
    launch = private_json(parent.with_name('m16-clean-launch.json'), APPROVED_LAUNCH_SHA256)
    workspace, document, job = (report[field] for field in ('workspace_id', 'document_id', 'job_id'))
    assert all(str(UUID(identity)) == identity for identity in (workspace, document, job))
    assert report['schema_version'] == 'm16-clean-live-private-v1' and report['phase'] == 'import_submitted'
    assert report['cases'] == {} and 'version_id' not in report and 'snapshot_id' not in report
    assert report['tracing'] == 'disabled' and report['human_review'] is False
    assert report['checkout'] == launch['checkout'] == str(checkout) and launch['workspace_id'] == workspace
    assert 0 <= report['prior_project_spend_usd'] == launch['prior_project_usd'] <= 3.5
    assert report['new_max_known_reservations_usd'] == launch['max_new_known_reservations_usd'] == 1.5
    path = '/api/v1/jobs/' + job
    operations = report['operations']
    assert list(operations) == ['empty_library', 'import', 'import_job']
    empty, imported, status = operations.values()
    assert all(op['phase'] == 'received' for op in operations.values())
    assert (empty['method'], empty['path'], empty['status'], empty['body'], empty['key']) == ('GET', '/api/v1/documents', 200, None, None)
    assert empty['response'] == {'items': [], 'next_cursor': None}
    assert (imported['method'], imported['path'], imported['status']) == ('POST', '/api/v1/documents', 202)
    assert str(UUID(imported['key'])) == imported['key'] and imported['body'] == {'kind': 'preset', 'preset_id': 'hsd17b13-first'}
    assert imported['response'] == dict(document_id=document, job_id=job, status='received', status_url=path, reused_request=False)
    assert (status['method'], status['path'], status['status'], status['body'], status['key']) == ('GET', path, 200, None, None)
    failure = status['response']
    assert (failure['id'], failure['document_id'], failure['status'], failure['stage'], failure['attempt'],
            failure['max_attempts'], failure['retryable'], failure['error_code'], failure['version_id'],
            failure['duplicate'], failure['trace_delivery_status']) == (
                job, document, 'failed', 'received', 1, 3, True, 'FETCH_FAILED', None, False, 'disabled')
    assert [(event['stage'], event['status'], event['error_code']) for event in failure['events']] == [
        ('validate', 'succeeded', None), ('acquire', 'failed', 'FETCH_FAILED')]
    binding = dict(parent_sha256=APPROVED_PARENT_SHA256, launch_sha256=APPROVED_LAUNCH_SHA256,
                   workspace_id=workspace, checkout=str(checkout), artifact_root=str(checkout / '.local/acceptance-artifacts'),
                   document_id=document, job_id=job, import_key=imported['key'])
    return binding, failure


def verify_empty_downstream(connection, binding, failure, artifact_hash, preset_input):
    workspace = binding['workspace_id']
    documents = connection.execute('SELECT id,state,latest_version_id,metadata_revision_id FROM documents '
        'WHERE workspace_id=%s LIMIT 2', (workspace,)).fetchall()
    assert documents == [(UUID(binding['document_id']), 'failed', None, None)]
    jobs = connection.execute('SELECT id,document_id,status,stage,attempt,retryable,error_code,version_id,trace_id,'
        'artifact_root_hash,checkpoint,payload,input_hash FROM ingestion_jobs WHERE workspace_id=%s LIMIT 2', (workspace,)).fetchall()
    payload = {'input': preset_input}
    input_hash = sha256(json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    assert jobs == [(UUID(binding['job_id']), UUID(binding['document_id']), 'failed', 'received', 1, True,
                     'FETCH_FAILED', None, UUID(failure['trace_id']), artifact_hash, {}, payload, input_hash)]
    request_keys = connection.execute('SELECT key,job_id,input_hash FROM ingestion_request_keys '
        'WHERE workspace_id=%s LIMIT 2', (workspace,)).fetchall()
    assert request_keys == [(binding['import_key'], UUID(binding['job_id']), input_hash)]
    roots = connection.execute('SELECT root_hash FROM source_artifact_roots WHERE workspace_id=%s LIMIT 2', (workspace,)).fetchall()
    assert roots == [(artifact_hash,)]
    for table in ('document_versions', 'document_metadata_revisions', 'source_spans', 'source_removals',
                  'chunk_sets', 'chunks', 'dense_snapshots', 'dense_searches', 'dense_vectors', 'dense_reservations',
                  'hybrid_snapshots', 'hybrid_searches', 'contexts', 'context_reservations', 'evidence_drafts',
                  'evidence_reservations', 'evidence_call_reservations', 'review_runs', 'review_call_journal',
                  'review_budget_envelopes', 'review_call_budgets', 'external_attempts', 'external_contexts', 'briefs'):
        assert connection.execute(f'SELECT 1 FROM {table} WHERE workspace_id=%s LIMIT 1', (workspace,)).fetchone() is None


def exclusive_file(path):
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def inspect_report(path, *, fallback=None):
    if os.path.lexists(path):
        try:
            prior = json.loads(path.read_bytes())
            phase, workspace = prior['phase'], prior['workspace_id']
        except (OSError, ValueError, KeyError):
            if fallback is None:
                raise
        else:
            print(json.dumps({'mode':'inspection_only','phase':phase,'workspace_id':workspace}))
            return
    print(json.dumps({'mode':'inspection_only','phase':fallback}))


def read_launch_handoff(fd, log):
    # The launcher passes a one-use anonymous pipe and a locked copy of its fresh log descriptor.
    assert fd > 2 and stat.S_ISFIFO(os.fstat(fd).st_mode)
    stdout = sys.stdout.fileno()
    log_info, stdout_info = log.lstat(), os.fstat(stdout)
    assert stat.S_ISREG(log_info.st_mode) and log_info.st_uid == os.getuid() and log_info.st_mode & 0o077 == 0
    assert (stdout_info.st_dev, stdout_info.st_ino) == (log_info.st_dev, log_info.st_ino)
    with os.fdopen(os.open(log, os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'wb') as probe:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fcntl.flock(stdout, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            raise AssertionError('Missing active launcher lock')
    try:
        os.set_blocking(fd, False)
        return json.loads(os.read(fd, 4096))
    finally:
        os.close(fd)


def now():
    return datetime.now(timezone.utc).isoformat()


def citation_coverage(cases):
    counts = {mode: len(cases[mode]['citation_checks']) for mode in ('paper', 'enriched')}
    unexercised = [mode for mode, count in counts.items() if not count]
    return {'counts': counts, 'unexercised': unexercised,
            'status': 'incomplete' if unexercised else 'passed'}


def save(path, value):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, prefix='.' + path.name + '.', delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(value, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--checkout', required=True, type=Path)
    parser.add_argument('--report', required=True, type=Path)
    parser.add_argument('--workspace-id', required=True, type=UUID)
    parser.add_argument('--prior-project-spend-usd', required=True, type=float)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--continue-failed-acquisition', action='store_true')
    parser.add_argument('--continuation-handoff-fd', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    checkout, output = args.checkout.resolve(), args.report.resolve()
    binding = None
    if args.continue_failed_acquisition:
        parent = ROOT / '.local' / PARENT_REPORT
        assert output == parent and checkout.is_relative_to(ROOT / '.local/m16-clean')
        marker, output, log = continuation_paths(parent)
        if os.path.lexists(marker) or os.path.lexists(output):
            return inspect_report(output, fallback='continuation_claimed')
        if args.continuation_handoff_fd is None:
            return inspect_report(output, fallback='continuation_requires_launcher')
        assert args.execute, 'Explicit continuation execution required'
        binding, parent_job = load_continuation(parent, checkout)
        assert str(args.workspace_id) == binding['workspace_id']
        handoff = read_launch_handoff(args.continuation_handoff_fd, log)
        assert handoff == dict(binding, prior_project_spend_usd=args.prior_project_spend_usd)
    elif output.exists():
        return inspect_report(output)
    assert args.execute, 'Explicit execution required'
    assert (checkout/'services/api/.venv/bin/python').is_file()
    assert not (checkout/'.env').exists()
    sys.path[:0] = [str(checkout/'services/api'), str(checkout/'scripts')]
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    from app.ingestion.service import IngestionService
    from app.ingestion.removal import RemovalService
    from app.retrieval.hybrid_service import HybridService
    import m15_smoke

    settings = Settings()
    assert settings.workspace_id == args.workspace_id
    assert str(settings.workspace_id) != '00000000-0000-4000-8000-000000000001'
    assert 0 <= args.prior_project_spend_usd <= 3.5  # two 0.25 reviews + <=1 dense index allowance
    assert settings.artifact_dir.resolve().is_relative_to(checkout)
    assert not settings.langsmith_enabled
    assert not settings.artifact_dir.exists() or not any(settings.artifact_dir.iterdir())
    import psycopg
    if binding:
        artifact_root = Path(binding['artifact_root'])
        assert settings.artifact_dir == artifact_root == artifact_root.resolve() and artifact_root.is_dir()
    else:
        with psycopg.connect(settings.database_url.get_secret_value(),connect_timeout=3,
                options='-c default_transaction_read_only=on -c statement_timeout=3000') as connection:
            assert connection.execute('SELECT 1 FROM ingestion_workspaces WHERE id=%s',
                                      (settings.workspace_id,)).fetchone() is None
    ingestion = IngestionService(settings)
    hybrid = HybridService(settings)
    report = dict(schema_version='m16-clean-live-private-v1', workspace_id=str(settings.workspace_id),
        phase='prepared', started_at=now(), checkout=str(checkout), tracing='disabled',
        prior_project_spend_usd=args.prior_project_spend_usd, new_max_known_reservations_usd=1.5,
        human_review=False, method='Fresh archived code/dependencies; isolated workspace; actual HTTP routes through in-process TestClient; real permitted acquisition, embeddings, vector store and review providers; targeted workers.',
        operations={}, cases={})
    if not binding:
        output.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        os.close(exclusive_file(output))
        save(output,report)
    test_client = TestClient(create_app(settings=settings, ingestion=ingestion, retrieval=hybrid.dense, hybrid=hybrid),
                             base_url='http://127.0.0.1:8000', headers={'Origin':'http://127.0.0.1:3000'})
    # The continuation uses the already initialized schema, so preflight does not run startup writes.
    with (closing(test_client) if binding else test_client) as client:
        def call(label, method, path, body=None, statuses=(200,201,202)):
            assert label not in report['operations']
            key = str(uuid4()) if method=='POST' else None
            op=dict(phase='submitted',method=method,path=path,body=body,key=key)
            report['operations'][label]=op; save(output,report)
            response=client.request(method,path,json=body,headers={'Idempotency-Key':key} if key else {})
            assert len(response.content)<=6_100_000
            value=response.json()
            op.update(phase='received',status=response.status_code,response=value); save(output,report)
            assert response.status_code in statuses, (label,response.status_code)
            return value

        if binding:
            path = '/api/v1/jobs/' + binding['job_id']
            fresh = client.get(path)
            assert fresh.status_code == 200 and fresh.json() == parent_job
            from app.context.budget import total
            from app.ingestion.catalog import first_source
            from psycopg.rows import dict_row
            artifact_hash = ingestion.artifacts.root_hash()
            with psycopg.connect(settings.database_url.get_secret_value(), connect_timeout=3,
                    options='-c default_transaction_read_only=on -c statement_timeout=3000') as connection:
                connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
                verify_empty_downstream(connection, binding, parent_job, artifact_hash, first_source().model_dump(mode='json'))
                with connection.cursor(row_factory=dict_row) as budget:
                    workspaces = budget.execute('SELECT id FROM ingestion_workspaces').fetchall()
                    observed = sum(total(budget, row['id']) for row in workspaces)
            assert 0 <= observed <= 3.5
            assert load_continuation(parent, checkout) == (binding, parent_job)
            claim = dict(binding, artifact_root_sha256=artifact_hash, claimed_at=now(),
                         prior_project_spend_usd=max(args.prior_project_spend_usd, observed))
            try:
                fd = exclusive_file(marker)
            except FileExistsError:
                return inspect_report(output, fallback='continuation_claimed')
            with os.fdopen(fd, 'w') as claimed:
                json.dump(claim, claimed, allow_nan=False)
                claimed.flush()
                os.fsync(claimed.fileno())
            os.close(exclusive_file(output))
            report.update(phase='continuation_prepared', continuation=claim, prior_project_spend_usd=claim['prior_project_spend_usd'],
                          document_id=binding['document_id'], job_id=binding['job_id'])
            report['operations']['pre_retry_job'] = dict(phase='received', method='GET', path=path, body=None,
                                                       key=None, status=200, response=parent_job)
            save(output, report)
            retried = call('retry_import', 'POST', path + '/retry', statuses=(200,))
            assert (retried['id'], retried['document_id'], retried['attempt'], retried['status']) == (
                binding['job_id'], binding['document_id'], 1, 'received')
            report['phase'] = 'import_retry_admitted'
            save(output, report)
            expected_attempt = 2
        else:
            assert call('empty_library','GET','/api/v1/documents')['items']==[]
            accepted=call('import','POST','/api/v1/documents',{'kind':'preset','preset_id':'hsd17b13-first'})
            report.update(phase='import_submitted',document_id=accepted['document_id'],job_id=accepted['job_id']);save(output,report)
            expected_attempt = 1
        assert ingestion.process_next()
        job=call('import_job','GET','/api/v1/jobs/'+report['job_id'])
        assert (job['status'], job['id'], job['document_id'], job['attempt']) == (
            'succeeded', report['job_id'], report['document_id'], expected_attempt)
        doc=report['document_id']=job['document_id']
        detail=call('source','GET','/api/v1/documents/'+doc)
        version=next(v for v in detail['versions'] if v['id']==job['version_id'])
        report['version_id']=version['id'];save(output,report)
        assert detail['document']['identity_status']=='verified'
        assert version['access_level']=='full_text' and version['rights_status']=='recorded'
        assert version['rights']['reuse_permitted'] and version['metadata']['pmid']=='34076851'
        observed=version['metadata_provenance']['rights']
        assert observed['status']=='recorded' and '4.0' in str(observed['observed_license_url'])
        chunks=call('chunks','POST',f'/api/v1/documents/{doc}/chunk-sets',{'version_id':version['id']})['chunk_set']
        assert chunks['chunk_count']>0
        first_chunk=call('first_chunk','GET',f'/api/v1/chunk-sets/{chunks["id"]}/chunks?limit=1')['items'][0]['id']
        chunk_detail=call('first_chunk_detail','GET','/api/v1/chunks/'+first_chunk)
        first_span=chunk_detail['source_excerpts'][0]['source_span_id']
        call('first_source_span','GET','/api/v1/sources/spans/'+first_span)
        dense=call('dense','POST','/api/v1/corpus-snapshots',{'chunk_set_ids':[chunks['id']]})['snapshot']
        assert hybrid.dense.process_snapshot(dense['id'])
        dense=call('dense_ready','GET','/api/v1/corpus-snapshots/'+dense['id'])
        assert dense['status']=='dense_ready'
        saved=call('hybrid','POST','/api/v1/hybrid/snapshots',{'dense_snapshot_id':dense['id']})['snapshot']
        assert hybrid.process_snapshot(saved['id'])
        saved=call('hybrid_ready','GET','/api/v1/hybrid/snapshots/'+saved['id'])
        assert saved['status']=='ready'
        report.update(phase='source_ready',snapshot_id=saved['id']);save(output,report)

        for mode in ('paper','enriched'):
            body=dict(question=QUESTION,corpus_snapshot_id=saved['id'],filters={},include_open_targets=mode=='enriched',
                      profile_id='papers-opentargets-m15-v1' if mode=='enriched' else 'papers-m11-v1')
            if mode=='enriched':
                body['external_scope']=dict(target_label='HSD17B13',phenotype_label='non-alcoholic fatty liver',
                    selected_target_id='ENSG00000170509',selected_phenotype_id='EFO_1001248')
            admitted=call(mode+'_admit','POST','/api/v1/runs',body)
            rid=admitted['run_id'];case={'run_id':rid,'phase':'worker_submitted'}
            report['cases'][mode]=case;save(output,report)
            log=output.with_suffix('.'+mode+'.worker.log')
            fd=os.open(log,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            with os.fdopen(fd,'wb') as out:
                result=subprocess.run([sys.executable,'-m','app.workflows.worker','--run-id',rid,'--once'],
                    cwd=checkout/'services/api',env=dict(os.environ),stdin=subprocess.DEVNULL,
                    stdout=out,stderr=subprocess.STDOUT,timeout=180,check=False)
            case['worker_exit']=result.returncode;save(output,report)
            case['run']=call(mode+'_run','GET','/api/v1/runs/'+rid)
            case['evidence']=call(mode+'_evidence','GET','/api/v1/runs/'+rid+'/evidence')
            case['overlap']=call(mode+'_overlap','GET','/api/v1/runs/'+rid+'/overlap')
            assert result.returncode==0 and case['run']['status'] in ('completed','degraded','insufficient')
            evidence=case['evidence'];assert evidence['availability']=='available'
            draft=evidence['draft'];case['citation_checks']=[]
            for i,citation in enumerate(draft['citations']):
                span=call(f'{mode}_span_{i}','GET','/api/v1/sources/spans/'+citation['source_span_id'])
                assert span['document_version_id']==citation['version_id']==version['id']
                assert span['raw_text'][citation['source_start']:citation['source_end']]==citation['quote']
                case['citation_checks'].append({'id':citation['id'],'source_span_id':citation['source_span_id'],
                    'quote_sha256':sha256(citation['quote'].encode()).hexdigest(),'exact_quote':True})
            claims=[{'claim_id':c['id'],'text':c['claim_text']} for c in draft['claims'] if c['verification_status']=='supported']
            brief=call(mode+'_brief','POST','/api/v1/briefs',dict(run_id=rid,claims=claims,notes='',acknowledge_partial=True))['brief']
            case['brief']=call(mode+'_verify','POST',f'/api/v1/briefs/{brief["id"]}/verify',
                               {'expected_revision_id':brief['revision_id']})['brief']
            brief=case['brief'];case['exports']={}
            for fmt in ('json','markdown'):
                exp=call(mode+'_export_'+fmt,'POST',f'/api/v1/briefs/{brief["id"]}/exports',
                    dict(expected_revision_id=brief['revision_id'],format=fmt,mode='verified' if brief['status']=='verified' else 'draft'))['export']
                assert sha256(exp['content'].encode()).hexdigest()==exp['content_sha256']
                case['exports'][fmt]=exp
            case['phase']='collected';save(output,report)
        paper,enriched=(report['cases'][x] for x in ('paper','enriched'))
        report['citation_walkthrough'] = citation_coverage(report['cases'])
        report['comparison']=m15_smoke.compare_runs(paper['run'],paper['evidence'],enriched['run'],enriched['evidence'])
        report['phase']='both_modes_collected';save(output,report)

        removal=call('remove','POST',f'/api/v1/documents/{doc}/remove',
                     dict(confirm_document_id=doc,expected_version_id=version['id']))
        report['removal_id']=removal['id'];report['phase']='withdrawn';save(output,report)
        assert removal['withdrawn'] and removal['document_id']==doc and removal['version_id']==version['id']
        withdrawal_failed=False
        cleanup_failed=False
        try:
            assert call('withdrawn_library','GET','/api/v1/documents')['items']==[]
            call('withdrawn_document','GET','/api/v1/documents/'+doc,statuses=(404,))
            for label,path in [('pinned_span','/api/v1/sources/spans/'+first_span),('pinned_chunk','/api/v1/chunks/'+first_chunk)]:
                gone=call('withdrawn_'+label,'GET',path,statuses=(404,))
                assert gone['code']=='NOT_FOUND'
            for mode,case in report['cases'].items():
                withdrawn=call(mode+'_withdrawn_brief','GET','/api/v1/briefs/'+case['brief']['id'])
                assert withdrawn['availability']=='source_unavailable' and withdrawn['content'] is None
                gone_evidence=call(mode+'_withdrawn_evidence','GET','/api/v1/runs/'+case['run_id']+'/evidence')
                assert gone_evidence['availability']=='unavailable' and gone_evidence['draft'] is None
                assert gone_evidence.get('external_context') is None and gone_evidence['unavailable_reason']=='SOURCE_UNAVAILABLE'
                for fmt,exp in case['exports'].items():
                    gone=call(mode+'_withdrawn_export_'+fmt,'GET','/api/v1/exports/'+exp['id'])
                    assert gone['availability']=='source_unavailable' and gone['content'] is None
            refused=call('new_retrieval','POST','/api/v1/hybrid/search',
                         dict(snapshot_id=saved['id'],question=QUESTION,filters={},parameters={}),statuses=(409,))
            assert refused['code']=='SNAPSHOT_REVOKED'
            report['withdrawal_checks']='passed'
        except Exception as error:
            withdrawal_failed=True
            report['withdrawal_checks']={'status':'failed','error_type':type(error).__name__,
                                          'last_operation':next(reversed(report['operations']))}
        finally:
            save(output,report)
            # A failed assertion must not abandon an already admitted cleanup job.
            try:
                cleaner=RemovalService(ingestion)
                deadline=time.monotonic()+180
                while time.monotonic()<deadline:
                    progress=cleaner.get(removal['id'])
                    if progress['status'] in ('complete','retained_shared','failed'):break
                    assert cleaner.process_next(removal['id'])
                report['removal']=call('removal_status','GET','/api/v1/removals/'+removal['id'])
                assert report['removal']['status'] in ('complete','retained_shared')
                assert not any(x in ('pending','failed') for x in report['removal']['stores'].values())
            except Exception as error:
                cleanup_failed=True
                report['cleanup_check']={'status':'failed','error_type':type(error).__name__}
            save(output,report)
        if withdrawal_failed or cleanup_failed:
            report['phase']='withdrawal_or_cleanup_failed';save(output,report)
            raise AssertionError('Inspect recorded withdrawal and cleanup outcomes')
        if report['citation_walkthrough']['status'] != 'passed':
            report.update(phase='incomplete_citation_walkthrough',finished_at=now());save(output,report)
            raise AssertionError('Cleanup completed; citation walkthrough was not exercised in both modes')
        report.update(phase='complete',finished_at=now());save(output,report)
        print(json.dumps({'phase':report['phase'],'workspace_id':report['workspace_id'],
                          'removal_status':report['removal']['status'],'paper_counts_unchanged':True}))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('OPTIMIZED_EXECUTION_DISABLED: run acceptance with Python assertions enabled')
    try:main()
    except Exception as error:
        print('M16_ACCEPTANCE_STOPPED_INSPECT_PRIVATE_REPORT_NO_AUTOMATIC_RETRY '+type(error).__name__,file=sys.stderr)
        raise SystemExit(1) from None
