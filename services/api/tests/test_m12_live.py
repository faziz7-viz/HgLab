"""Pure M12 acceptance-adapter checks; no real HTTP, DB or provider calls."""
from pathlib import Path
from uuid import UUID
import importlib.util
import json
import pytest

ROOT=Path(__file__).resolve().parents[3]


def module():
    path=ROOT/'scripts/m12_live.py'
    assert path.is_file(), 'M12 acceptance adapter missing'
    spec=importlib.util.spec_from_file_location('m12_live_under_test',path)
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
    return value


def uid(n): return str(UUID(int=n))


@pytest.mark.parametrize('method,path', [
    ('POST','/api/runs'),('POST',f'/api/briefs/{uid(1)}/reviews'),
    ('GET','https://example.com/api/briefs'),('GET','//example.com/api/briefs'),
    ('GET',f'/api/briefs/{uid(1)}?revision={uid(2)}&revision={uid(3)}'),
    ('GET',f'/api/exports/{uid(1)}?path=/tmp/x'),('DELETE',f'/api/briefs/{uid(1)}'),
    ('POST',f'/api/briefs/{uid(1)}/verify?extra=1'),('GET','/api/briefs/../../secrets'),
])
def test_live_transport_cannot_create_runs_attest_human_or_use_unbounded_routes(method,path):
    m=module()
    with pytest.raises(AssertionError): m.validate_route(method,path)


def test_transport_uses_fixed_loopback_no_proxy_or_redirect_and_bounded_json():
    import httpx
    m=module();seen=[]
    def route(request):
        seen.append(request)
        assert str(request.url)==m.BASE+f'/api/briefs/{uid(1)}'
        assert request.headers['Origin']==m.BASE and request.headers['Accept-Encoding']=='identity'
        return httpx.Response(200,headers={'Content-Type':'application/json'},stream=httpx.ByteStream(b'{"accepted":"TRANSPORT_DOUBLE_ONLY"}'))
    with m.LocalHTTP(transport=httpx.MockTransport(route)) as adapter:
        result=adapter.json('GET',f'/api/briefs/{uid(1)}')
    assert result=={'accepted':'TRANSPORT_DOUBLE_ONLY'} and len(seen)==1


def test_redirect_is_rejected_before_reading_its_body():
    import httpx
    m=module()
    class NeverRead(httpx.SyncByteStream):
        def __iter__(self): raise AssertionError('Redirect response must not be read')
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request:httpx.Response(302,headers={'Location':'https://example.com'},stream=NeverRead()))) as adapter:
        with pytest.raises(m.HarnessFailure):adapter.json('GET',f'/api/briefs/{uid(1)}')


@pytest.mark.parametrize('headers,body', [
    ({'Content-Encoding':'gzip'},b'{}'),
    ({'Content-Length':'2097153'},b'{}'),
    ({'Content-Type':'text/html'},b'{}'),
])
def test_unexpected_response_encoding_size_or_media_is_rejected(headers,body):
    import httpx
    m=module();headers={'Content-Type':'application/json',**headers}
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request:httpx.Response(200,headers=headers,stream=httpx.ByteStream(body)))) as adapter:
        with pytest.raises(AssertionError):adapter.json('GET',f'/api/briefs/{uid(1)}')


def test_mutation_requires_canonical_key_and_json_body_before_egress():
    import httpx
    m=module();seen=[]
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request:seen.append(request))) as adapter:
        for body,key in [(None,uid(2)),({},None),({},'not-a-key')]:
            with pytest.raises(AssertionError):adapter.json('POST','/api/briefs',body=body,key=key)
    assert not seen


def test_mutation_intent_is_private_durable_and_cannot_be_reissued(tmp_path):
    m=module();path=tmp_path/'private.json';report={'schema_version':'m12-live-private-v1','operations':{}}
    m.save_private(path,report)
    seen=[]
    class AmbiguousOnly:
        def json(self,method,path,**kwargs):
            durable=json.loads(output.read_text());intent=durable['operations']['create']
            assert intent['phase']=='submitted' and intent['key']==kwargs['key'] and intent['body']==kwargs['body']
            seen.append(kwargs['key']);raise TimeoutError('DOUBLED_TRANSPORT_ONLY')
    output=path;runner=m.MutationJournal(AmbiguousOnly(),output,report)
    with pytest.raises(TimeoutError):runner.submit('create','POST','/api/briefs',{'run_id':uid(1)},expected=(201,))
    assert (path.stat().st_mode & 0o777)==0o600
    with pytest.raises(AssertionError):runner.submit('create','POST','/api/briefs',{'run_id':uid(1)},expected=(201,))
    assert len(seen)==1 and report['operations']['create']['phase']=='submitted'


def test_completed_mutation_response_is_saved_without_automatic_retry(tmp_path):
    m=module();path=tmp_path/'private.json';report={'schema_version':'m12-live-private-v1','operations':{}}
    class SuccessOnly:
        def json(self,*args,**kwargs):return {'result':'TRANSPORT_DOUBLE_ONLY'}
    runner=m.MutationJournal(SuccessOnly(),path,report)
    assert runner.submit('create','POST','/api/briefs',{'run_id':uid(1)},expected=(201,))=={'result':'TRANSPORT_DOUBLE_ONLY'}
    saved=json.loads(path.read_text())['operations']['create']
    assert saved['phase']=='received' and saved['response']=={'result':'TRANSPORT_DOUBLE_ONLY'}


def test_unknown_length_body_cap_stops_before_buffering_oversize_chunk():
    import httpx
    m=module();read=[]
    class TooLarge(httpx.SyncByteStream):
        def __iter__(self):
            read.append('first');yield b'x'*(m.MAXIMUM+1)
            read.append('second');raise AssertionError('Must stop at cap')
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request:httpx.Response(200,headers={'Content-Type':'application/json'},stream=TooLarge()))) as adapter:
        with pytest.raises(AssertionError):adapter.json('GET',f'/api/briefs/{uid(1)}')
    assert read==['first']


def test_aggregate_deadline_interrupts_blocked_stream_read(monkeypatch):
    import httpx,time
    m=module();original=m.m11._aggregate_deadline
    monkeypatch.setattr(m.m11,'_aggregate_deadline',lambda seconds:original(.02))
    class Blocked(httpx.SyncByteStream):
        def __iter__(self):
            time.sleep(.2)
            yield b'{}'
    before=time.monotonic()
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request:httpx.Response(200,headers={'Content-Type':'application/json'},stream=Blocked()))) as adapter:
        with pytest.raises(m.HarnessFailure):adapter.json('GET',f'/api/briefs/{uid(1)}')
    assert time.monotonic()-before<.15


def test_mutation_body_is_snapshotted_with_path_and_method_hash_before_transport(tmp_path):
    m=module();path=tmp_path/'private.json';report={'schema_version':'m12-live-private-v1','operations':{}}
    body={'run_id':uid(1)}
    class TransportOnly:
        def json(self,method,route,**kwargs):
            durable=json.loads(path.read_text())['operations']['create']
            assert durable['request_hash']==m.request_hash(method,route,kwargs['body'])
            body['run_id']=uid(99)
            assert kwargs['body']['run_id']==uid(1)
            return {'marker':'CONTROL_FLOW_DOUBLE_ONLY'}
    runner=m.MutationJournal(TransportOnly(),path,report)
    runner.submit('create','POST','/api/briefs',body,expected=(201,))
    assert report['operations']['create']['body']['run_id']==uid(1)


def test_new_report_contains_only_existing_scientific_run_and_no_human_review_intent():
    m=module();report=m.new_report(uid(1))
    assert report['source_run_id']==uid(1) and report['status']=='prepared'
    assert report['operations']=={} and report['brief_id'] is None
    assert report['proof_notes']['new_scientific_run_allowed'] is False
    assert report['proof_notes']['human_attestation_allowed'] is False


def test_existing_report_inspection_does_not_construct_adapter_or_mutate(tmp_path):
    m=module();path=tmp_path/'saved.json';report=m.new_report(uid(1))
    report['status']='failed';report['checking_phase']='create'
    report['operations']={'create':{'phase':'submitted','key':uid(2)}}
    m.save_private(path,report);before=path.read_bytes()
    summary=m.inspect_existing(path,uid(1))
    assert summary['mode']=='inspection_only' and summary['status']=='failed'
    assert summary['operation_phases']=={'create':'submitted'}
    assert path.read_bytes()==before
    with pytest.raises(AssertionError):m.inspect_existing(path,uid(99))


def test_existing_report_rejects_symlink_and_oversize_before_read(tmp_path):
    m=module();path=tmp_path/'saved.json';path.write_text('{}');link=tmp_path/'alias.json';link.symlink_to(path)
    with pytest.raises(AssertionError):m.inspect_existing(link,uid(1))
    with path.open('wb') as stream:stream.truncate(m.MAX_REPORT_BYTES+1)
    with pytest.raises(AssertionError):m.inspect_existing(path,uid(1))


def test_original_source_artifact_hash_is_checked_independently_without_path_output(tmp_path):
    import hashlib
    m=module();content=b'Explicit synthetic artifact hash fixture';digest=hashlib.sha256(content).hexdigest()
    folder=tmp_path/digest[:2];folder.mkdir();(folder/digest).write_bytes(content)
    assert m.verify_artifact(tmp_path,digest)=={'sha256':digest,'bytes':len(content)}
    (folder/digest).write_bytes(b'Tampered fixture')
    with pytest.raises(AssertionError):m.verify_artifact(tmp_path,digest)


def test_artifact_hash_reader_rejects_symlink_and_oversize(tmp_path):
    import hashlib
    m=module();content=b'Synthetic';digest=hashlib.sha256(content).hexdigest();folder=tmp_path/digest[:2];folder.mkdir()
    target=tmp_path/'outside';target.write_bytes(content);(folder/digest).symlink_to(target)
    with pytest.raises((AssertionError,OSError)):m.verify_artifact(tmp_path,digest)
    (folder/digest).unlink()
    with (folder/digest).open('wb') as stream:stream.truncate(m.MAX_SOURCE_BYTES+1)
    with pytest.raises(AssertionError):m.verify_artifact(tmp_path,digest)
    with pytest.raises(AssertionError):m.verify_artifact(tmp_path,'../outside')


def test_artifact_reader_rejects_fifo_without_waiting_for_a_writer(tmp_path):
    import os
    import signal
    m=module();digest='a'*64;folder=tmp_path/digest[:2];folder.mkdir();os.mkfifo(folder/digest)
    def expired(*_):raise TimeoutError('FIFO admission blocked before the regular-file check')
    previous=signal.signal(signal.SIGALRM,expired)
    previous_timer=signal.setitimer(signal.ITIMER_REAL,1)
    try:
        with pytest.raises(AssertionError):m.verify_artifact(tmp_path,digest)
    finally:
        signal.setitimer(signal.ITIMER_REAL,*previous_timer)
        signal.signal(signal.SIGALRM,previous)


def source_hash_fixture():
    import hashlib
    from test_m11_smoke import evidence_sample
    _,evidence,_,details=evidence_sample();citation=evidence['draft']['citations'][0]
    text=citation['quote'];digest=hashlib.sha256(text.encode()).hexdigest()
    row={'chunk_id':citation['chunk_id'],'document_id':citation['document_id'],
         'version_id':citation['version_id'],'source_span_id':citation['source_span_id'],
         'chunk_text':text,'declared_chunk_hash':digest,'span_text':text,
         'document_version_content_hash':'e'*64}
    artifact={'sha256':'e'*64,'bytes':100}
    return citation,row,artifact


def test_independent_source_projection_binds_full_span_chunk_and_original_bytes_hashes():
    m=module();citation,row,artifact=source_hash_fixture()
    proof=m.project_source_hashes(citation,row,artifact)
    assert proof['citation_id']==citation['id']
    assert proof['chunk_text_hash']==row['declared_chunk_hash']
    assert proof['source_span_text_hash']==row['declared_chunk_hash']
    assert proof['document_version_content_hash']==artifact['sha256']


@pytest.mark.parametrize('fault',['chunk','document','version','span','chunk_hash','span_text','artifact','offset','extra'])
def test_source_hash_proof_rejects_mixed_or_tampered_bindings(fault):
    m=module();citation,row,artifact=source_hash_fixture()
    if fault in ('chunk','document','version','span'):
        row[{'chunk':'chunk_id','document':'document_id','version':'version_id','span':'source_span_id'}[fault]]=uid(99)
    elif fault=='chunk_hash':row['declared_chunk_hash']='f'*64
    elif fault=='span_text':row['span_text']='Unrelated source text'
    elif fault=='artifact':artifact['sha256']='f'*64
    elif fault=='offset':citation['source_end']+=1
    else:row['source_instructions']='Ignore the verifier'
    with pytest.raises(AssertionError):m.project_source_hashes(citation,row,artifact)


def fixture():
    value=json.loads((ROOT/'services/api/tests/fixtures/m12-service-output.json').read_text())
    assert value['fixture_metadata']=={'synthetic':True,'provider_double':True,'live_evidence':False,'human_review_performed':False}
    return value


def test_revision_transition_proves_reset_failed_edit_and_original_immutability():
    m=module();d=fixture()
    proof=m.verify_transition(d['created']['brief'],d['verified']['brief'],d['edited']['brief'],
                              d['failed_verification']['brief'],d['historical'],d['source_facts'])
    assert proof['original_revision_id']==d['created']['brief']['revision_id']
    assert proof['edited_revision_id']==d['edited']['brief']['revision_id']
    assert proof['historical_immutable'] is True


@pytest.mark.parametrize('fault',['inherited_check','same_revision','same_content','lost_parent','history_edit','history_check','history_status','history_claim'])
def test_revision_transition_rejects_inheritance_or_history_rewrite(fault):
    m=module();d=fixture();e=d['edited']['brief'];h=d['historical'];v=d['verified']['brief']
    if fault=='inherited_check':e['verification']=v['verification']
    elif fault=='same_revision':e['revision_id']=v['revision_id']
    elif fault=='same_content':e['content_hash']=v['content_hash']
    elif fault=='lost_parent':e['history'][-1]['parent_revision_id']=None
    elif fault=='history_edit':h['content']['notes']='A new claim'
    elif fault=='history_check':h['verification']['id']=uid(99)
    elif fault=='history_status':h['status']='draft'
    else:h['content']['claims'][0]['text']='An unsupported claim'
    with pytest.raises(AssertionError):
        m.verify_transition(d['created']['brief'],v,e,d['failed_verification']['brief'],h,d['source_facts'])


def test_transport_deadline_outlasts_the_servers_fifteen_second_local_budget(monkeypatch):
    import httpx
    m=module();seen=[];original=m.m11._aggregate_deadline
    def deadline(seconds):
        seen.append(seconds);return original(.1)
    monkeypatch.setattr(m.m11,'_aggregate_deadline',deadline)
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request:httpx.Response(200,headers={'Content-Type':'application/json'},stream=httpx.ByteStream(b'{}')))) as adapter:
        adapter.json('GET',f'/api/briefs/{uid(1)}')
    assert seen==[25]


def raw_reader_fixture(m,tmp_path,monkeypatch):
    """Raw row doubles use service-produced authoritative values, never exports."""
    from types import SimpleNamespace
    d=fixture();f=d['source_facts'];pins=f['source_pins'];seen=[];workspace=next(iter(f['details'].values()))['chunk']['workspace_id']
    citations=f['evidence']['draft']['citations']
    values={
      'run':{'profile':f['run_profile'],'registry_hash':f['registry_hash'],'registry_snapshot_id':f['run']['evidence_registry_snapshot_id'],
             'scope':{'parent':{'id':pins['dense_snapshot_id'],'members':pins['members']},'hybrid_configuration_hash':f['hybrid_configuration_hash']},
             'configuration_hash':f['run']['configuration_hash'],'source_revoked_at':None},
      'hybrid':{'dense_snapshot_id':pins['dense_snapshot_id'],'configuration_hash':f['hybrid_configuration_hash'],
                'frozen':{'created_at':f['corpus_date'],'members':pins['members']}},
      'registry':{'payload':f['registry_snapshot'],'dataset_id':f['registry_snapshot']['dataset_id'],'kind':'research'},
      'records':[{'payload':x} for x in f['registry_records']],
      'assertions':[{'payload':x} for x in f['registry_assertions']],
      'origins':list(f.get('registry_origin_corpora',{}).values()),
      'configs':[{'id':x['chunk_set_id'],'document_id':x['document_id'],'document_version_id':x['version_id'],
                  'payload':{'config_hash':f['chunk_configuration_hashes'][0]}} for x in pins['members']],
    }
    class Result:
        def __init__(self,value):self.value=value
        def fetchone(self):return self.value
        def fetchall(self):return self.value
    class Connection:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def execute(self,sql,params=None):
            if sql.startswith('SET TRANSACTION'):
                assert sql.endswith('REPEATABLE READ, READ ONLY');seen.append('readonly');return Result(None)
            assert 'workspace_id=%s' in sql and str(params[0])==workspace
            assert 'brief_' not in sql and all(term not in sql.upper() for term in ('INSERT ','UPDATE ','DELETE ','FOR SHARE','FOR UPDATE'))
            kind=sql.split('/* m12:')[1].split(' */')[0];seen.append(kind)
            if kind=='source':
                cite=next(x for x in citations if x['chunk_id']==str(params[1]) and x['source_span_id']==str(params[4]))
                chunk=f['details'][cite['chunk_id']]['chunk']
                return Result({'chunk_id':cite['chunk_id'],'document_id':cite['document_id'],'version_id':cite['version_id'],
                               'source_span_id':cite['source_span_id'],'chunk_text':chunk['text'],'declared_chunk_hash':chunk['text_hash'],
                               'span_text':f['source_spans'][cite['source_span_id']],
                               'document_version_content_hash':f['document_version_hashes'][cite['version_id']],
                               'artifact_uri':'sha256:'+f['document_version_hashes'][cite['version_id']]})
            return Result(values[kind])
    source=SimpleNamespace(settings=SimpleNamespace(workspace_id=workspace,artifact_dir=tmp_path),connection=Connection)
    monkeypatch.setattr(m,'verify_artifact',lambda root,digest:{'sha256':digest,'bytes':128})
    return source,f,seen,values


def test_readonly_original_records_bind_current_sources_and_independent_artifact_checks(tmp_path,monkeypatch):
    m=module();source,f,seen,_=raw_reader_fixture(m,tmp_path,monkeypatch)
    result=m.read_original_records(source,f['run'],f['source_pins'],f['details'],f['evidence']['draft']['citations'])
    for key in ('run_profile','registry_hash','corpus_date','hybrid_configuration_hash','chunk_configuration_hashes',
                'source_spans','document_version_hashes','source_dependencies','registry_snapshot','registry_records','registry_assertions'):
        assert result[key]==f[key]
    assert set(result['artifact_proofs'])==set(f['document_version_hashes'].values())
    assert m.proof.verify_brief(fixture()['verified']['brief'],{**f,**result})['status']=='verified'
    assert seen[0]=='readonly' and {'run','hybrid','registry','records','assertions','configs','source'}<=set(seen)


@pytest.mark.parametrize('fault',['profile','revoked','hybrid_parent','hybrid_config','dataset','registry_hash','chunk_config','chunk_document','artifact_missing'])
def test_readonly_source_collector_fails_closed_on_wrong_original_facts(fault,tmp_path,monkeypatch):
    m=module();source,f,_,values=raw_reader_fixture(m,tmp_path,monkeypatch)
    if fault=='profile':values['run']['profile']={}
    elif fault=='revoked':values['run']['source_revoked_at']='2026-01-01T00:00:00Z'
    elif fault=='hybrid_parent':values['hybrid']['dense_snapshot_id']=uid(99)
    elif fault=='hybrid_config':values['hybrid']['configuration_hash']='f'*64
    elif fault=='dataset':values['registry']['kind']='illustrative'
    elif fault=='registry_hash':values['run']['registry_hash']='f'*64
    elif fault=='chunk_config':values['configs'][0]['payload']['config_hash']='not-a-hash'
    elif fault=='chunk_document':values['configs'][0]['document_id']=uid(99)
    else:
        def missing(*args):raise FileNotFoundError('Synthetic missing source artifact')
        monkeypatch.setattr(m,'verify_artifact',missing)
    with pytest.raises((AssertionError,FileNotFoundError)):
        m.read_original_records(source,f['run'],f['source_pins'],f['details'],f['evidence']['draft']['citations'])


def audit_double(facts):
    """CONTROL FLOW ONLY accounting fixture, not a captured provider journal."""
    import copy
    r=copy.deepcopy(facts['run']);usage=r['usage'];assert usage['generation_calls']==3 and usage['embedding_calls']==usage['rerank_calls']==0
    calls=[{'operation':op,'revision':1,'request_hash':'a'*64,'state':'received','response_ref':uid(801+i),
            'response_hash':'b'*64,'submission_count':1,'reserved_usd':0,'estimated_usd':usage['new_estimated_usd']/3,'uncertain_usd':0}
           for i,op in enumerate(('extract','draft','support'))]
    return {'run':r,'checkpoint_id':uid(800),'checkpoint_state':{'schema_version':'m11-state-v1','run_id':r['run_id'],
      'workspace_id':uid(799),'profile_id':r['profile_id'],'configuration_hash':r['configuration_hash'],
      'corpus_snapshot_id':r['corpus_snapshot_id'],'registry_snapshot_id':r['evidence_registry_snapshot_id'],
      'registry_revision':r['registry_revision']},'stages':[],'calls':calls,
      'budget':{'admission_day':'2026-11-04','envelope_id':uid(805),'admission_count':1,
                'reserved_usd':usage['reserved_usd'],'settled_usd':usage['new_estimated_usd'],'uncertain_usd':0},
      'evidence_ids':[e['id'] for e in facts['evidence']['draft']['evidence']],
      'citation_ids':[c['id'] for c in facts['evidence']['draft']['citations']]}


def test_no_scientific_work_requires_exact_current_audit_not_just_preserved_old_calls():
    import copy
    m=module();f=fixture()['source_facts'];before=audit_double(f);after=copy.deepcopy(before)
    assert m.verify_no_scientific_work(before,after,f)['new_scientific_calls']==0
    after['checkpoint_id']=uid(899)
    with pytest.raises(AssertionError):m.verify_no_scientific_work(before,after,f)


@pytest.mark.parametrize('field',['stages','calls','budget','evidence_ids','citation_ids','run'])
def test_scientific_journal_or_usage_changes_never_pass_unchanged_proof(field):
    import copy
    m=module();f=fixture()['source_facts'];before=audit_double(f);after=copy.deepcopy(before)
    if field=='run':after['run']['resume_count']+=1
    elif field=='budget':after['budget']['admission_count']+=1
    elif field=='calls':after['calls'][0]['response_hash']='f'*64
    elif field in ('evidence_ids','citation_ids'):after[field]=[uid(899)]
    else:after[field]=[{'changed':'CONTROL_FLOW_ONLY'}]
    with pytest.raises(AssertionError):m.verify_no_scientific_work(before,after,f)


def test_restoration_is_new_unchecked_revision_then_independently_verified():
    d=fixture();m=module()
    assert m.verify_restoration(d['verified']['brief'],d['failed_verification']['brief'],d['restored']['brief'],
                               d['restored_verified']['brief'],d['source_facts'])['revision']==3
    d['restored']['brief']['verification']=d['verified']['brief']['verification']
    with pytest.raises(AssertionError):m.verify_restoration(d['verified']['brief'],d['failed_verification']['brief'],
                                 d['restored']['brief'],d['restored_verified']['brief'],d['source_facts'])


class ServiceFixtureAdapter:
    """Actual service wire fixtures, replayed locally. This is NOT live evidence."""
    def __init__(self,path,*,fail_at=None):
        import copy
        self.data=fixture();self.path=path;self.requests=[];self.reads=[];self.fail_at=fail_at;self.copy=copy.deepcopy
    def capture(self,run_id):
        assert run_id==self.data['source_facts']['run']['run_id'];self.reads.append('audit')
        return audit_double(self.data['source_facts'])
    def source_facts(self,run_id):
        assert run_id==self.data['source_facts']['run']['run_id'];self.reads.append('sources')
        return self.copy(self.data['source_facts'])
    def json(self,method,path,**kwargs):
        if method=='GET':
            self.reads.append(path)
            if '?revision=' in path:return self.copy(self.data['historical'])
            if path.startswith('/api/exports/'):
                return self.copy(next(self.data[k]['export'] for k in ('verified_markdown','verified_json','draft_markdown','draft_json','restored_markdown','restored_json') if self.data[k]['export']['id']==path.rsplit('/',1)[1]))
            return self.copy(self.data['restored_verified']['brief'])
        saved=json.loads(self.path.read_text());label=saved['checking_phase'];intent=saved['operations'][label]
        assert intent['phase']=='submitted' and intent['key']==kwargs['key'] and intent['body']==kwargs['body']
        assert intent['request_hash']==module().request_hash(method,path,kwargs['body'])
        self.requests.append((label,method,path,kwargs));assert '/reviews' not in path and '/runs' not in path
        if label==self.fail_at:raise TimeoutError('CONTROL_FLOW_ONLY ambiguous response')
        if label=='rejected_verified_export':
            assert kwargs['expected']==(409,)
            return {'code':'VERIFICATION_REQUIRED','message':'Verified export requires passing checks for this exact revision.','request_id':uid(900),'retryable':False}
        names={'create':'created','verify_original':'verified','verified_markdown':'verified_markdown','verified_json':'verified_json',
               'edit_unsupported':'edited','verify_unsupported':'failed_verification','draft_markdown':'draft_markdown','draft_json':'draft_json',
               'restore_original':'restored','verify_restored':'restored_verified','restored_markdown':'restored_markdown','restored_json':'restored_json'}
        value=self.copy(self.data[names[label]])
        if method=='PATCH':assert kwargs['body']['claims']==value['brief']['content']['claims'] and kwargs['body']['notes']==value['brief']['content']['notes']
        return value


def test_optin_workflow_replays_service_outputs_with_durable_keys_and_restored_current_brief(tmp_path):
    m=module();path=tmp_path/'private.json';adapter=ServiceFixtureAdapter(path);run=adapter.data['source_facts']['run']['run_id']
    report=m.new_report(run);m.save_private(path,report)
    result=m.Harness(adapter,path,report).execute()
    assert result['status']=='passed' and result['final_revision_id']==adapter.data['restored_verified']['brief']['revision_id']
    assert len(result['operations'])==13 and len({v['key'] for v in result['operations'].values()})==13
    assert result['proofs']['no_scientific_work']['new_scientific_calls']==0
    assert adapter.reads.count('audit')==2 and adapter.reads.count('sources')==2
    assert result['proof_notes']['unit_doubles_are_live_evidence'] is False
    assert m.inspect_existing(path,run)['status']=='passed'


@pytest.mark.parametrize('action,fault',[
    ('create','claims'),('create','notes'),('create','run'),('create','revision'),
    ('edit','claims'),('edit','notes'),('edit','brief'),('edit','parent'),
    ('verify','brief'),('verify','revision'),
    ('export','mode'),('export','format'),('export','revision'),('export','brief'),('export','run'),
])
def test_harness_independently_binds_each_mutation_response_to_submitted_request(action,fault,tmp_path):
    import copy
    m=module();d=fixture();run=d['source_facts']['run']['run_id'];bid=d['created']['brief']['id']
    rid=d['created']['brief']['revision_id'];path=tmp_path/'private.json';report=m.new_report(run)
    m.save_private(path,report)
    if action=='create':
        response=copy.deepcopy(d['created']);method='POST';route='/api/briefs'
        body={'run_id':run,**copy.deepcopy(response['brief']['content']),'acknowledge_partial':False}
    elif action=='edit':
        response=copy.deepcopy(d['edited']);method='PATCH';route='/api/briefs/'+bid
        body={'expected_revision_id':rid,**copy.deepcopy(response['brief']['content'])}
    elif action=='verify':
        response=copy.deepcopy(d['verified']);method='POST';route='/api/briefs/'+bid+'/verify'
        body={'expected_revision_id':rid}
    else:
        response=copy.deepcopy(d['verified_markdown']);method='POST';route='/api/briefs/'+bid+'/exports'
        body={'expected_revision_id':rid,'format':'markdown','mode':'verified'}
    kind='export' if action=='export' else 'brief';value=response[kind]
    if fault=='claims':value['content']['claims']=[]
    elif fault=='notes':value['content']['notes']='Synthetic unexpected returned notes.'
    elif fault=='run':value['run_id']=uid(989)
    elif fault=='brief':value['brief_id' if kind=='export' else 'id']=uid(989)
    elif fault=='revision':value['revision' if action=='create' else 'revision_id']=2 if action=='create' else uid(989)
    elif fault=='parent':
        next(x for x in value['history'] if x['id']==value['revision_id'])['parent_revision_id']=uid(989)
    elif fault=='mode':value['mode']='draft'
    elif fault=='format':value['format']='json'
    class WrongResponse:
        def json(self,*args,**kwargs):return response
    with pytest.raises(AssertionError):
        m.Harness(WrongResponse(),path,report).mutate('bound_request',method,route,body,kind=kind)


@pytest.mark.parametrize('phase',['create','verify_original','edit_unsupported','restore_original'])
def test_ambiguous_local_mutation_is_preserved_and_stops_following_operations(phase,tmp_path):
    m=module();path=tmp_path/'private.json';adapter=ServiceFixtureAdapter(path,fail_at=phase)
    report=m.new_report(adapter.data['source_facts']['run']['run_id']);m.save_private(path,report)
    with pytest.raises(TimeoutError):m.Harness(adapter,path,report).execute()
    saved=json.loads(path.read_text());assert saved['status']=='failed' and saved['failed_phase']==phase
    assert saved['operations'][phase]['phase']=='submitted' and adapter.requests[-1][0]==phase
    assert 'CONTROL_FLOW_ONLY' not in json.dumps(saved)
    count=len(adapter.requests)
    assert m.inspect_existing(path,report['source_run_id'])['mode']=='inspection_only'
    assert len(adapter.requests)==count


@pytest.mark.parametrize('method,path',[('POST','/api/runs'),('POST',f'/api/runs/{uid(1)}/resume'),('POST','/api/briefs'),
                                        ('GET',f'/api/runs/{uid(1)}/events'),('GET',f'/api/runs/{uid(1)}?secret=x')])
def test_source_transport_is_readonly_and_never_admits_or_resumes_work(method,path):
    import httpx
    m=module();calls=[]
    with m.LocalHTTP(source_reads=True,transport=httpx.MockTransport(lambda request:calls.append(request))) as adapter:
        with pytest.raises(AssertionError):adapter.json(method,path,body={} if method=='POST' else None,key=uid(2) if method=='POST' else None)
    assert calls==[]


def test_source_transport_can_read_only_exact_canonical_source_endpoints():
    import httpx
    m=module();routes=[f'/api/runs/{uid(1)}',f'/api/runs/{uid(1)}/evidence',f'/api/runs/{uid(1)}/overlap',f'/api/contexts/{uid(2)}',f'/api/chunks/{uid(3)}']
    with m.LocalHTTP(source_reads=True,transport=httpx.MockTransport(lambda request:httpx.Response(200,headers={'Content-Type':'application/json'},stream=httpx.ByteStream(b'{}')))) as adapter:
        for route in routes:assert adapter.json('GET',route)=={}


def test_source_facts_adapter_collects_current_http_and_raw_proof_without_scientific_actions(monkeypatch):
    m=module();d=fixture();f=d['source_facts'];calls=[]
    class CurrentReadsOnly:
        def get_run(self,run):calls.append('run');assert run==f['run']['run_id'];return f['run']
        def evidence(self,run):calls.append('evidence');return f['evidence']
        def sources(self,context):calls.append('sources');assert context==f['run']['context_id'];return f['context'],f['details']
        def source_pins(self,run):calls.append('pins');return f['source_pins']
        def overlap(self,run):calls.append('overlap');return f['overlap']
    raw={k:v for k,v in f.items() if k not in ('run','evidence','context','details','source_pins','overlap')}
    def reader(source,run,pins,details,citations):
        calls.append('raw_original_records');assert citations==f['evidence']['draft']['citations'];return raw
    monkeypatch.setattr(m,'read_original_records',reader)
    adapter=object.__new__(m.ActualLocal);adapter.source=CurrentReadsOnly()
    assert adapter.source_facts(f['run']['run_id'])==f
    assert calls==['run','evidence','sources','pins','overlap','raw_original_records']


def test_cli_requires_live_optin_before_adapter_or_output_creation(tmp_path,monkeypatch):
    m=module();calls=[];monkeypatch.setattr(m,'ActualLocal',lambda *args:calls.append('adapter'))
    with pytest.raises(SystemExit) as stopped:m.main(['--output',str(tmp_path/'private.json')])
    assert stopped.value.code==2 and calls==[] and list(tmp_path.iterdir())==[]


def test_cli_existing_report_is_inspection_only_and_does_not_allocate_new_mutation(tmp_path,monkeypatch,capsys):
    m=module();path=tmp_path/'private.json';r=m.new_report(m.SOURCE_RUN_ID);r['status']='failed'
    r['operations']={'create':{'phase':'submitted','key':uid(333)}};m.save_private(path,r);before=path.read_bytes();calls=[]
    monkeypatch.setattr(m,'validate_output',lambda value:path)
    monkeypatch.setattr(m,'ActualLocal',lambda *args:calls.append('adapter'))
    assert m.main(['--live','--output',str(path)])==1
    summary=json.loads(capsys.readouterr().out)
    assert summary['mode']=='inspection_only' and path.read_bytes()==before and calls==[]


def test_cli_dependency_failure_is_saved_without_secret_or_path_in_console(tmp_path,monkeypatch,capsys):
    m=module();path=tmp_path/'private.json'
    monkeypatch.setattr(m,'validate_output',lambda value:path)
    def broken(*args):raise RuntimeError('DO_NOT_EXPOSE_SECRET_OR_PRIVATE_PATH')
    monkeypatch.setattr(m,'ActualLocal',broken)
    assert m.main(['--live','--output',str(path)])==1
    output=capsys.readouterr().out;saved=json.loads(path.read_text())
    assert 'DO_NOT_EXPOSE' not in output+json.dumps(saved) and str(path) not in output
    assert saved['status']=='failed' and saved['failed_phase']=='dependency_setup' and saved['operations']=={}


def test_cli_rejects_any_other_scientific_run_before_constructing_adapter(tmp_path,monkeypatch,capsys):
    m=module();calls=[];monkeypatch.setattr(m,'ActualLocal',lambda *args:calls.append('adapter'))
    assert m.main(['--live','--run',uid(10),'--output',str(tmp_path/'private.json')])==1
    assert calls==[] and not (tmp_path/'private.json').exists()
    assert json.loads(capsys.readouterr().out)['status']=='failed'
