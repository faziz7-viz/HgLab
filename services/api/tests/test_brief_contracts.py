"""Input gates: malformed identities, unsupported prose channels and stale bindings."""
import importlib
from uuid import UUID
import pytest
from pydantic import ValidationError


def contracts():
    return importlib.import_module('app.briefs.contracts')


def uid(n): return str(UUID(int=n))


def valid_create():
    return {'run_id':uid(1),'claims':[{'claim_id':uid(2),'text':'The model predicted fibrosis.'}],
            'notes':'','acknowledge_partial':False}


def test_contracts_exist_before_brief_http_can_accept_content():
    assert importlib.util.find_spec('app.briefs.contracts') is not None


@pytest.mark.parametrize('fault',['unknown','count','citation','duplicate','uppercase','short_uuid','bad_control','secret','long_text','long_notes','bool_ack','too_many','empty_text'])
def test_create_rejects_malformed_or_forged_scientific_inputs(fault):
    body=valid_create()
    if fault=='unknown':body['workspace_id']=uid(9)
    if fault=='count':body['count']=3
    if fault=='citation':body['claims'][0]['citations']=[uid(9)]
    if fault=='duplicate':body['claims']*=2
    if fault=='uppercase':body['run_id']='AAAAAAAA-0000-0000-0000-000000000001'
    if fault=='short_uuid':body['run_id']='1'
    if fault=='bad_control':body['claims'][0]['text']='bad\x00text'
    if fault=='secret':body['notes']='sk-proj-'+('a'*48)
    if fault=='long_text':body['claims'][0]['text']='a'*2001
    if fault=='long_notes':body['notes']='a'*4001
    if fault=='bool_ack':body['acknowledge_partial']=1
    if fault=='too_many':body['claims']=[{'claim_id':uid(i+10),'text':'text'} for i in range(9)]
    if fault=='empty_text':body['claims'][0]['text']='  '
    with pytest.raises(ValidationError):contracts().CreateInput.model_validate(body)


def test_create_preserves_exact_supported_wording_without_normalization():
    body=valid_create();body['claims'][0]['text']='  Exact wording.\n'
    assert contracts().CreateInput.model_validate(body).model_dump(mode='json')==body


@pytest.mark.parametrize('body',[{'expected_revision_id':uid(1),'verification_id':uid(2),'attest_human':False,'reason':'Reviewed.'},
                                 {'expected_revision_id':uid(1),'verification_id':uid(2),'attest_human':1,'reason':'Reviewed.'},
                                 {'expected_revision_id':uid(1),'verification_id':uid(2),'attest_human':True,'reason':''}])
def test_review_requires_explicit_true_and_reason(body):
    with pytest.raises(ValidationError):contracts().ReviewInput.model_validate(body)


def test_export_does_not_accept_client_metadata_or_unspecified_mode():
    body={'expected_revision_id':uid(1),'format':'markdown','mode':'verified'}
    assert contracts().ExportInput.model_validate(body).format=='markdown'
    for invalid in ({**body,'filename':'../../secret'}, {**body,'format':'pdf'}, {k:v for k,v in body.items() if k!='mode'}):
        with pytest.raises(ValidationError):contracts().ExportInput.model_validate(invalid)


def test_manifest_contract_excludes_unchecked_citation_rationale():
    models=contracts()
    assert hasattr(models,'ManifestCitation')
    assert 'rationale' not in models.ManifestCitation.model_fields


def service_fixture():
    import json
    from pathlib import Path
    return json.loads(Path(__file__).with_name('fixtures').joinpath('m12-service-output.json').read_text())


def test_saved_legacy_brief_export_remains_byte_identical():
    from app.briefs.render import artifact
    fixture=service_fixture()
    view=contracts().BriefView.model_validate(fixture['verified']['brief']).model_dump(mode='json')
    assert view['provenance']['configuration']['evidence_checker_version']=='m08-v4'
    for kind in ('json','markdown'):
        saved=fixture['verified_'+kind]['export']
        content,markdown_hash,manifest_hash=artifact(view,saved['id'],saved['created_at'],kind,'verified')
        assert content==saved['content']
        assert markdown_hash==saved['markdown_sha256'] and manifest_hash==saved['manifest_sha256']


@pytest.mark.parametrize('fault',['verification_revision','verification_content','verification_basis','review_verification','history_gap','history_id','current_head','history_parent'])
def test_green_brief_projection_cannot_bind_foreign_check_or_history(fault):
    value=service_fixture()['verified']['brief']
    if fault=='verification_revision':value['verification']['revision_id']=uid(991)
    if fault=='verification_content':value['verification']['content_hash']='f'*64
    if fault=='verification_basis':value['verification']['basis_hash']='f'*64
    if fault=='review_verification':
        value['status']='reviewed';value['review']={'id':uid(992),'revision_id':value['revision_id'],'verification_id':uid(993),'method':'human_attestation','reviewer_id':'local-human-attested','created_at':value['verification']['checked_at'],'reason_hash':'f'*64}
    if fault=='history_gap':value['history'][0]['revision']=2
    if fault=='history_id':value['history'][0]['id']=uid(992)
    if fault=='current_head':value['current_revision_id']=uid(993);value['is_current']=False
    if fault=='history_parent':value['history'][0]['parent_revision_id']=uid(994)
    with pytest.raises(ValidationError):contracts().BriefView.model_validate(value)


@pytest.mark.parametrize('fault',['content_bytes','content_sha','markdown_sha','json_sha','mime','extension','brief_filename','revision_filename','id_filename'])
def test_download_contract_binds_bytes_hashes_and_safe_filename(fault):
    fixture=service_fixture();value=fixture['verified_json' if fault=='json_sha' else 'verified_markdown']['export']
    if fault=='content_bytes':value['content_bytes']+=1
    if fault=='content_sha':value['content_sha256']='f'*64
    if fault=='markdown_sha':value['markdown_sha256']='f'*64
    if fault=='json_sha':value['manifest_sha256']='f'*64
    if fault=='mime':value['media_type']='application/json; charset=utf-8'
    if fault=='extension':value['filename']=value['filename'][:-2]+'json'
    if fault=='brief_filename':value['brief_id']=uid(992)
    if fault=='revision_filename':value['revision']+=1
    if fault=='id_filename':value['id']=uid(993)
    with pytest.raises(ValidationError):contracts().ExportView.model_validate(value)


def test_context_grouping_is_lossless_at_paragraph_boundary_and_rejects_overflow():
    from app.briefs.render import context_paragraphs
    values=['a'*5980,'b'*5980,'c'*6000,'d'*6000]
    result=context_paragraphs(values)
    assert '\n\n'.join(result)=='\n\n'.join('Unverified original run context: '+value for value in values)
    assert all(len(p)<=12000 for p in result)
    with pytest.raises(ValueError):context_paragraphs(['a'*12000])
    with pytest.raises(ValueError):context_paragraphs(['b'*11000]*39)


def test_markdown_escapes_raw_html_links_and_heading_in_untrusted_draft_prose():
    from app.briefs.render import markdown
    view=service_fixture()['edited']['brief']
    view['presentation']['sections'][1]['paragraphs']=['<script>alert("example")</script>\n# heading [link](https://example.com) ![image](x)']
    output=markdown(view,'draft')
    assert '<script>' not in output and '&lt;script&gt;' in output
    assert '\n# heading' not in output and '[link](https://example.com)' not in output
    assert 'DRAFT — NOT VERIFIED' in output


def resolution_input(action='create'):
    return {'action':action,'run_id':uid(1),'brief_id':None if action=='create' else uid(2),
            'expected_revision_id':None if action=='create' else uid(3),'body_sha256':'a'*64}


def test_operation_resolution_contract_exists_and_admits_only_opaque_bindings():
    assert hasattr(contracts(),'ResolveInput')
    body=resolution_input()
    assert contracts().ResolveInput.model_validate(body).model_dump(mode='json')==body
    for invalid in ({**body,'claims':[]},{**body,'reason':'Original prose'},{**body,'brief_id':uid(2)},
                    {**resolution_input('edit'),'expected_revision_id':None},{**body,'body_sha256':'A'*64}):
        with pytest.raises(ValidationError):contracts().ResolveInput.model_validate(invalid)


@pytest.mark.parametrize('action',['create','edit','verify','review','export'])
def test_operation_resolution_receipt_is_bound_to_exact_original_operation(action):
    assert hasattr(contracts(),'OperationResolution')
    binding=resolution_input(action)
    receipt={'brief_id':uid(2),'revision_id':uid(4) if action in ('create','edit') else uid(3),
             'revision':1 if action=='create' else 2,'parent_revision_id':None if action=='create' else uid(3) if action=='edit' else uid(5),
             'verification_id':uid(6) if action in ('verify','review') else None,
             'review_id':uid(7) if action=='review' else None,'export_id':uid(8) if action=='export' else None}
    value={'schema_version':'m12-operation-resolution-v1','key':uid(9),**binding,'status':'committed','receipt':receipt}
    assert contracts().OperationResolution.model_validate(value).status=='committed'
    assert contracts().OperationResolution.model_validate({**value,'status':'retired','receipt':None}).status=='retired'
    for invalid in ({**value,'receipt':None},{**value,'status':'retired'},
                    {**value,'receipt':{**receipt,'brief_id':uid(99)}} if action!='create' else {**value,'receipt':{**receipt,'revision':2}},
                    {**value,'receipt':{**receipt,'notes':'Purged prose'}}):
        with pytest.raises(ValidationError):contracts().OperationResolution.model_validate(invalid)


def test_resolution_service_and_canonical_browser_hash_exist():
    from app.briefs import service
    assert hasattr(service.BriefService,'resolve_operation')
    assert hasattr(service,'browser_body_sha256')
    from hashlib import sha256
    body={'notes':'β 🧬','claims':[],'acknowledge_partial':False,'run_id':uid(1)}
    canonical='{"acknowledge_partial":false,"claims":[],"notes":"β 🧬","run_id":"'+uid(1)+'"}'
    assert service.browser_body_sha256(body)==sha256(canonical.encode('utf-8')).hexdigest()
