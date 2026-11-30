"""Independent M12 acceptance invariants; no production renderer/models or I/O.

Passing these functions proves only the supplied evidence. The separately opted
in live runner must collect real HTTP and read-only source records; synthetic
unit fixtures are never live acceptance or a human scientific attestation.
"""
import importlib.util
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
_SPEC=importlib.util.spec_from_file_location('m12_m11_proof_checker',ROOT/'scripts/m11_smoke.py')
m11=importlib.util.module_from_spec(_SPEC);_SPEC.loader.exec_module(m11)
MACHINE_SUPPORT_NOTICE='Machine support checks are not expert review. All claims require exact wording in every cited quotation; quantitative claims also require a safe source.'


def unverified_run_context(draft):
    """Inspect the whole original draft, including unselected claim/evidence notes."""
    assert isinstance(draft,dict)
    return (any(value!=MACHINE_SUPPORT_NOTICE for value in draft['limitations'])
            or bool(draft['unanswered_questions'] or draft['conflicts'])
            or any(item['limitations'] for key in ('claims','evidence') for item in draft[key]))

import copy
from hashlib import sha256
import html
import json
import re
from urllib.parse import urlsplit

SECTIONS=('question_scope','concise_answer','supporting_evidence','conflicting_limiting_evidence',
          'overlap_counting_limits','unresolved_questions','references','method_provenance')
TITLES=('Question and scope','Concise answer','Supporting evidence','Conflicting and limiting evidence',
        'Cohort overlap and counting limitations','Unresolved questions','References','Method and provenance')
POLICY='m12-exact-supported-v1'
POLICY_NOTICE='Verification reuses semantic support only for exact original claim wording and reruns deterministic source and count checks. New scientific wording requires a new source review.'
ISSUES={'NO_SUPPORTED_CLAIMS','CLAIM_TEXT_CHANGED','CLAIM_NOT_SUPPORTED','UNVERIFIED_NOTES','UNVERIFIED_RUN_CONTEXT',
        'SOURCE_UNAVAILABLE','COUNT_VERIFICATION_FAILED','PROVENANCE_INCOMPLETE','ILLUSTRATIVE_NOT_ALLOWED'}
WARNING_TEXT={
    'MACHINE_VERIFICATION_ONLY':'Machine verification is not scientific truth or expert review.',
    'NEW_WORDING_REQUIRES_SOURCE_REVIEW':POLICY_NOTICE,
    'ORIGINAL_COUNT_SCOPE':'Count summaries retain their original included-context scope; cited-document counts describe this selected brief.',
    'OVERLAP_UNKNOWN':'Independent studies and unique participants remain unassessed. Participant sizes must not be added.',
    'UNCLASSIFIED_EVIDENCE':'Source statements are not separately classified as human genetic or functional evidence. Therapeutic interpretation is not established.',
    'DOWNLOADED_COPIES_NOT_RECALLABLE':'Source withdrawal blocks later downloads; copies already downloaded outside the app cannot be recalled.',
    'SOURCE_UNAVAILABLE':'Source provenance is unavailable. Stored scientific content and downloads cannot be published.',
    'UNVERIFIED_NOTES':'User notes are unverified and block verified export.',
    'PARTIAL_SOURCE_ANSWER':'The original run did not provide a fully supported answer.',
    'NO_SUPPORTED_CLAIMS':'No supported claim is selected. This can only be exported as a draft.',
}
BASE_WARNINGS={'MACHINE_VERIFICATION_ONLY','NEW_WORDING_REQUIRES_SOURCE_REVIEW','ORIGINAL_COUNT_SCOPE',
               'OVERLAP_UNKNOWN','UNCLASSIFIED_EVIDENCE','DOWNLOADED_COPIES_NOT_RECALLABLE'}
CITATION_FIELDS=set('id claim_id claim_revision document_id version_id metadata_revision_id chunk_id source_span_id source_start source_end quote reference_number chunk_text_hash source_span_text_hash document_version_content_hash identity_check location_check numeric_check support_check checked_at checker_version'.split())
VIEW_FIELDS=set('schema_version id run_id revision_id revision current_revision_id is_current created_at content_hash basis_hash availability unavailable_reason status content available_claims verification review presentation provenance issues warnings history'.split())
PROVENANCE_FIELDS=set('run_id source_draft_id source_draft_revision corpus_snapshot_id evidence_registry_snapshot_id registry_revision registry_hash assessment_id trace_id configuration original_claim_revisions original_citation_ids original_evidence_ids original_count_summary_ids graph_result_ids source_dependency_count verification_policy_version'.split())
EXPORT_FIELDS=set('schema_version id brief_id revision_id revision run_id created_at format mode availability unavailable_reason filename media_type content_sha256 markdown_sha256 manifest_sha256 content_bytes content'.split())


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _text(value,maximum=2000,*,empty=False):
    assert isinstance(value,str) and (empty or value.strip()) and len(value)<=maximum


def _ids(values,maximum):m11.distinct(values,maximum)


def _issues(values,claim_ids):
    assert isinstance(values,list) and len(values)<=16
    found=set()
    for item in values:
        m11.closed(item,('code','claim_id'));assert item['code'] in ISSUES
        assert item['claim_id'] is None or item['claim_id'] in claim_ids
        pair=(item['code'],item['claim_id']);assert pair not in found;found.add(pair)
    return found


def _source(facts):
    required={'run','evidence','context','details','source_pins','run_profile','registry_hash','corpus_date',
              'chunk_configuration_hashes','source_spans','document_version_hashes','source_dependencies','overlap',
              'hybrid_configuration_hash','registry_snapshot','registry_records','registry_assertions','registry_origin_corpora'}
    assert isinstance(facts,dict) and required<=set(facts)<=required|{'artifact_proofs'}
    run,evidence=facts['run'],facts['evidence'];m11.verify_run(run)
    if evidence['availability']=='available':
        proof=m11.verify_evidence(run,evidence,context=facts['context'],details=facts['details'],source_pins=facts['source_pins'])
        assert proof['scope']=='source_bindings'
        m11.verify_overlap(run,facts['overlap'],assessment=evidence['assessment'])
    else:
        assert evidence['availability']=='empty' and run['status']=='insufficient'
        m11.verify_evidence(run,evidence);m11.verify_overlap(run,facts['overlap'])
    profile=facts['run_profile'];assert digest(profile)==run['configuration_hash']
    assert profile['id']=='papers-m11-v1' and profile['include_open_targets'] is False
    m11.fingerprint(facts['registry_hash']);m11.fingerprint(facts['hybrid_configuration_hash']);m11.timestamp(facts['corpus_date'])
    m11.distinct(facts['chunk_configuration_hashes'],100,ids=False)
    for value in facts['chunk_configuration_hashes']:m11.fingerprint(value)
    _ids(facts['source_dependencies'],300)
    snapshot=facts['registry_snapshot'];records=facts['registry_records'];assertions=facts['registry_assertions']
    assert digest(snapshot)==facts['registry_hash']
    assert snapshot['id']==run['evidence_registry_snapshot_id'] and snapshot['revision']==run['registry_revision']
    _ids(snapshot['record_revision_ids'],200)
    assert isinstance(records,list) and len(records)<=200
    _ids([record['revision_id'] for record in records],200)
    assert {record['revision_id'] for record in records}==set(snapshot['record_revision_ids'])
    assertion_ids={identity for record in records for identity in record['source_assertion_ids']}
    _ids(list(assertion_ids),200)
    assert isinstance(assertions,list) and len(assertions)<=200
    _ids([assertion['id'] for assertion in assertions],200)
    assert {assertion['id'] for assertion in assertions}==assertion_ids
    dependencies=set(source_dependencies(facts['source_pins']['members'],assertions,facts['registry_origin_corpora']))
    assert set(facts['source_dependencies'])==dependencies
    return run,evidence,evidence['draft'],evidence['assessment']


def _configuration(facts):
    profile=facts['run_profile'];e=profile['evidence']
    return {'profile_id':profile['id'],'configuration_hash':facts['run']['configuration_hash'],
            'evidence_configuration_hash':digest(e),'model':e['model'],'prompt_hash':e['prompt_hash'],
            'schema_hash':e['schema_hash'],'evidence_checker_version':e['checker_version'],
            'retrieval_configuration_hash':facts['hybrid_configuration_hash'],
            'context_configuration_hash':digest(profile['context']),'embedding_model':profile['embedding']['model'],
            'embedding_dimensions':profile['embedding']['dimensions'],'chunk_configuration_hashes':facts['chunk_configuration_hashes']}


def _verification(view,claim_ids):
    value=view['verification']
    if value is None:return
    m11.closed(value,('id','revision_id','content_hash','basis_hash','checker_version','checked_at','status','issues'))
    m11.identity(value['id']);assert value['revision_id']==view['revision_id']
    assert value['content_hash']==view['content_hash'] and value['basis_hash']==view['basis_hash']
    assert value['checker_version']==POLICY
    assert m11.timestamp(value['checked_at'])>=m11.timestamp(view['created_at'])
    assert value['status'] in ('passed','failed')
    _issues(value['issues'],claim_ids);assert (value['status']=='passed')==(not value['issues'])


def _history(view):
    rows=view['history'];assert isinstance(rows,list) and 1<=len(rows)<=100
    _ids([row['id'] for row in rows],100)
    ordered=sorted(rows,key=lambda row:row['revision'])
    assert [row['revision'] for row in ordered]==list(range(1,len(rows)+1))
    for i,row in enumerate(ordered):
        m11.closed(row,('id','revision','parent_revision_id','created_at','content_hash','recorded_status'))
        m11.number(row['revision'],100,integer=True);m11.fingerprint(row['content_hash']);m11.timestamp(row['created_at'])
        assert row['parent_revision_id']==(ordered[i-1]['id'] if i else None)
        assert row['recorded_status'] in ('draft','verified','reviewed')
    by_id={row['id']:row for row in rows}
    assert view['revision_id'] in by_id and view['current_revision_id']==ordered[-1]['id']
    selected=by_id[view['revision_id']]
    for field in ('revision','created_at','content_hash'):assert view[field]==selected[field]
    assert type(view['is_current']) is bool and view['is_current']==(view['revision_id']==view['current_revision_id'])


def _provenance(view,facts,selected,original,assessment):
    p=view['provenance'];m11.closed(p,PROVENANCE_FIELDS);run=facts['run'];draft=facts['evidence']['draft']
    for field in ('run_id','corpus_snapshot_id','evidence_registry_snapshot_id','registry_revision','assessment_id'):
        assert p[field]==run[field]
    assert p['source_draft_id']==run['draft_id'] and p['source_draft_revision']==(draft['revision'] if draft else None)
    assert p['registry_hash']==facts['registry_hash'] and p['trace_id']==run['trace']['id']
    assert p['configuration']==_configuration(facts)
    assert p['verification_policy_version']==POLICY and p['graph_result_ids']==run['graph_result_ids']
    assert type(p['source_dependency_count']) is int and p['source_dependency_count']==len(facts['source_dependencies'])
    _ids(p['original_citation_ids'],24);_ids(p['original_evidence_ids'],8);_ids(p['original_count_summary_ids'],6)
    assert p['original_count_summary_ids']==([s['id'] for s in assessment['summaries']] if assessment else [])
    # Tombstones retain only IDs/hashes. An available view supplies selected content.
    if selected is not None:
        expected=[{'claim_id':item['claim_id'],'revision':original[item['claim_id']]['revision']} for item in selected]
        assert p['original_claim_revisions']==expected
        assert set(p['original_citation_ids'])=={identity for item in selected for identity in original[item['claim_id']]['citation_ids']}
        assert set(p['original_evidence_ids'])=={identity for item in selected for identity in original[item['claim_id']]['evidence_ids']}
    else:
        _ids([r['claim_id'] for r in p['original_claim_revisions']],8)
        for row in p['original_claim_revisions']:
            m11.closed(row,('claim_id','revision'));assert row['claim_id'] in original and row['revision']==original[row['claim_id']]['revision']
        assert set(p['original_citation_ids'])<={c['id'] for c in draft['citations']} if draft else not p['original_citation_ids']


def _context_values(draft):
    if not draft:return []
    result=[value for field in ('limitations','unanswered_questions') for value in draft[field] if value and value!=MACHINE_SUPPORT_NOTICE]
    result.extend(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')) for value in draft['conflicts'])
    result.extend(value for group in ('claims','evidence') for item in draft[group] for value in item['limitations'] if value)
    return result


def _presentation(view,facts,original,assessment,issue_set):
    p=view['presentation'];m11.closed(p,('question','filters','corpus_date','selected_evidence_count','cited_document_count','sections','references','citations','count_summaries','graph'))
    evidence=facts['evidence'];draft=evidence['draft'];selected=view['content']['claims'];prov=view['provenance']
    assert p['question']==evidence['input']['question'] and p['filters']==evidence['input']['filters']
    assert m11.timestamp(p['corpus_date'])==m11.timestamp(facts['corpus_date'])
    originals={c['id']:c for c in draft['citations']} if draft else {}
    _ids([c['id'] for c in p['citations']],24);assert {c['id'] for c in p['citations']}==set(prov['original_citation_ids'])
    grouped={}
    for cite in p['citations']:
        canonical=originals[cite['id']]
        m11.closed(cite,set(canonical)|{'reference_number','chunk_text_hash','source_span_text_hash','document_version_content_hash'})
        assert {key:cite[key] for key in canonical}==canonical
        chunk=facts['details'][cite['chunk_id']]['chunk'];span=facts['source_spans'][cite['source_span_id']]
        assert sha256(chunk['text'].encode()).hexdigest()==chunk['text_hash']==cite['chunk_text_hash']
        assert sha256(span.encode()).hexdigest()==cite['source_span_text_hash']
        assert span[cite['source_start']:cite['source_end']]==cite['quote']
        assert cite['document_version_content_hash']==facts['document_version_hashes'][cite['version_id']]
        if 'artifact_proofs' in facts:
            artifact=facts['artifact_proofs'][cite['document_version_content_hash']]
            assert artifact['sha256']==cite['document_version_content_hash'] and 0<artifact['bytes']<=25*1024*1024
        grouped.setdefault((cite['document_id'],cite['version_id'],cite['metadata_revision_id']),[]).append(cite)
    refs=p['references'];assert isinstance(refs,list) and len(refs)==len(grouped)<=24
    for number,(key,ref) in enumerate(zip(sorted(grouped),refs),1):
        m11.closed(ref,('number','document_id','version_id','metadata_revision_id','title','doi','canonical_url','coverage','citation_ids'))
        assert type(ref['number']) is int and ref['number']==number
        group=grouped[key];first=group[0]
        for field in ('document_id','version_id','metadata_revision_id','title','doi','canonical_url','coverage'):assert ref[field]==first[field]
        _ids(ref['citation_ids'],24);assert set(ref['citation_ids'])=={c['id'] for c in group}
        assert all(c['reference_number']==number for c in group)
        if ref['canonical_url']:
            parsed=urlsplit(ref['canonical_url']);assert parsed.scheme in ('http','https') and parsed.netloc and not parsed.username and not parsed.password
    assert type(p['selected_evidence_count']) is int and p['selected_evidence_count']==len(prov['original_evidence_ids'])
    assert type(p['cited_document_count']) is int and p['cited_document_count']==len({ref['document_id'] for ref in refs})
    assert p['count_summaries']==(assessment['summaries'] if assessment else [])
    overlap=facts['overlap'];graph=p['graph']
    m11.closed(graph,('status','coverage','result_ids','warning_codes','independent_studies','unique_participants','safe_to_sum'))
    assert graph['status']==overlap['status'] and graph['coverage']==overlap['coverage'] and graph['result_ids']==facts['run']['graph_result_ids']
    assert graph['warning_codes']==[w['code'] for w in overlap['warnings']]
    assert graph['independent_studies'] is None and graph['unique_participants'] is None and graph['safe_to_sum'] is False
    sections=p['sections'];assert isinstance(sections,list) and len(sections)==8
    assert [s['id'] for s in sections]==list(SECTIONS) and [s['title'] for s in sections]==list(TITLES)
    for section in sections:
        m11.closed(section,('id','title','paragraphs'));assert isinstance(section['paragraphs'],list) and len(section['paragraphs'])<=40
        for paragraph in section['paragraphs']:_text(paragraph,12000,empty=True)
    scope=sections[0]['paragraphs'];assert len(scope)==3 and scope[0]=='Question: '+p['question']
    assert scope[1].startswith('Scope filters: ') and json.loads(scope[1][15:])==p['filters']
    assert scope[2]=='Corpus snapshot '+facts['run']['corpus_snapshot_id']+' · recorded '+facts['corpus_date']
    expected_concise=[];expected_support=[];issue_ids={identity for _,identity in issue_set if identity}
    for item in selected:
        cites=[c for c in p['citations'] if c['id'] in original[item['claim_id']]['citation_ids']]
        markers=''.join('['+str(n)+']' for n in sorted({c['reference_number'] for c in cites}))
        suffix=' [unresolved edited or unsupported claim]' if item['claim_id'] in issue_ids else ''
        expected_concise.append(item['text']+' '+markers+suffix)
        expected_support.extend('['+str(c['reference_number'])+'] Exact cited passage: '+c['quote'] for c in cites)
    assert sections[1]['paragraphs']==(expected_concise or ['No supported answer is selected. Evidence is insufficient for a verified brief.'])
    assert sections[2]['paragraphs']==(expected_support or ['No cited supporting passage is selected.'])
    limiting=sections[3]['paragraphs']
    assert limiting[:2]==[MACHINE_SUPPORT_NOTICE,'Original source statements are not separately classified. Functional evidence is unassessed; therapeutic interpretation is not established.']
    assert len(limiting[2:])<=38
    assert '\n\n'.join(limiting[2:])=='\n\n'.join('Unverified original run context: '+x for x in _context_values(draft))
    count_lines=['Original context counts are not selected-brief study counts. Independent studies and unique participants are unassessed; participant sizes must not be added.']
    count_lines.extend(s['statement'] if s['statement'] is not None else s['unit'].replace('_',' ')+': unknown. '+s['reason'] for s in p['count_summaries'])
    count_lines.append('Saved overlap coverage: '+graph['coverage']+'; status: '+graph['status']+'. A graph relationship does not establish independent replication.')
    assert sections[4]['paragraphs']==count_lines
    unresolved=[x['code']+((' · claim '+x['claim_id']) if x['claim_id'] else '') for x in view['issues']]
    if view['content']['notes'].strip():unresolved.append('Unverified user notes: '+view['content']['notes'])
    assert sections[5]['paragraphs']==(unresolved or ['No included claim has a known failing machine check. Scientific completeness, broader applicability and expert review remain unresolved.'])
    assert len(sections[6]['paragraphs'])==(len(refs) or 1)
    for ref,line in zip(refs,sections[6]['paragraphs']):
        expected='['+str(ref['number'])+'] '+(ref['title'] or 'Title not reported')+' · document '+ref['document_id']+' · version '+ref['version_id']+' · metadata '+ref['metadata_revision_id']+' · '+ref['coverage']
        if ref['doi']:expected+=' · DOI '+ref['doi']
        if ref['canonical_url']:expected+=' · Source URL '+ref['canonical_url']
        assert line==expected
    if not refs:assert sections[6]['paragraphs']==['No references are selected.']
    assert sections[7]['paragraphs']==[POLICY_NOTICE,'Run '+view['run_id']+' · trace '+prov['trace_id'],
        'Profile '+prov['configuration']['profile_id']+' · configuration '+prov['configuration']['configuration_hash'],
        'Local reproducible artifact; no external enrichment. Machine verification is separate from local human attestation.']


def verify_brief(view,facts,*,allow_human_review=False):
    m11.closed(view,VIEW_FIELDS);m11.bounded_json(view,2000000)
    assert view['schema_version']=='m12-brief-v1'
    run,evidence,draft,assessment=_source(facts)
    for field in ('id','run_id','revision_id','current_revision_id'):m11.identity(view[field])
    assert view['run_id']==run['run_id'];m11.timestamp(view['created_at']);m11.number(view['revision'],100,integer=True)
    for field in ('content_hash','basis_hash'):m11.fingerprint(view[field])
    assert view['status'] in ('draft','verified','reviewed') and view['availability'] in ('available','source_unavailable')
    original={c['id']:c for c in draft['claims']} if draft else {}
    _history(view);_verification(view,set(original))
    issue_set=_issues(view['issues'],set(original))
    assert isinstance(view['warnings'],list) and len(view['warnings'])<=12
    codes=[]
    for warning in view['warnings']:
        m11.closed(warning,('code','message'));assert warning['code'] in WARNING_TEXT
        assert warning['message']==WARNING_TEXT[warning['code']]
        codes.append(warning['code'])
    assert len(set(codes))==len(codes)
    expected_warnings=set(BASE_WARNINGS)
    if view['availability']=='source_unavailable':expected_warnings.add('SOURCE_UNAVAILABLE')
    else:
        if view['content']['notes'].strip():expected_warnings.add('UNVERIFIED_NOTES')
        if not view['content']['claims']:expected_warnings.add('NO_SUPPORTED_CLAIMS')
        if run['answer_status'] in ('partial','insufficient'):expected_warnings.add('PARTIAL_SOURCE_ANSWER')
    assert set(codes)==expected_warnings
    if not allow_human_review:assert view['review'] is None and view['status']!='reviewed'
    if view['review'] is not None:
        review=view['review'];m11.closed(review,('id','revision_id','verification_id','method','reviewer_id','created_at','reason_hash'))
        m11.identity(review['id']);m11.fingerprint(review['reason_hash']);m11.timestamp(review['created_at'])
        assert review['revision_id']==view['revision_id'] and view['verification'] and review['verification_id']==view['verification']['id']
        assert review['method']=='human_attestation' and review['reviewer_id']=='local-human-attested'
    if view['availability']=='source_unavailable':
        assert view['status']=='draft' and view['unavailable_reason']=='SOURCE_UNAVAILABLE'
        assert view['content'] is view['available_claims'] is view['presentation'] is None
        assert ('SOURCE_UNAVAILABLE',None) in issue_set and 'SOURCE_UNAVAILABLE' in codes
        _provenance(view,facts,None,original,assessment)
        return {'scope':'source_unavailable_tombstone','revision_id':view['revision_id']}
    assert view['unavailable_reason'] is None
    content=view['content'];m11.closed(content,('claims','notes'));_text(content['notes'],4000,empty=True)
    assert isinstance(content['claims'],list);_ids([c['claim_id'] for c in content['claims']],8)
    for item in content['claims']:m11.closed(item,('claim_id','text'));_text(item['text']);assert item['claim_id'] in original
    expected_choices=[{'claim_id':c['id'],'revision':c['revision'],'text':c['claim_text'],'verification_status':c['verification_status']} for c in (draft['claims'] if draft else [])]
    assert view['available_claims']==expected_choices
    required=set()
    if not content['claims']:required.add(('NO_SUPPORTED_CLAIMS',None))
    if content['notes'].strip():required.add(('UNVERIFIED_NOTES',None))
    if draft and unverified_run_context(draft):required.add(('UNVERIFIED_RUN_CONTEXT',None))
    for item in content['claims']:
        claim=original[item['claim_id']]
        if claim['claim_text']!=item['text']:required.add(('CLAIM_TEXT_CHANGED',item['claim_id']))
        if claim['verification_status']!='supported':required.add(('CLAIM_NOT_SUPPORTED',item['claim_id']))
    assert required<=issue_set
    if view['status'] in ('verified','reviewed'):
        assert not required and not issue_set and content['claims'] and view['verification'] and view['verification']['status']=='passed'
        if view['status']=='reviewed':assert view['review'] is not None
    if view['verification'] and view['verification']['status']=='failed':assert view['status']=='draft'
    _provenance(view,facts,content['claims'],original,assessment)
    assert view['content_hash']==digest({'content':content,'basis_hash':view['basis_hash'],'provenance':view['provenance']})
    _presentation(view,facts,original,assessment,issue_set)
    return {'scope':'brief_source_bindings','revision_id':view['revision_id'],'status':view['status'],
            'selected_claims':len(content['claims']),'source_versions_verified':len({c['version_id'] for c in view['presentation']['citations']})}


def verify_export(value,view):
    m11.closed(value,EXPORT_FIELDS);m11.bounded_json(value,2000000)
    assert value['schema_version']=='m12-export-v1';m11.identity(value['id']);m11.timestamp(value['created_at'])
    for field,brief_field in [('brief_id','id'),('revision_id','revision_id'),('revision','revision'),('run_id','run_id')]:assert value[field]==view[brief_field]
    assert value['mode'] in ('draft','verified') and value['format'] in ('markdown','json')
    extension='md' if value['format']=='markdown' else 'json'
    assert value['filename']==f"brief-{view['id']}-r{view['revision']}-{value['id']}.{extension}"
    assert value['media_type']==('text/markdown; charset=utf-8' if value['format']=='markdown' else 'application/json; charset=utf-8')
    for field in ('content_sha256','markdown_sha256','manifest_sha256'):m11.fingerprint(value[field])
    m11.number(value['content_bytes'],2000000,integer=True);assert value['content_bytes']>0
    if value['availability']=='source_unavailable':
        assert value['content'] is None and value['unavailable_reason']=='SOURCE_UNAVAILABLE'
        return {'scope':'unavailable_export','export_id':value['id']}
    assert value['availability']=='available' and value['unavailable_reason'] is None and isinstance(value['content'],str)
    raw=value['content'].encode();assert len(raw)==value['content_bytes'] and sha256(raw).hexdigest()==value['content_sha256']
    assert value['content_sha256']==value['markdown_sha256' if value['format']=='markdown' else 'manifest_sha256']
    if value['mode']=='verified':assert view['status'] in ('verified','reviewed') and not view['issues']
    return {'scope':'export_bytes','export_id':value['id']}


def _literal_markdown(text):
    assert '<' not in text and '>' not in text
    dangerous=set('`*_{}[]()#+.!|~-')
    for index,char in enumerate(text):
        if char not in dangerous:continue
        backslashes=0;j=index-1
        while j>=0 and text[j]=='\\':backslashes+=1;j-=1
        assert backslashes%2==1,'Unescaped source Markdown syntax'
    return html.unescape(re.sub(r'\\([!-/:-@\[-`{-~])',r'\1',text))


def _markdown(md,view,mode):
    assert '<' not in md and '>' not in md
    headings=list(re.finditer(r'^## (.+)\n\n',md,re.MULTILINE))
    assert [h.group(1) for h in headings]==list(TITLES)+['Export checks']
    label=('DRAFT — NOT VERIFIED' if mode=='draft' else
           'VERIFIED — LOCAL HUMAN ATTESTATION RECORDED' if view['status']=='reviewed' else
           'VERIFIED — MACHINE CHECKS PASSED')
    preamble=('# Human Genetics Evidence Lab\n\n**'+label+'**\n\n'
              'Brief '+view['id']+' · revision '+str(view['revision'])+' · '+view['revision_id']+'\n'
              'Run '+view['run_id']+'\nContent SHA256 '+view['content_hash']+'\n\n'
              'Machine checks do not establish scientific truth. A local human attestation is not authenticated expert certification.\n\n')
    assert md[:headings[0].start()]==preamble, 'Unverified prose outside the scientific sections'
    for i,section in enumerate(view['presentation']['sections']):
        body=md[headings[i].end():headings[i+1].start()]
        assert _literal_markdown(body)=='\n\n'.join(section['paragraphs'])+'\n\n'
    footer=''
    if mode=='draft':footer+='DRAFT — NOT VERIFIED. Included issues and edited wording remain unresolved.\n\n'
    if view['verification']:
        footer+='Recorded verification '+view['verification']['id']+' · '+view['verification']['checked_at']+'\n\n'
    for issue in view['issues']:
        footer+='- '+issue['code']+(' · claim '+issue['claim_id'] if issue['claim_id'] else '')+'\n'
    footer+='\nAlready downloaded files are outside application control; source withdrawal blocks later app downloads.\n'
    assert md[headings[-1].end():]==footer, 'Unverified prose in export check metadata'


def verify_export_pair(markdown,json_export,view,facts):
    proof=verify_brief(view,facts)
    verify_export(markdown,view);verify_export(json_export,view)
    assert markdown['availability']==json_export['availability']=='available'
    assert markdown['format']=='markdown' and json_export['format']=='json' and markdown['mode']==json_export['mode']
    mode=markdown['mode'];assert markdown['markdown_sha256']==json_export['markdown_sha256']
    manifest=json.loads(json_export['content'])
    m11.closed(manifest,('schema_version','export','brief','content','presentation','provenance','verification','review','issues','warnings','markdown_sha256'))
    assert manifest['schema_version']=='m12-evidence-manifest-v1'
    assert manifest['export']=={key:json_export[key] for key in ('id','created_at','format','mode')}
    expected_brief={key:view[key] for key in ('id','revision_id','revision','created_at','content_hash','basis_hash','status')}
    if mode=='draft':expected_brief['status']='draft'
    assert manifest['brief']==expected_brief and manifest['content']==view['content']
    for field in ('provenance','verification','issues','warnings'):assert manifest[field]==view[field]
    assert manifest['review']==(view['review'] if mode=='verified' else None)
    presentation=copy.deepcopy(view['presentation'])
    presentation['citations']=[{key:c[key] for key in CITATION_FIELDS} for c in presentation['citations']]
    assert manifest['presentation']==presentation
    assert manifest['markdown_sha256']==markdown['content_sha256']
    _markdown(markdown['content'],view,mode)
    # Reconstruct only the independently paired metadata wrapper, not narrative.
    other=copy.deepcopy(manifest);other['export']={key:markdown[key] for key in ('id','created_at','format','mode')}
    raw=json.dumps(other,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n'
    assert sha256(raw.encode()).hexdigest()==markdown['manifest_sha256']
    return {'scope':'paired_export_source_bindings','mode':mode,'revision_id':view['revision_id'],
            'source_versions_verified':proof['source_versions_verified'],'markdown_sha256':markdown['content_sha256'],
            'manifest_sha256':json_export['content_sha256'],'human_review_claimed':view['review'] is not None}


def source_dependencies(current_members,assertions,origins):
    """Original assertion drafts retain their full frozen corpus dependency."""
    assert isinstance(current_members,list) and len(current_members)<=100
    assert isinstance(assertions,list) and len(assertions)<=200
    draft_ids={a['_draft_id'] for a in assertions};_ids(list(draft_ids),200)
    assert isinstance(origins,dict) and set(origins)==draft_ids
    documents={m['document_id'] for m in current_members}|{a['document_id'] for a in assertions}
    for draft_id,origin in origins.items():
        m11.closed(origin,('draft_id','context_id','search_id','hybrid_snapshot_id','dense_snapshot_id','hybrid_frozen','dense_frozen'))
        for field in ('draft_id','context_id','search_id','hybrid_snapshot_id','dense_snapshot_id'):m11.identity(origin[field])
        assert draft_id==origin['draft_id']
        hybrid,dense=origin['hybrid_frozen'],origin['dense_frozen']
        m11.bounded_json(hybrid,2000000);m11.bounded_json(dense,2000000)
        assert hybrid['id']==origin['hybrid_snapshot_id']
        assert hybrid['dense_snapshot_id']==origin['dense_snapshot_id']==dense['id']
        assert hybrid['members']==dense['members'] and isinstance(dense['members'],list) and len(dense['members'])<=100
        documents.update(m['document_id'] for m in dense['members'])
    _ids(list(documents),300)
    return sorted(documents)
