from uuid import uuid4

from app.registry.counting import count_members, validate_count


def record(kind, data, status='human_attested', ambiguous=False):
    return {'id': str(uuid4()), 'type': kind, 'data': data, 'status': status,
            'identity_ambiguity': ambiguous}


def test_count_scope_deduplicates_study_and_never_infers_participants_or_independence():
    study = record('study', {})
    docs = [str(uuid4()), str(uuid4())]
    links = [record('document_study', {'document_id': d, 'study_id': study['id']}) for d in docs]
    analysis = record('analysis', {'study_id': study['id']})
    unrelated = record('study', {})
    values = count_members([study, *links, analysis, unrelated], docs)
    assert values['documents']['member_ids'] == sorted(docs)
    assert values['identified_studies']['member_ids'] == [study['id']]
    assert values['analysis_records']['member_ids'] == [analysis['id']]
    assert values['unique_participants']['value'] is None
    assert values['independent_studies']['value'] is None


def test_ambiguous_and_agent_assessed_studies_are_unresolved():
    docs = [str(uuid4()), str(uuid4())]
    studies = [record('study', {}, ambiguous=True), record('study', {}, status='agent_assessed')]
    links = [record('document_study', {'document_id': d, 'study_id': s['id']}) for d, s in zip(docs, studies)]
    result = count_members([*studies, *links], docs)
    assert result['identified_studies']['value'] == 0
    assert set(result['identified_studies']['unresolved_record_ids']) >= {s['id'] for s in studies}


def test_validator_requires_exact_bound_server_statement_and_summary_id():
    sid = str(uuid4())
    summary = {'id': sid, 'statement': 'The included context contains 1 identified study.', 'value': 1,
               'member_ids': [str(uuid4())]}
    assessment = {'summaries': [summary]}
    assert validate_count(assessment, summary['statement'], [sid])['valid']
    assert not validate_count(assessment, summary['statement'] + ' Three independent studies replicated it.', [sid])['valid']
    assert not validate_count(assessment, summary['statement'], [str(uuid4())])['valid']
    assert not validate_count(assessment, summary['statement'], [])['valid']
    summary['value'] = 2
    assert not validate_count(assessment, summary['statement'], [sid])['valid']


def test_flagged_potential_duplicate_is_not_counted_even_when_not_ambiguous():
    document=str(uuid4())
    study=record('study',{'potential_duplicate_ids':[str(uuid4())]})
    link=record('document_study',{'document_id':document,'study_id':study['id']})
    result=count_members([study,link],[document])
    assert result['identified_studies']['value']==0
    assert study['id'] in result['identified_studies']['unresolved_record_ids']


import pytest

@pytest.mark.parametrize('text', [
    'The included context contains 2 identified studies.',
    'The included context contains 1 document.',
    'The whole literature contains 1 identified study.',
    'The included context contains one identified study.',
    'The included context contains 1 identified study, replicated across studies.',
    'Three independent studies replicated this.',
])
def test_count_validator_rejects_wrong_value_unit_scope_and_vague_replication(text):
    sid=str(uuid4())
    summary={'id':sid,'statement':'The included context contains 1 identified study.','value':1,'member_ids':[str(uuid4())]}
    assert not validate_count({'summaries':[summary]},text,[sid])['valid']
