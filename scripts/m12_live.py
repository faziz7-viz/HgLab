"""Opt-in private M12 acceptance, reusing an already completed M11 review.

Importing this module performs no I/O. The live runner must never create/resume a
scientific run, invoke a provider, or attest human review. Existing reports are
inspection-only: ambiguous mutations are not repeated with a fresh key.
"""
from contextlib import AbstractContextManager
import copy
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
from uuid import UUID, uuid4

ROOT=Path(__file__).resolve().parents[1]
_SPEC=importlib.util.spec_from_file_location('m12_m11_acceptance_transport',ROOT/'scripts/m11_live.py')
m11=importlib.util.module_from_spec(_SPEC);_SPEC.loader.exec_module(m11)
checker=m11.checker
_PROOF_SPEC=importlib.util.spec_from_file_location('m12_independent_proof',ROOT/'scripts/m12_smoke.py')
proof=importlib.util.module_from_spec(_PROOF_SPEC);_PROOF_SPEC.loader.exec_module(proof)
BASE='http://127.0.0.1:3000'
MAXIMUM=2000000
MAX_REPORT_BYTES=16000000
MAX_SOURCE_BYTES=25*1024*1024
SOURCE_RUN_ID='d7a442ab-8b64-4b91-ba93-fa5df6f4636f'
validate_output=m11.validate_output
UUID_PATTERN=r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
HarnessFailure=m11.HarnessFailure
save_private=m11.save_private


def request_hash(method,path,body):
    return sha256(json.dumps({'method':method,'path':path,'body':body},sort_keys=True,
                             separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def new_report(run_id):
    checker.identity(run_id)
    return {'schema_version':'m12-live-private-v1','milestone':'M12','source_run_id':run_id,
            'status':'prepared','started_at':m11.now(),'brief_id':None,'operations':{},
            'proof_notes':{'new_scientific_run_allowed':False,'human_attestation_allowed':False,
                           'unit_doubles_are_live_evidence':False}}


def inspect_existing(path,run_id):
    """No adapter construction, source read, mutation, key allocation or retry."""
    checker.identity(run_id);path=Path(path)
    assert not path.is_symlink() and path.is_file() and path.stat().st_size<=MAX_REPORT_BYTES
    raw=path.read_bytes();assert len(raw)<=MAX_REPORT_BYTES
    report=json.loads(raw)
    assert report['schema_version']=='m12-live-private-v1' and report['source_run_id']==run_id
    assert report['status'] in ('prepared','running','failed','passed')
    assert isinstance(report['operations'],dict) and len(report['operations'])<=16
    phases={}
    for label,operation in report['operations'].items():
        assert isinstance(label,str) and re.fullmatch(r'[a-z][a-z0-9_]{0,63}',label)
        assert operation['phase'] in ('submitted','received')
        checker.identity(operation['key']);phases[label]=operation['phase']
    return {'mode':'inspection_only','status':report['status'],'source_run_id':run_id,
            'operation_phases':phases,'report_sha256':sha256(raw).hexdigest()}


def verify_artifact(root,digest):
    """Read a bounded original content-addressed artifact, never a caller path."""
    checker.fingerprint(digest);root=Path(root)
    assert not root.is_symlink()
    root_fd=prefix_fd=source_fd=None
    try:
        root_fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        prefix_fd=os.open(digest[:2],os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=root_fd)
        source_fd=os.open(digest,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=prefix_fd)
        before=os.fstat(source_fd)
        assert stat.S_ISREG(before.st_mode) and 0<before.st_size<=MAX_SOURCE_BYTES
        hasher=sha256();total=0
        while chunk:=os.read(source_fd,65536):
            total+=len(chunk);assert total<=MAX_SOURCE_BYTES
            hasher.update(chunk)
        after=os.fstat(source_fd)
        assert total==before.st_size==after.st_size and before.st_mtime_ns==after.st_mtime_ns
        assert hasher.hexdigest()==digest
        return {'sha256':digest,'bytes':total}
    finally:
        for descriptor in (source_fd,prefix_fd,root_fd):
            if descriptor is not None:os.close(descriptor)


def project_source_hashes(citation,row,artifact):
    """Compare independently read immutable source bytes and exact quote location."""
    checker.closed(row,('chunk_id','document_id','version_id','source_span_id','chunk_text',
                        'declared_chunk_hash','span_text','document_version_content_hash'))
    checker.closed(artifact,('sha256','bytes'))
    checker.identity(citation['id'])
    for field in ('chunk_id','document_id','version_id','source_span_id'):
        checker.identity(str(row[field]));assert str(row[field])==citation[field]
    for field in ('chunk_text','span_text'):
        assert isinstance(row[field],str) and 0<len(row[field].encode())<=MAXIMUM
    chunk_hash=sha256(row['chunk_text'].encode()).hexdigest()
    assert chunk_hash==row['declared_chunk_hash']
    checker.fingerprint(row['document_version_content_hash'])
    assert row['document_version_content_hash']==artifact['sha256']
    checker.number(artifact['bytes'],MAX_SOURCE_BYTES,integer=True);assert artifact['bytes']>0
    start,end=citation['source_start'],citation['source_end']
    checker.number(start,integer=True);checker.number(end,integer=True)
    assert 0<=start<end<=len(row['span_text'])
    assert row['span_text'][start:end]==citation['quote'] and len(citation['quote'])==end-start
    return {'citation_id':citation['id'],'chunk_text_hash':chunk_hash,
            'source_span_text_hash':sha256(row['span_text'].encode()).hexdigest(),
            'document_version_content_hash':artifact['sha256'],'artifact_bytes':artifact['bytes']}


def validate_route(method,path):
    """Only bounded brief/export operations; human review is never allowed."""
    assert isinstance(path,str) and len(path)<=200
    if method=='GET':
        assert re.fullmatch(r'/api/(?:briefs/'+UUID_PATTERN+r'(?:\?revision='+UUID_PATTERN+r')?|exports/'+UUID_PATTERN+r')',path)
    elif method=='POST':
        assert re.fullmatch(r'/api/briefs(?:/'+UUID_PATTERN+r'/(?:verify|exports))?',path)
    elif method=='PATCH':
        assert re.fullmatch(r'/api/briefs/'+UUID_PATTERN,path)
    else: raise AssertionError('Operation not allowed')


def validate_source_route(method,path):
    assert method=='GET' and isinstance(path,str) and len(path)<=160
    assert re.fullmatch(r'/api/(?:runs/'+UUID_PATTERN+r'(?:/(?:evidence|overlap))?|contexts/'+UUID_PATTERN+r'|chunks/'+UUID_PATTERN+r')',path)


class LocalHTTP(AbstractContextManager):
    def __init__(self,*,transport=None,source_reads=False):
        import httpx
        assert type(source_reads) is bool
        self.source_reads=source_reads
        validator=validate_source_route if source_reads else validate_route
        self.validator=validator
        class FixedTransport(httpx.BaseTransport):
            def __init__(self):self.inner=transport if transport is not None else httpx.HTTPTransport(trust_env=False,retries=0)
            def handle_request(self,request):
                value=str(request.url)
                assert value.startswith(BASE+'/')
                validator(request.method,value[len(BASE):])
                assert request.headers.get('Origin')==BASE and request.headers.get('Accept-Encoding')=='identity'
                response=self.inner.handle_request(request)
                if 300<=response.status_code<400:
                    response.close()
                    raise HarnessFailure('M12 acceptance refuses redirects')
                return response
            def close(self):self.inner.close()
        self.http=httpx.Client(base_url=BASE,transport=FixedTransport(),trust_env=False,follow_redirects=False,
                               headers={'Origin':BASE,'Accept-Encoding':'identity'},timeout=httpx.Timeout(25,connect=3))

    def json(self,method,path,*,body=None,key=None,expected=(200,)):
        import httpx
        self.validator(method,path)
        assert isinstance(expected,tuple) and expected and set(expected)<={200,201,409}
        if method!='GET':
            assert isinstance(body,dict)
            checker.identity(key)
            checker.bounded_json(body,32768)
        else: assert body is None and key is None
        headers={'Accept-Encoding':'identity'}
        if key is not None:headers['Idempotency-Key']=key
        with m11._aggregate_deadline(25) as end:
            remaining=m11._remaining(end)
            kwargs={'headers':headers,'timeout':httpx.Timeout(remaining,connect=min(3,remaining),read=min(25,remaining),write=min(3,remaining),pool=min(3,remaining))}
            if body is not None:kwargs['json']=body
            with self.http.stream(method,path,**kwargs) as response:
                assert response.status_code in expected,'Required M12 HTTP status did not match'
                assert response.headers.get('content-type','').split(';',1)[0].lower()=='application/json'
                raw=bytearray()
                for part in m11._bounded_chunks(response,end,6100000 if self.source_reads and path.endswith('/overlap') else MAXIMUM):raw.extend(part)
                value=json.loads(raw)
                assert isinstance(value,dict)
                return value

    def close(self):self.http.close()
    def __exit__(self,*args):self.close()


class MutationJournal:
    """Persist intent before egress; one label may be attempted only once."""
    def __init__(self,adapter,output,report):self.adapter,self.output,self.report=adapter,Path(output),report

    def submit(self,label,method,path,body,*,expected=(200,)):
        assert isinstance(label,str) and re.fullmatch(r'[a-z][a-z0-9_]{0,63}',label)
        assert label not in self.report['operations']
        validate_route(method,path);assert method!='GET'
        body=copy.deepcopy(body)
        key=str(uuid4())
        operation={'method':method,'path':path,'body':body,'key':key,'phase':'submitted','submitted_at':m11.now(),
                   'request_hash':request_hash(method,path,body)}
        self.report['operations'][label]=operation
        self.report['checking_phase']=label
        save_private(self.output,self.report)
        response=self.adapter.json(method,path,body=body,key=key,expected=expected)
        operation.update(phase='received',received_at=m11.now(),response=response)
        save_private(self.output,self.report)
        return response


def verify_transition(created,verified,edited,failed,historical,facts):
    """Cross-version assertions are separate from individual wire validation."""
    for view in (created,verified,edited,failed,historical):proof.verify_brief(view,facts)
    assert len({v['id'] for v in (created,verified,edited,failed,historical)})==1
    assert created['revision']==1 and created['status']=='draft'
    assert created['verification'] is created['review'] is None
    assert verified['revision_id']==created['revision_id'] and verified['content']==created['content']
    assert verified['content_hash']==created['content_hash'] and verified['status']=='verified'
    assert verified['verification']['status']=='passed' and verified['review'] is None
    assert edited['revision']==2 and edited['revision_id']!=verified['revision_id']
    assert edited['content_hash']!=verified['content_hash'] and edited['content']!=verified['content']
    assert edited['status']=='draft' and edited['verification'] is edited['review'] is None
    assert failed['revision_id']==edited['revision_id'] and failed['content']==edited['content']
    assert failed['content_hash']==edited['content_hash'] and failed['status']=='draft'
    assert failed['verification']['status']=='failed' and failed['review'] is None
    assert failed['verification']['id']!=verified['verification']['id']
    assert any(i['code']=='CLAIM_TEXT_CHANGED' for i in failed['issues'])
    assert historical['revision_id']==verified['revision_id'] and historical['is_current'] is False
    assert historical['current_revision_id']==failed['revision_id']
    mutable_navigation={'current_revision_id','is_current','history'}
    assert {k:v for k,v in historical.items() if k not in mutable_navigation}=={k:v for k,v in verified.items() if k not in mutable_navigation}
    old_history={r['id']:r for r in verified['history']}
    assert {r['id']:r for r in historical['history'] if r['id'] in old_history}==old_history
    assert all(v['basis_hash']==created['basis_hash'] for v in (verified,edited,failed,historical))
    return {'scope':'revision_transition','original_revision_id':created['revision_id'],
            'edited_revision_id':edited['revision_id'],'historical_immutable':True}


def read_original_records(source,run,pins,details,citations):
    """Scoped immutable records; neither brief tables nor export hashes are proof."""
    from uuid import UUID
    workspace=source.settings.workspace_id
    for field in ('run_id','corpus_snapshot_id','evidence_registry_snapshot_id'):checker.identity(run[field])
    assert pins['run_id']==run['run_id'] and pins['corpus_snapshot_id']==run['corpus_snapshot_id']
    checker.distinct([x['id'] for x in citations],24)
    with source.connection() as c:
        c.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        row=c.execute('SELECT /* m12:run */ profile,scope,registry_hash,registry_snapshot_id,configuration_hash,source_revoked_at '
            'FROM review_runs WHERE workspace_id=%s AND id=%s AND octet_length(scope::text)<=2000000 AND octet_length(profile::text)<=32768',
            (workspace,run['run_id'])).fetchone()
        assert row and row['source_revoked_at'] is None
        assert proof.digest(row['profile'])==row['configuration_hash']==run['configuration_hash']
        assert str(row['registry_snapshot_id'])==run['evidence_registry_snapshot_id']
        parent=row['scope']['parent'];assert parent['id']==pins['dense_snapshot_id']
        fields=('document_id','version_id','metadata_revision_id','chunk_set_id')
        assert [{k:m[k] for k in fields} for m in parent['members']]==pins['members']
        hybrid=c.execute('SELECT /* m12:hybrid */ dense_snapshot_id,configuration_hash,frozen FROM hybrid_snapshots '
            'WHERE workspace_id=%s AND id=%s AND octet_length(frozen::text)<=2000000',
            (workspace,run['corpus_snapshot_id'])).fetchone()
        assert hybrid and str(hybrid['dense_snapshot_id'])==pins['dense_snapshot_id']
        assert hybrid['configuration_hash']==row['scope']['hybrid_configuration_hash']
        assert [{k:m[k] for k in fields} for m in hybrid['frozen']['members']]==pins['members']
        registry=c.execute('SELECT /* m12:registry */ s.payload,s.dataset_id,d.kind FROM registry_snapshots s '
            'JOIN registry_datasets d ON d.workspace_id=s.workspace_id AND d.id=s.dataset_id '
            'WHERE s.workspace_id=%s AND s.id=%s AND octet_length(s.payload::text)<=2000000',
            (workspace,run['evidence_registry_snapshot_id'])).fetchone()
        assert registry and registry['kind']=='research'
        snapshot=registry['payload'];assert proof.digest(snapshot)==row['registry_hash']
        assert snapshot['id']==run['evidence_registry_snapshot_id'] and snapshot['revision']==run['registry_revision']
        assert snapshot['dataset_id']==str(registry['dataset_id'])
        checker.distinct(snapshot['record_revision_ids'],200)
        records=[r['payload'] for r in c.execute('SELECT /* m12:records */ payload FROM registry_record_revisions '
            'WHERE workspace_id=%s AND dataset_id=%s AND id=ANY(%s) AND octet_length(payload::text)<=65536 LIMIT 201',
            (workspace,registry['dataset_id'],[UUID(x) for x in snapshot['record_revision_ids']])).fetchall()]
        assert len(records)==len(snapshot['record_revision_ids']) and {r['revision_id'] for r in records}==set(snapshot['record_revision_ids'])
        assertion_ids=sorted({i for r in records for i in r['source_assertion_ids']});checker.distinct(assertion_ids,200)
        assertions=[r['payload'] for r in c.execute('SELECT /* m12:assertions */ payload FROM registry_assertions '
            'WHERE workspace_id=%s AND dataset_id=%s AND id=ANY(%s) AND octet_length(payload::text)<=65536 LIMIT 201',
            (workspace,registry['dataset_id'],[UUID(x) for x in assertion_ids])).fetchall()]
        assert len(assertions)==len(assertion_ids) and {a['id'] for a in assertions}==set(assertion_ids)
        draft_ids=sorted({a['_draft_id'] for a in assertions});checker.distinct(draft_ids,200)
        origin_rows=c.execute('SELECT /* m12:origins */ ed.id AS draft_id,cx.id AS context_id,sr.id AS search_id,'
            'hs.id AS hybrid_snapshot_id,ds.id AS dense_snapshot_id,hs.frozen AS hybrid_frozen,ds.frozen AS dense_frozen '
            'FROM evidence_drafts ed JOIN contexts cx ON cx.id=ed.context_id AND cx.workspace_id=ed.workspace_id '
            'JOIN hybrid_searches sr ON sr.id=cx.search_id AND sr.workspace_id=cx.workspace_id '
            'JOIN hybrid_snapshots hs ON hs.id=sr.snapshot_id AND hs.workspace_id=sr.workspace_id '
            'JOIN dense_snapshots ds ON ds.id=hs.dense_snapshot_id AND ds.workspace_id=hs.workspace_id '
            'WHERE ed.workspace_id=%s AND ed.id=ANY(%s) AND octet_length(hs.frozen::text)<=2000000 '
            'AND octet_length(ds.frozen::text)<=2000000 LIMIT 201',(workspace,[UUID(x) for x in draft_ids])).fetchall()
        assert len(origin_rows)==len(draft_ids)
        origins={str(r['draft_id']):{k:(str(v) if k.endswith('_id') else v) for k,v in r.items()} for r in origin_rows}
        dependencies=proof.source_dependencies(pins['members'],assertions,origins)
        chunk_set_ids=[m['chunk_set_id'] for m in pins['members']];checker.distinct(chunk_set_ids,100)
        configs=c.execute('SELECT /* m12:configs */ id,document_id,document_version_id,payload FROM chunk_sets '
            'WHERE workspace_id=%s AND id=ANY(%s) AND octet_length(payload::text)<=65536 LIMIT 101',
            (workspace,[UUID(x) for x in chunk_set_ids])).fetchall()
        assert len(configs)==len(chunk_set_ids) and {str(r['id']) for r in configs}==set(chunk_set_ids)
        members={m['chunk_set_id']:m for m in pins['members']}
        for r in configs:
            member=members[str(r['id'])]
            assert str(r['document_id'])==member['document_id'] and str(r['document_version_id'])==member['version_id']
            checker.fingerprint(r['payload']['config_hash'])
        hashes=sorted({r['payload']['config_hash'] for r in configs})
        spans={};versions={};artifacts={}
        for citation in citations:
            raw=c.execute("SELECT /* m12:source */ ch.id AS chunk_id,ch.document_id,ch.document_version_id AS version_id,sp.id AS source_span_id,"
                "ch.payload->>'text' AS chunk_text,ch.payload->>'text_hash' AS declared_chunk_hash,sp.payload->>'raw_text' AS span_text,"
                "dv.content_hash AS document_version_content_hash,dv.payload->>'artifact_uri' AS artifact_uri "
                'FROM chunks ch JOIN document_versions dv ON dv.workspace_id=ch.workspace_id AND dv.id=ch.document_version_id AND dv.document_id=ch.document_id '
                'JOIN source_spans sp ON sp.workspace_id=ch.workspace_id AND sp.document_version_id=dv.id '
                'WHERE ch.workspace_id=%s AND ch.id=%s AND ch.document_id=%s AND ch.document_version_id=%s AND sp.id=%s '
                'AND octet_length(ch.payload::text)<=2000000 AND octet_length(sp.payload::text)<=2000000',
                (workspace,citation['chunk_id'],citation['document_id'],citation['version_id'],citation['source_span_id'])).fetchone()
            assert raw
            raw=dict(raw);artifact_uri=raw.pop('artifact_uri')
            for field in ('chunk_id','document_id','version_id','source_span_id'):raw[field]=str(raw[field])
            digest=raw['document_version_content_hash'];assert artifact_uri=='sha256:'+digest
            version=citation['version_id']
            if digest not in artifacts:artifacts[digest]=verify_artifact(source.settings.artifact_dir,digest)
            project_source_hashes(citation,raw,artifacts[digest])
            detail=details[citation['chunk_id']]['chunk']
            assert detail['text']==raw['chunk_text'] and detail['text_hash']==raw['declared_chunk_hash']
            if citation['source_span_id'] in spans:assert spans[citation['source_span_id']]==raw['span_text']
            spans[citation['source_span_id']]=raw['span_text'];versions[version]=digest
    result={'run_profile':row['profile'],'registry_hash':row['registry_hash'],'corpus_date':hybrid['frozen']['created_at'],
            'hybrid_configuration_hash':hybrid['configuration_hash'],'chunk_configuration_hashes':hashes,
            'source_spans':spans,'document_version_hashes':versions,'source_dependencies':dependencies,
            'registry_snapshot':snapshot,'registry_records':records,'registry_assertions':assertions,
            'registry_origin_corpora':origins,'artifact_proofs':artifacts}
    checker.bounded_json(result,MAX_REPORT_BYTES)
    return result


def verify_no_scientific_work(before,after,facts):
    """M12 must leave the entire original journal/checkpoint/usage unchanged."""
    checker._audit(before);checker._audit(after)
    assert before==after and before['run']==facts['run']
    assert before['run']['status'] in ('completed','degraded')
    draft=facts['evidence']['draft'];assert draft is not None
    assert set(before['evidence_ids'])=={x['id'] for x in draft['evidence']}
    assert set(before['citation_ids'])=={x['id'] for x in draft['citations']}
    return {'scope':'unchanged_scientific_run','run_id':before['run']['run_id'],
            'new_scientific_calls':0,'unchanged_journal_entries':len(before['calls']),
            'unchanged_stage_results':len(before['stages']),'checkpoint_unchanged':True,
            'usage_unchanged':True,'source_artifact_ids_unchanged':True}


def verify_restoration(original,failed,restored,verified,facts):
    for view in (original,failed,restored,verified):proof.verify_brief(view,facts)
    assert restored['revision']==3 and verified['revision']==3
    assert restored['id']==verified['id']==original['id']==failed['id']
    assert restored['revision_id'] not in (original['revision_id'],failed['revision_id'])
    assert restored['content']==verified['content']==original['content']
    assert restored['content_hash']==verified['content_hash']==original['content_hash']
    assert restored['verification'] is restored['review'] is None and restored['status']=='draft'
    assert verified['revision_id']==restored['revision_id'] and verified['status']=='verified' and verified['review'] is None
    assert verified['verification']['id'] not in (original['verification']['id'],failed['verification']['id'])
    assert verified['verification']['status']=='passed'
    previous={row['id']:row for row in failed['history']}
    assert {row['id']:row for row in verified['history'] if row['id'] in previous}==previous
    assert all(view['basis_hash']==original['basis_hash'] for view in (failed,restored,verified))
    return {'scope':'restored_original_content','revision':3,'revision_id':verified['revision_id'],
            'new_verification_id':verified['verification']['id'],'human_review_claimed':False}


class Harness:
    """Bounded deterministic local writes, never scientific admission or review."""
    def __init__(self,adapter,output,report):
        self.adapter,self.output,self.report=adapter,Path(output),report
        self.journal=MutationJournal(adapter,output,report)

    def save(self,phase=None):
        if phase:self.report['checking_phase']=phase
        checker.bounded_json(self.report,MAX_REPORT_BYTES)
        save_private(self.output,self.report)

    def mutate(self,label,method,path,body,*,kind='brief',expected=(200,)):
        result=self.journal.submit(label,method,path,body,expected=expected)
        if kind=='error':
            checker.closed(result,('code','message','request_id','retryable'))
            checker.identity(result['request_id']);assert result['retryable'] is False
            assert result['code']=='VERIFICATION_REQUIRED'
            assert result['message']=='Verified export requires passing checks for this exact revision.'
            return result
        checker.closed(result,(kind,'reused'));assert result['reused'] is False
        value=result[kind]
        assert value['run_id']==self.report['source_run_id']
        if kind=='export':
            assert value['brief_id']==path.split('/')[3]
            assert all(value[field]==body[field] for field in ('format','mode'))
            assert value['revision_id']==body['expected_revision_id']
        elif path=='/api/briefs':
            assert value['run_id']==body['run_id'] and value['revision']==1
            assert value['content']=={'claims':body['claims'],'notes':body['notes']}
            assert value['verification'] is value['review'] is None and value['status']=='draft'
        else:
            assert value['id']==path.split('/')[3]
            if method=='PATCH':
                assert value['content']=={'claims':body['claims'],'notes':body['notes']}
                assert value['revision_id']!=body['expected_revision_id']
                current=next(row for row in value['history'] if row['id']==value['revision_id'])
                assert current['parent_revision_id']==body['expected_revision_id']
                assert value['verification'] is value['review'] is None and value['status']=='draft'
            else:
                assert value['revision_id']==body['expected_revision_id']
        return value

    def pair(self,prefix,view,mode,facts):
        values=[]
        for format in ('markdown','json'):
            value=self.mutate(prefix+'_'+format,'POST','/api/briefs/'+view['id']+'/exports',
                {'expected_revision_id':view['revision_id'],'format':format,'mode':mode},kind='export',expected=(201,))
            proof.verify_export(value,view)
            readback=self.adapter.json('GET','/api/exports/'+value['id'])
            assert readback==value,'Saved export differs from its creation response'
            values.append(value)
        self.report['proofs'][prefix]=proof.verify_export_pair(*values,view,facts)
        self.report.setdefault('exports',{})[prefix]=values
        self.save()
        return values

    def execute(self):
        r=self.report;assert r['status']=='prepared' and not r['operations'] and r['brief_id'] is None
        run_id=r['source_run_id'];checker.identity(run_id)
        try:
            r.update(status='running',proofs={});self.save('original_source_proof')
            before=self.adapter.capture(run_id);checker._audit(before)
            facts=self.adapter.source_facts(run_id);proof._source(facts)
            assert before['run']==facts['run'] and before['run']['status'] in ('completed','degraded')
            draft=facts['evidence']['draft'];assert draft and not proof.unverified_run_context(draft)
            claims=[{'claim_id':x['id'],'text':x['claim_text']} for x in draft['claims'] if x['verification_status']=='supported']
            assert claims and len(claims)<=8
            r.update(original_audit=before,source_facts=facts);self.save()
            created=self.mutate('create','POST','/api/briefs',{'run_id':run_id,'claims':claims,'notes':'',
                'acknowledge_partial':before['run']['answer_status'] in ('partial','insufficient')},expected=(201,))
            proof.verify_brief(created,facts);r['brief_id']=created['id'];self.save()
            route='/api/briefs/'+created['id']
            verified=self.mutate('verify_original','POST',route+'/verify',{'expected_revision_id':created['revision_id']})
            proof.verify_brief(verified,facts);assert verified['status']=='verified'
            original_exports=self.pair('verified',verified,'verified',facts)
            edited=self.mutate('edit_unsupported','PATCH',route,{'expected_revision_id':verified['revision_id'],
                'claims':[{'claim_id':claims[0]['claim_id'],'text':'Three independent studies establish a therapeutic benefit.'}],
                'notes':'Synthetic acceptance-test edit; not a research conclusion.'})
            proof.verify_brief(edited,facts);assert edited['status']=='draft' and edited['verification'] is edited['review'] is None
            failed=self.mutate('verify_unsupported','POST',route+'/verify',{'expected_revision_id':edited['revision_id']})
            proof.verify_brief(failed,facts);assert failed['status']=='draft' and failed['verification']['status']=='failed'
            self.mutate('rejected_verified_export','POST',route+'/exports',{'expected_revision_id':failed['revision_id'],
                'format':'markdown','mode':'verified'},kind='error',expected=(409,))
            self.pair('draft',failed,'draft',facts)
            self.save('historical_revision_readback')
            historical=self.adapter.json('GET',route+'?revision='+verified['revision_id'])
            r['proofs']['revision_transition']=verify_transition(created,verified,edited,failed,historical,facts)
            r['historical_before_restore']=historical
            for value in original_exports:assert self.adapter.json('GET','/api/exports/'+value['id'])==value
            restored=self.mutate('restore_original','PATCH',route,{'expected_revision_id':failed['revision_id'],**copy.deepcopy(created['content'])})
            proof.verify_brief(restored,facts);assert restored['status']=='draft' and restored['verification'] is restored['review'] is None
            restored_verified=self.mutate('verify_restored','POST',route+'/verify',{'expected_revision_id':restored['revision_id']})
            r['proofs']['restoration']=verify_restoration(verified,failed,restored,restored_verified,facts)
            self.pair('restored',restored_verified,'verified',facts)
            self.save('final_current_source_proof')
            final_view=self.adapter.json('GET',route);assert final_view==restored_verified
            final_facts=self.adapter.source_facts(run_id);proof._source(final_facts)
            assert final_facts==facts,'Original current source proof changed during M12 acceptance'
            after=self.adapter.capture(run_id)
            r['proofs']['no_scientific_work']=verify_no_scientific_work(before,after,final_facts)
            r.update(final_audit=after,final_source_facts=final_facts,final_brief=final_view,
                     final_revision_id=final_view['revision_id'],status='passed',finished_at=m11.now())
            self.save('complete');return r
        except (Exception,KeyboardInterrupt):
            r.update(status='failed',failed_phase=r.get('checking_phase'),finished_at=m11.now(),
                     safe_error='M12 acceptance stopped. Preserve the existing private report; do not automatically repeat mutations.')
            self.save();raise


class ReadOnlySource:
    """Reuse inspected M11 readers, exposing no admission/provider/worker methods."""
    connection=m11.ActualLocal.connection
    capture=m11.ActualLocal.capture
    source_pins=m11.ActualLocal.source_pins
    get_run=m11.ActualLocal.get_run
    evidence=m11.ActualLocal.evidence
    sources=m11.ActualLocal.sources
    overlap=m11.ActualLocal.overlap

    def __init__(self,output):
        import sys
        sys.path.insert(0,str(ROOT/'services/api'))
        from app.config import Settings
        self.settings=Settings();self.output=Path(output)
        self.http=LocalHTTP(source_reads=True)

    def request(self,method,path,*,body=None,key=None):
        validate_source_route(method,path)
        assert body is None and key is None
        return self.http.json('GET',path)

    def close(self):self.http.close()


class ActualLocal:
    """Constructed only after explicit CLI opt-in and exclusive report admission."""
    def __init__(self,output):
        self.http=LocalHTTP()
        try:self.source=ReadOnlySource(output)
        except BaseException:self.http.close();raise

    def json(self,*args,**kwargs):return self.http.json(*args,**kwargs)
    def capture(self,run_id):
        value=self.source.capture(run_id);checker._audit(value);return value

    def source_facts(self,run_id):
        checker.identity(run_id)
        run=self.source.get_run(run_id);checker.verify_run(run)
        assert run['status'] in ('completed','degraded') and run['draft_id'] and run['context_id']
        evidence=self.source.evidence(run_id)
        assert evidence['availability']=='available' and evidence['draft']
        context,details=self.source.sources(run['context_id'])
        pins=self.source.source_pins(run_id)
        overlap=self.source.overlap(run_id)
        value={'run':run,'evidence':evidence,'context':context,'details':details,'source_pins':pins,'overlap':overlap,
               **read_original_records(self.source,run,pins,details,evidence['draft']['citations'])}
        proof._source(value)
        return value

    def close(self):
        try:self.http.close()
        finally:self.source.close()


def main(argv=None):
    """Only the approved saved M11 run; an existing report is inspection-only."""
    import argparse
    import fcntl
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--run',type=UUID,default=UUID(SOURCE_RUN_ID))
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(argv)
    if not args.live:parser.error('--live is required; no live check ran')
    output=report=adapter=None;existing=False
    try:
        assert str(args.run)==SOURCE_RUN_ID,'Only the approved original M11 run may be reused'
        output=validate_output(args.output)
        output.parent.mkdir(parents=True,exist_ok=True)
        lock_path=output.with_name(output.name+'.lock');assert not lock_path.is_symlink()
        lock=os.open(lock_path,os.O_CREAT|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        try:
            os.fchmod(lock,0o600);fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if output.exists():
                existing=True
                summary=inspect_existing(output,SOURCE_RUN_ID)
                print(json.dumps(summary));return 0 if summary['status']=='passed' else 1
            report=new_report(SOURCE_RUN_ID)
            save_private(output,report,exclusive=True)
            report['checking_phase']='dependency_setup';save_private(output,report)
            adapter=ActualLocal(output)
            result=Harness(adapter,output,report).execute()
            print(json.dumps({'status':result['status'],'scope':'actual_local_m12','brief_id':result['brief_id'],
                              'revision_id':result['final_revision_id'],'source_run_id':SOURCE_RUN_ID,
                              'new_scientific_calls':0,'human_review_claimed':False}))
            return 0
        finally:os.close(lock)
    except (Exception,KeyboardInterrupt):
        if report is not None and output is not None and not existing and report.get('status')!='failed':
            report.update(status='failed',failed_phase=report.get('checking_phase'),finished_at=m11.now(),
                          safe_error='M12 acceptance stopped. Preserve the existing private report; do not automatically repeat mutations.')
            save_private(output,report)
        print(json.dumps({'status':'failed','safe_error':'M12 acceptance stopped; inspect the preserved private report before further work.'}))
        return 1
    finally:
        if adapter:adapter.close()


if __name__=='__main__':raise SystemExit(main())
