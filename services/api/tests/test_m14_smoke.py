"""Synthetic filesystem/CLI controls, not live Open Targets acceptance."""
import importlib.util
import json
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[3]


def module():
    spec = importlib.util.spec_from_file_location('m14_smoke_test', ROOT / 'scripts/m14_smoke.py')
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def test_import_and_default_inspection_do_not_construct_client(tmp_path, capsys):
    m = module(); m.LOCAL = tmp_path
    def forbidden(**kwargs):
        raise AssertionError('Network constructor must not run')
    assert m.main(['--output', str(tmp_path/'new')], client_factory=forbidden) == 2
    assert not (tmp_path/'new').exists()
    assert 'LIVE_OPT_IN_REQUIRED' in capsys.readouterr().out


def test_new_live_directory_private_and_existing_never_repeated(tmp_path):
    m = module(); m.LOCAL = tmp_path
    with m.RunStore(tmp_path/'trial', create=True) as store:
        store.write('audit.json', {'status':'created'})
        assert store.read('audit.json') == {'status':'created'}
    assert (tmp_path/'trial').stat().st_mode & 0o777 == 0o700
    assert (tmp_path/'trial/audit.json').stat().st_mode & 0o777 == 0o600
    with pytest.raises(m.ArtifactError):
        m.RunStore(tmp_path/'trial', create=True)


@pytest.mark.parametrize('name', ['../outside','nested/run','with space','.hidden'])
def test_output_scope_rejects_escaping_or_unbounded_paths(tmp_path,name):
    m = module(); m.LOCAL = tmp_path
    with pytest.raises(m.ArtifactError):
        m.RunStore(tmp_path/name, create=True)


def test_replay_directory_and_artifact_symlinks_rejected(tmp_path):
    m = module(); m.LOCAL = tmp_path
    outside = tmp_path/'outside'; outside.mkdir(mode=0o700)
    (tmp_path/'linked').symlink_to(outside, target_is_directory=True)
    with pytest.raises(m.ArtifactError): m.RunStore(tmp_path/'linked')
    with m.RunStore(tmp_path/'trial', create=True) as store:
        (tmp_path/'trial/escape.json').symlink_to(tmp_path/'other')
        with pytest.raises(m.ArtifactError): store.read('escape.json')


def test_fifo_and_oversized_nonregular_artifacts_rejected_without_block(tmp_path):
    m = module(); m.LOCAL = tmp_path
    with m.RunStore(tmp_path/'trial', create=True) as store:
        os.mkfifo(tmp_path/'trial/pipe.json', mode=0o600)
        with pytest.raises(m.ArtifactError): store.read('pipe.json')
        store.write('large.json', {'x':'a'*100})
        with pytest.raises(m.ArtifactError): store.read('large.json', maximum=30)


def test_immutable_exchange_cannot_be_replaced_and_json_duplicates_rejected(tmp_path):
    m = module(); m.LOCAL = tmp_path
    with m.RunStore(tmp_path/'trial', create=True) as store:
        store.write('exchange-01.json', {'index':1}, immutable=True)
        with pytest.raises(m.ArtifactError): store.write('exchange-01.json', {'index':2}, immutable=True)
        store.write_bytes('duplicate.json', b'{"x":1,"x":2}', immutable=True)
        with pytest.raises(m.ArtifactError): store.read('duplicate.json')


def test_observer_persists_intent_and_exact_raw_receipt_before_return(tmp_path):
    m = module(); m.LOCAL = tmp_path
    with m.RunStore(tmp_path/'trial', create=True) as store:
        audit = m.new_audit({'target_label':'HSD17B13'}, '00000000-0000-4000-8000-000000000001')
        observer = m.make_observer(store,audit)
        request={'jsonrpc':'2.0','id':1,'method':'initialize','params':{}}
        observer('submitted',{'index':1,'request':request,'request_sha256':m.digest(request),'sent_at':'2026-11-04T00:00:00+00:00'})
        assert store.read('audit.json')['operations'][0]['phase']=='submitted'
        raw='{"jsonrpc":"2.0","id":1,"result":{}}'
        exchange={'index':1,'request':request,'request_sha256':m.digest(request),'raw_response':raw,'raw_sha256':m.sha256(raw.encode()).hexdigest(),'parsed_response':json.loads(raw),'status_code':200,'content_type':'application/json','received_at':'2026-11-04T00:00:01+00:00','elapsed_ms':2}
        observer('received',exchange)
        saved=store.read('audit.json')['operations'][0]
        assert saved['phase']=='received'
        assert store.read_bytes(saved['raw_artifact'])==raw.encode()
        assert store.read(saved['exchange_artifact'])==exchange


def test_local_rejection_is_durable_without_inventing_http_operation(tmp_path):
    m=module();m.LOCAL=tmp_path
    with m.RunStore(tmp_path/'trial',create=True) as store:
        audit=m.new_audit({},'00000000-0000-4000-8000-000000000001')
        observer=m.make_observer(store,audit)
        proof={'method':'tools/list','params':{},'notification':False,
            'request_sha256':'a'*64,'error_code':'TIMEOUT',
            'http_requests_before':2,'tool_calls_before':0,'redacted':False}
        observer('rejected',proof)
        saved=store.read('audit.json')
        assert saved['terminal_rejection']==proof and saved['operations']==[]
        with pytest.raises(m.ArtifactError):observer('rejected',proof)


def test_failed_live_attempt_saves_safe_code_and_never_prints_provider_error(tmp_path,monkeypatch,capsys):
    m=module();m.LOCAL=tmp_path
    class Client:
        def __init__(self,**kwargs):pass
        def __enter__(self):return self
        def __exit__(self,*args):pass
    def failed(*args,**kwargs):raise RuntimeError('NESTED_SECRET_MARKER raw provider body')
    monkeypatch.setattr(m,'run_diagnostic',failed)
    code=m.main(['--live','--output',str(tmp_path/'failed'),'--target','HSD17B13','--phenotype','non-alcoholic fatty liver'],client_factory=Client,workspace_id='00000000-0000-4000-8000-000000000001')
    assert code==1
    assert 'NESTED_SECRET_MARKER' not in capsys.readouterr().out
    with m.RunStore(tmp_path/'failed') as store:
        report=store.read('audit.json');assert report['status']=='failed' and report['error_code']=='INTERNAL_ERROR'


def test_replay_refuses_incomplete_or_changed_result_before_network(tmp_path,monkeypatch):
    m=module();m.LOCAL=tmp_path
    with m.RunStore(tmp_path/'trial',create=True) as store:
        audit=m.new_audit({'target_label':'HSD17B13','phenotype_label':'non-alcoholic fatty liver','selected_target_id':None,'selected_phenotype_id':None},'00000000-0000-4000-8000-000000000001')
        store.write('audit.json',audit)
        with pytest.raises(m.ArtifactError):m.replay_saved(store)
        audit['status']='completed';audit['result_sha256']='0'*64;store.write('audit.json',audit);store.write('result.json',{'altered':True})
        with pytest.raises(m.ArtifactError):m.replay_saved(store)


def test_inspection_never_prints_tampered_status(tmp_path,capsys):
    m=module();m.LOCAL=tmp_path
    with m.RunStore(tmp_path/'trial',create=True) as store:
        audit=m.new_audit({},'00000000-0000-4000-8000-000000000001')
        audit['status']='NESTED_SECRET_MARKER\nprovider text'
        store.write('audit.json',audit)
    assert m.main(['--output',str(tmp_path/'trial')])==1
    assert 'NESTED_SECRET_MARKER' not in capsys.readouterr().out


def test_created_directory_entry_is_durable_before_use(tmp_path,monkeypatch):
    m=module();m.LOCAL=tmp_path;observed=[]
    actual=m.os.fsync
    def checked(descriptor):
        observed.append(os.fstat(descriptor).st_ino);actual(descriptor)
    monkeypatch.setattr(m.os,'fsync',checked)
    with m.RunStore(tmp_path/'trial',create=True):
        assert tmp_path.stat().st_ino in observed


def test_complete_cli_adapter_wire_persistence_and_offline_replay(tmp_path,monkeypatch,capsys):
    """Actual recorded shapes plus labeled synthetic page2; no live egress."""
    import httpx
    from app.integrations.open_targets.client import MCPClient
    spec=importlib.util.spec_from_file_location('m14_service_synthetic_fixture',Path(__file__).with_name('test_open_targets_service.py'))
    fixtures=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixtures)
    values=fixtures.responses();calls=[]
    def handle(request):
        assert str(request.url)=='https://mcp.platform.opentargets.org/mcp'
        body=json.loads(request.content);calls.append(body);value=values.pop(0)
        if value is None:return httpx.Response(202,content=b'')
        envelope={'jsonrpc':'2.0','id':body['id'],'result':value}
        return httpx.Response(200,headers={'content-type':'text/event-stream'},content=('event: message\ndata: '+json.dumps(envelope,separators=(',',':'))+'\n\n').encode())
    m=module();m.LOCAL=tmp_path
    factory=lambda **kwargs:MCPClient(transport=httpx.MockTransport(handle),**kwargs)
    path=tmp_path/'complete'
    code=m.main(['--live','--output',str(path),'--target','HSD17B13','--phenotype',fixtures.LABEL,'--phenotype-id',fixtures.DISEASE],client_factory=factory,workspace_id='00000000-0000-4000-8000-000000000001')
    assert code==0,capsys.readouterr().out
    assert not values and len(calls)==8
    with m.RunStore(path) as store:
        result=m.replay_saved(store)
        assert result['status']=='partial' and not result['complete'] and len(result['records'])==20
        assert result['independent_studies'] is result['unique_participants'] is None
        audit=store.read('audit.json')
        assert len(audit['operations'])==8 and all(o['phase']=='received' for o in audit['operations'])
        # Hash-only tampering must not make changed scientific fields replay.
        result['records'][0]['score']=0.123
        store.write('result.json',result)
        audit['result_sha256']=m.digest(result);store.write('audit.json',audit)
    with m.RunStore(path) as store:
        with pytest.raises(m.ArtifactError):m.replay_saved(store)
    assert len(calls)==8


def timed_cli_attempt(tmp_path, monkeypatch, *, phase, index, count=232):
    """Synthetic clock expiry at durable observer boundaries; actual adapter/CLI."""
    import httpx
    import app.integrations.open_targets.client as transport_module
    spec = importlib.util.spec_from_file_location('m14_deadline_fixture', Path(__file__).with_name('test_open_targets_service.py'))
    fixtures = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixtures)
    values = fixtures.responses(count=count); calls = []; clock = [100.0]
    monkeypatch.setattr(transport_module.time, 'monotonic', lambda: clock[0])
    def handle(request):
        body = json.loads(request.content); calls.append(body); value = values.pop(0)
        if value is None: return httpx.Response(202, content=b'')
        return httpx.Response(200, headers={'content-type':'application/json'},
            json={'jsonrpc':'2.0','id':body['id'],'result':value})
    m = module(); m.LOCAL = tmp_path
    def factory(*, observer):
        def timed_observer(kind, event):
            observer(kind, event)
            if kind == phase and event.get('index') == index: clock[0] += 90.1
        return transport_module.MCPClient(transport=httpx.MockTransport(handle), observer=timed_observer)
    path = tmp_path / 'deadline'
    code = m.main(['--live','--output',str(path),'--target','HSD17B13',
        '--phenotype',fixtures.LABEL,'--phenotype-id',fixtures.DISEASE],
        client_factory=factory,workspace_id='00000000-0000-4000-8000-000000000001')
    return m, path, code, calls


@pytest.mark.parametrize('index,records', [(1,0), (8,10)])
def test_cli_replays_durable_submitted_but_unsent_timeout(tmp_path,monkeypatch,capsys,index,records):
    m,path,code,calls = timed_cli_attempt(tmp_path,monkeypatch,phase='submitted',index=index)
    assert code == (0 if records else 1)
    assert '"replay": "passed"' in capsys.readouterr().out
    assert len(calls) == index - 1
    with m.RunStore(path) as store:
        audit = store.read('audit.json'); result = m.replay_saved(store)
        assert audit['status'] == 'completed'
        assert audit['operations'][-1]['phase'] == 'submitted'
        assert not (path / f'exchange-{index:02d}.json').exists()
        assert len(result['records']) == records and not result['complete']
        assert result['error_code'] == 'TIMEOUT'
        assert result['usage']['http_requests'] == index - 1
        assert audit['terminal_rejection']['http_requests_before'] == index - 1
        # A durable intent must match the local rejection even after rehashing.
        audit['operations'][-1]['request']['id'] += 1
        audit['operations'][-1]['request_sha256'] = m.digest(audit['operations'][-1]['request'])
        store.write('audit.json',audit)
    with m.RunStore(path) as store:
        with pytest.raises((m.ArtifactError,ValueError)): m.replay_saved(store)
    assert len(calls) == index - 1


@pytest.mark.parametrize('count,index,records', [(0,7,0), (232,8,20)])
def test_cli_replays_finalization_timeout_after_durable_receipt(tmp_path,monkeypatch,capsys,count,index,records):
    m,path,code,calls = timed_cli_attempt(tmp_path,monkeypatch,phase='received',index=index,count=count)
    assert code == (0 if records else 1)
    assert '"replay": "passed"' in capsys.readouterr().out
    with m.RunStore(path) as store:
        audit = store.read('audit.json'); result = m.replay_saved(store)
        assert len(result['records']) == records and not result['complete']
        assert result['error_code'] == 'TIMEOUT'
        assert result['status'] == ('partial' if records else 'unavailable')
        assert len(calls) == index == result['usage']['http_requests']
        proof = audit['terminal_rejection']
        assert proof['method'] is proof['params'] is proof['request_sha256'] is None
        assert proof['http_requests_before'] == index
        assert all(op['phase'] == 'received' for op in audit['operations'])


def test_cli_replay_rejects_other_workspace_without_provider_configuration(tmp_path,monkeypatch):
    m,path,code,calls = timed_cli_attempt(tmp_path,monkeypatch,phase='never',index=0)
    assert code == 0
    monkeypatch.setenv('WORKSPACE_ID','00000000-0000-4000-8000-000000000001')
    monkeypatch.setenv('DATABASE_URL','invalid-unrelated-provider-setting')
    with m.RunStore(path) as store:
        assert m.replay_saved(store)['status'] == 'partial'
        audit = store.read('audit.json')
        audit['workspace_id'] = '00000000-0000-4000-8000-000000000002'
        store.write('audit.json',audit)
    with m.RunStore(path) as store:
        with pytest.raises(m.ArtifactError): m.replay_saved(store)
    assert len(calls) == 8


@pytest.mark.parametrize('phase', ['submitted','received'])
def test_replay_rejects_audit_request_type_change_with_original_hash(tmp_path,monkeypatch,phase):
    m,path,code,calls = timed_cli_attempt(tmp_path,monkeypatch,
        phase='submitted' if phase == 'submitted' else 'never',index=1)
    assert code == (1 if phase == 'submitted' else 0)
    with m.RunStore(path) as store:
        audit = store.read('audit.json')
        # Python considers True == 1; exact JSON request identity must not.
        audit['operations'][0]['request']['id'] = True
        store.write('audit.json',audit)
    with m.RunStore(path) as store:
        with pytest.raises(m.ArtifactError): m.replay_saved(store)
