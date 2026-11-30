"""Pure independent proof checks; real M12 parity fixtures arrive from service tests."""
import copy
import importlib.util
from pathlib import Path
import pytest
from test_m11_smoke import evidence_sample

ROOT=Path(__file__).resolve().parents[3]


def checker():
    path=ROOT/'scripts/m12_smoke.py';assert path.is_file(), 'M12 independent checker missing'
    spec=importlib.util.spec_from_file_location('m12_checker_under_test',path)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m


def test_only_exact_versioned_support_notice_is_trusted_context():
    m=checker();draft=evidence_sample()[1]['draft']
    assert m.unverified_run_context(draft) is False
    draft['limitations']=[m.MACHINE_SUPPORT_NOTICE]
    assert m.unverified_run_context(draft) is False


@pytest.mark.parametrize('where', ['limitations','unanswered_questions','conflicts','claim','evidence','changed_notice'])
def test_unchecked_model_context_blocks_verified_content_even_when_claim_excluded(where):
    m=checker();draft=copy.deepcopy(evidence_sample()[1]['draft'])
    if where in ('limitations','unanswered_questions','conflicts'):draft[where]=['Unverified model conclusion']
    elif where=='claim':draft['claims'][0]['limitations']=['Unverified model conclusion']
    elif where=='evidence':draft['evidence'][0]['limitations']=['Unverified model conclusion']
    else:draft['limitations']=[m.MACHINE_SUPPORT_NOTICE+' Thus a drug works.']
    assert m.unverified_run_context(draft) is True


def service_fixture():
    import json
    value=json.loads((ROOT/'services/api/tests/fixtures/m12-service-output.json').read_text())
    assert value['fixture_metadata']=={'synthetic':True,'provider_double':True,'live_evidence':False,'human_review_performed':False}
    return value


@pytest.mark.parametrize('name',['created','verified','edited','failed_verification','historical','unavailable'])
def test_actual_service_produced_view_preserves_source_and_status_contract(name):
    data=service_fixture();view=data[name].get('brief',data[name]);m=checker()
    assert m.verify_brief(view,data['source_facts'])['revision_id']==view['revision_id']


@pytest.mark.parametrize('fault',['foreign_run','foreign_snapshot','foreign_query','foreign_filter','wrong_date','forged_config',
 'source_hash','span_hash','version_hash','reference_metadata','reference_count','extra_reference','reordered_numbers',
 'forged_count','summed_participants','selected_scope_count','foreign_claim','edited_verified','notes_verified','context_verified',
 'extra_conclusion','missing_section','unknown_section','reviewed_without_review','extra_review','foreign_verification',
 'foreign_basis','history_revision','history_content','missing_current_history','unavailable_payload','extra_manifest_field'])
def test_forged_brief_proofs_are_rejected(fault):
    d=service_fixture();v=d['verified']['brief'];f=d['source_facts'];p=v['presentation'];cid=v['content']['claims'][0]['claim_id']
    if fault=='foreign_run':v['run_id']='00000000-0000-0000-0000-000000000099'
    elif fault=='foreign_snapshot':v['provenance']['corpus_snapshot_id']='00000000-0000-0000-0000-000000000099'
    elif fault=='foreign_query':p['question']='Different scientific question'
    elif fault=='foreign_filter':p['filters']['year_min']=2200
    elif fault=='wrong_date':p['corpus_date']='2020-01-01T00:00:00Z'
    elif fault=='forged_config':v['provenance']['configuration']['model']='invented-model'
    elif fault in ('source_hash','span_hash','version_hash'):p['citations'][0][{'source_hash':'chunk_text_hash','span_hash':'source_span_text_hash','version_hash':'document_version_content_hash'}[fault]]='f'*64
    elif fault=='reference_metadata':p['references'][0]['metadata_revision_id']='00000000-0000-0000-0000-000000000099'
    elif fault=='reference_count':p['cited_document_count']=2
    elif fault=='extra_reference':p['references'].append(copy.deepcopy(p['references'][0]))
    elif fault=='reordered_numbers':p['references'][0]['number']=2
    elif fault=='forged_count':p['count_summaries'][0]['value']=99
    elif fault=='summed_participants':p['graph']['unique_participants']=100
    elif fault=='selected_scope_count':p['count_summaries'][0]['scope']='selected_brief'
    elif fault=='foreign_claim':v['content']['claims'][0]['claim_id']='00000000-0000-0000-0000-000000000099'
    elif fault=='edited_verified':v['content']['claims'][0]['text']='Three independent studies prove benefit.'
    elif fault=='notes_verified':v['content']['notes']='A drug is established effective.'
    elif fault=='context_verified':f['evidence']['draft']['evidence'][0]['limitations']=['An unchecked conclusion.']
    elif fault=='extra_conclusion':p['sections'][1]['paragraphs'].append('Three independent studies prove benefit.')
    elif fault=='missing_section':p['sections'].pop()
    elif fault=='unknown_section':p['sections'][0]['id']='therapeutic_advice'
    elif fault=='reviewed_without_review':v['status']='reviewed'
    elif fault=='extra_review':v['review']={'method':'human_attestation'}
    elif fault=='foreign_verification':v['verification']['revision_id']='00000000-0000-0000-0000-000000000099'
    elif fault=='foreign_basis':v['verification']['basis_hash']='f'*64
    elif fault=='history_revision':v['history'][0]['revision']=99
    elif fault=='history_content':v['history'][0]['content_hash']='f'*64
    elif fault=='missing_current_history':v['current_revision_id']='00000000-0000-0000-0000-000000000099';v['is_current']=False
    elif fault=='unavailable_payload':v['availability']='source_unavailable';v['unavailable_reason']='SOURCE_UNAVAILABLE';v['status']='draft'
    else:v['untrusted_prose']='A new claim'
    with pytest.raises((AssertionError,KeyError)):checker().verify_brief(v,f)


@pytest.mark.parametrize('mode',['verified','draft'])
def test_actual_service_export_pair_hashes_and_manifest_bind_exact_revision(mode):
    d=service_fixture();view=d['verified' if mode=='verified' else 'failed_verification']['brief']
    proof=checker().verify_export_pair(d[mode+'_markdown']['export'],d[mode+'_json']['export'],view,d['source_facts'])
    assert proof['mode']==mode and proof['source_versions_verified']>=1


@pytest.mark.parametrize('fault',['bytes','body_hash','md_pair_hash','manifest_hash','manifest_revision','manifest_count',
 'manifest_rationale','manifest_new_field','manifest_notes','draft_verified_badge','draft_missing_label','html','foreign_export','unsafe_filename'])
def test_export_pair_rejects_tampering_and_unchecked_prose(fault):
    import json,hashlib
    d=service_fixture();mode='draft' if fault.startswith('draft_') else 'verified'
    md=d[mode+'_markdown']['export'];j=d[mode+'_json']['export'];v=d['verified' if mode=='verified' else 'failed_verification']['brief'];f=d['source_facts']
    def rehash(value):value['content_sha256']=hashlib.sha256(value['content'].encode()).hexdigest();value['content_bytes']=len(value['content'].encode())
    if fault=='bytes':md['content_bytes']+=1
    elif fault=='body_hash':md['content_sha256']='f'*64
    elif fault=='md_pair_hash':j['markdown_sha256']='f'*64
    elif fault=='manifest_hash':j['manifest_sha256']='f'*64
    elif fault.startswith('manifest_'):
        body=json.loads(j['content'])
        if fault=='manifest_revision':body['brief']['revision']+=1
        elif fault=='manifest_count':body['presentation']['count_summaries'][0]['value']=99
        elif fault=='manifest_rationale':body['presentation']['citations'][0]['rationale']='Unchecked prose'
        elif fault=='manifest_notes':body['content']['notes']='Unverified therapeutic conclusion'
        else:body['raw_provider_response']={'text':'Secret'}
        j['content']=json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False)+'\n';rehash(j);j['manifest_sha256']=j['content_sha256']
    elif fault=='draft_verified_badge':md['content']=md['content'].replace('DRAFT — NOT VERIFIED','VERIFIED — MACHINE CHECKS PASSED');rehash(md);md['markdown_sha256']=md['content_sha256'];j['markdown_sha256']=md['content_sha256']
    elif fault=='draft_missing_label':md['content']=md['content'].replace('DRAFT — NOT VERIFIED','');rehash(md);md['markdown_sha256']=md['content_sha256']
    elif fault=='html':md['content']+='\n<script>alert(1)</script>\n';rehash(md);md['markdown_sha256']=md['content_sha256']
    elif fault=='foreign_export':j['run_id']='00000000-0000-0000-0000-000000000099'
    else:md['filename']='../../private.md'
    with pytest.raises((AssertionError,KeyError)):checker().verify_export_pair(md,j,v,f)


def _rehash_pair_after_deliberate_tamper(markdown, json_export, view):
    """Make checksum-valid attacks; rejection must come from semantic proof."""
    from hashlib import sha256
    import json
    manifest=json.loads(json_export['content'])
    manifest['warnings']=copy.deepcopy(view['warnings'])
    md_hash=sha256(markdown['content'].encode()).hexdigest()
    markdown.update(content_sha256=md_hash,markdown_sha256=md_hash,content_bytes=len(markdown['content'].encode()))
    json_export['markdown_sha256']=md_hash;manifest['markdown_sha256']=md_hash
    json_export['content']=json.dumps(manifest,sort_keys=True,ensure_ascii=False,separators=(',',':'))+'\n'
    json_hash=sha256(json_export['content'].encode()).hexdigest()
    json_export.update(content_sha256=json_hash,manifest_sha256=json_hash,content_bytes=len(json_export['content'].encode()))
    manifest['export']={key:markdown[key] for key in ('id','created_at','format','mode')}
    markdown['manifest_sha256']=sha256((json.dumps(manifest,sort_keys=True,ensure_ascii=False,separators=(',',':'))+'\n').encode()).hexdigest()


@pytest.mark.parametrize('mode',['verified','draft'])
@pytest.mark.parametrize('location',['before_title','preamble','before_footer','after_footer','verification_line','issue_line'])
def test_checksum_valid_extra_scientific_prose_cannot_hide_outside_sections(mode,location):
    d=service_fixture();view=d['verified' if mode=='verified' else 'failed_verification']['brief']
    md=d[mode+'_markdown']['export'];js=d[mode+'_json']['export']
    attack='Three independent studies establish a therapeutic benefit.'
    if location=='before_title':md['content']=attack+'\n'+md['content']
    elif location=='preamble':md['content']=md['content'].replace('## Question and scope',attack+'\n\n## Question and scope',1)
    elif location=='before_footer':md['content']=md['content'].replace('## Export checks\n\n','## Export checks\n\n'+attack+'\n\n',1)
    elif location=='after_footer':md['content']+=attack+'\n'
    elif location=='verification_line':md['content']=md['content'].replace('Recorded verification ','Recorded verification '+attack+' ',1)
    else:md['content']+='- '+attack+'\n'
    _rehash_pair_after_deliberate_tamper(md,js,view)
    with pytest.raises(AssertionError):checker().verify_export_pair(md,js,view,d['source_facts'])


@pytest.mark.parametrize('case',['created','verified','failed_verification','unavailable'])
def test_warning_codes_do_not_authorize_unchecked_scientific_messages(case):
    d=service_fixture();view=d[case].get('brief',d[case])
    for position in range(len(view['warnings'])):
        forged=copy.deepcopy(view)
        forged['warnings'][position]['message']='Three independent studies establish a therapeutic benefit.'
        with pytest.raises(AssertionError):checker().verify_brief(forged,d['source_facts'])


def test_checksum_valid_manifest_cannot_export_forged_policy_warning():
    d=service_fixture();v=d['verified']['brief'];md=d['verified_markdown']['export'];js=d['verified_json']['export']
    v['warnings'][0]['message']='The selected participants can safely be summed.'
    _rehash_pair_after_deliberate_tamper(md,js,v)
    with pytest.raises(AssertionError):checker().verify_export_pair(md,js,v,d['source_facts'])


def test_unrelated_warning_cannot_assert_false_source_or_answer_state():
    d=service_fixture();v=d['verified']['brief']
    v['warnings'].append({'code':'PARTIAL_SOURCE_ANSWER','message':'The original run did not provide a fully supported answer.'})
    with pytest.raises(AssertionError):checker().verify_brief(v,d['source_facts'])


def test_context_paragraph_groups_preserve_every_labeled_item_in_order():
    m=checker();d=service_fixture();v=d['failed_verification']['brief'];f=d['source_facts']
    # Extend only raw canonical context and matching unresolved projection. This
    # pure tamper fixture tests preservation; it never proves model support.
    values=['Synthetic unverified note '+str(i) for i in range(45)]
    f['evidence']['draft']['limitations']=values
    v['issues'].append({'code':'UNVERIFIED_RUN_CONTEXT','claim_id':None})
    v['verification']['issues'].append({'code':'UNVERIFIED_RUN_CONTEXT','claim_id':None})
    section=v['presentation']['sections'][3]
    section['paragraphs']=section['paragraphs'][:2]+['\n\n'.join('Unverified original run context: '+x for x in values)]
    v['presentation']['sections'][5]['paragraphs'].insert(-1,'UNVERIFIED_RUN_CONTEXT')
    assert m.verify_brief(v,f)['status']=='draft'
    section['paragraphs'][-1]=section['paragraphs'][-1].replace('Synthetic unverified note 44','Different scientific claim')
    with pytest.raises(AssertionError):m.verify_brief(v,f)


def test_export_unavailable_tombstone_has_no_download_content():
    d=service_fixture();view=d['historical'];value=d['unavailable_export'];m=checker()
    assert m.verify_export(value,view)['scope']=='unavailable_export'
    value['content']='Private source excerpt'
    with pytest.raises(AssertionError):m.verify_export(value,view)


def origin_dependency_facts():
    # Explicit raw-source dependency fixture: no scientific service/model output.
    from uuid import UUID
    ids=[str(UUID(int=i)) for i in range(101,112)]
    current=[{'document_id':ids[0]},{'document_id':ids[2]}]
    assertions=[{'id':ids[3],'document_id':ids[0],'_draft_id':ids[4]}]
    members=[{'document_id':ids[0]},{'document_id':ids[1]}]
    origin={'draft_id':ids[4],'context_id':ids[5],'search_id':ids[6],
            'hybrid_snapshot_id':ids[7],'dense_snapshot_id':ids[8],
            'hybrid_frozen':{'id':ids[7],'dense_snapshot_id':ids[8],'members':copy.deepcopy(members)},
            'dense_frozen':{'id':ids[8],'members':copy.deepcopy(members)}}
    return current,assertions,{ids[4]:origin},ids


def test_registry_origin_corpus_closure_includes_uncited_prior_document():
    current,assertions,origins,ids=origin_dependency_facts()
    assert checker().source_dependencies(current,assertions,origins)==sorted(ids[:3])


@pytest.mark.parametrize('fault',['missing_origin','wrong_draft','wrong_hybrid','wrong_dense','divergent_members','extra_origin'])
def test_registry_origin_source_proof_rejects_incomplete_or_foreign_corpora(fault):
    current,assertions,origins,ids=origin_dependency_facts();origin=origins[ids[4]]
    if fault=='missing_origin':origins={}
    elif fault=='wrong_draft':origin['draft_id']=ids[9]
    elif fault=='wrong_hybrid':origin['hybrid_frozen']['id']=ids[9]
    elif fault=='wrong_dense':origin['hybrid_frozen']['dense_snapshot_id']=ids[9]
    elif fault=='divergent_members':origin['dense_frozen']['members'].pop()
    else:origins[ids[9]]=copy.deepcopy(origin)
    with pytest.raises(AssertionError):checker().source_dependencies(current,assertions,origins)


def test_consistently_replaced_revision_hash_is_recomputed_from_validated_content_and_provenance():
    d=service_fixture();v=d['verified']['brief']
    v['content_hash']='f'*64;v['verification']['content_hash']='f'*64
    v['history'][0]['content_hash']='f'*64
    with pytest.raises(AssertionError):checker().verify_brief(v,d['source_facts'])
