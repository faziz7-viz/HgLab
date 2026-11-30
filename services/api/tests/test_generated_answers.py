"""Generated answer wording is versioned independently from exact paper quotes."""
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.evidence.service import EvidenceService
from app.evidence.verifier import verify_claim


QUOTE = 'PNPLA3 variants were associated with increased hepatic fat accumulation in adults.'
ANSWER = 'PNPLA3 variants were linked to more fat in the liver in adults.'


def citation(quote=QUOTE):
    return {'quote': quote, 'quantitative_extraction_eligible': True}


def test_plain_language_answer_requires_new_policy_and_independent_support():
    assert ANSWER not in QUOTE
    assert verify_claim(ANSWER, [citation()], 'supported', checker_version='m08-v5') == {
        'status': 'supported', 'checks': ['source_grounding_passed', 'numeric_not_applicable', 'support_supported']}
    assert verify_claim(ANSWER, [citation()], 'supported', checker_version='m08-v4')['status'] == 'unresolved'
    for verdict in ('unknown', 'unsupported'):
        assert verify_claim(ANSWER, [citation()], verdict, checker_version='m08-v5')['status'] == 'unresolved'


@pytest.mark.parametrize('claim', [
    'HSD17B13 variants were linked to more fat in the liver in adults.',
    'PNPLA3 rs738409 was linked to more fat in the liver in adults.',
    'PNPLA3 variants were linked to more fat in the liver in European adults.',
    'PNPLA3 variants were linked to more fat in the liver in children.',
    'PNPLA3 variants were linked to more fat in the liver in all adults.',
    'PNPLA3 variants increased liver fat by 15% in adults.',
])
def test_invented_entity_population_scope_and_numbers_fail_even_with_positive_verdict(claim):
    assert verify_claim(claim, [citation()], 'supported', checker_version='m08-v5')['status'] == 'unresolved'


def test_each_citation_must_ground_entities_and_preserve_quantitative_relationships():
    assert verify_claim(ANSWER, [citation(), citation('Liver fat was observed in adults.')], 'supported', checker_version='m08-v5')['status'] == 'unresolved'
    source = citation('Risk was 0.75 in adults and 0.80 in children.')
    assert verify_claim('Risk was 0.80 in adults and 0.75 in children.', [source], 'supported', checker_version='m08-v5')['status'] == 'unresolved'
    assert verify_claim(source['quote'], [source], 'supported', checker_version='m08-v5')['status'] == 'supported'
    source['quantitative_extraction_eligible'] = False
    assert verify_claim(source['quote'], [source], 'supported', checker_version='m08-v5')['status'] == 'unresolved'


def saved_result(version, answer):
    mapping = {'chunk_id':'chunk','source_span_id':'span','chunk_text':QUOTE,'span_text':QUOTE,
               'chunk_start':0,'chunk_end':len(QUOTE),'source_start':0,'source_end':len(QUOTE),
               'coverage':'full_text','role':'body','quantitative_extraction_eligible':True,
               'document_id':'document','version_id':'version','metadata_revision_id':'metadata',
               'title':'title','doi':None,'canonical_url':None}
    evidence = {'id':'evidence','chunk_ids':['chunk'],'source_span_ids':['span']}
    cite = {key: mapping[key] for key in ('chunk_id','source_span_id','source_start','source_end','coverage','document_id','version_id','metadata_revision_id','title','doi','canonical_url')}
    cite.update(id='citation',claim_id='claim',claim_revision=1,quote=QUOTE,support_check='supported',checker_version=version)
    check = 'source_grounding_passed' if version == 'm08-v5' else 'source_wording_passed'
    claim = {'id':'claim','revision':1,'claim_text':answer,'evidence_ids':['evidence'],
             'citation_ids':['citation'],'verification_status':'supported',
             'checks':['identity_passed','location_passed',check,'numeric_not_applicable','support_supported']}
    result = {'id':'draft','revision':1,'claims':[claim],'citations':[cite],'evidence':[evidence],
              'answer_status':'supported','unanswered_questions':[],'conflicts':[]}
    class Store:
        @contextmanager
        def connect(self):
            class Connection:
                def execute(self,*args): return self
                def fetchone(self): return {'payload':deepcopy({k:result[k] for k in ('claims','citations','evidence')})}
            yield Connection()
    service = object.__new__(EvidenceService)
    service.settings = SimpleNamespace(workspace_id='workspace')
    service.store = Store()
    return service, result, mapping


def test_saved_legacy_answer_keeps_its_policy_and_new_answer_keeps_exact_quote():
    for version, text in [('m08-v4', QUOTE), ('m08-v5', ANSWER)]:
        service, result, mapping = saved_result(version, text)
        before = deepcopy(result)
        service._validate_completed(result, [mapping])
        assert result == before and result['citations'][0]['quote'] == QUOTE
    service, result, mapping = saved_result('m08-v4', ANSWER)
    with pytest.raises(ValueError, match='verification mismatch'):
        service._validate_completed(result, [mapping])


def test_saved_draft_cannot_mix_verification_policies_between_claims():
    service,result,mapping=saved_result('m08-v5',ANSWER)
    legacy_claim={**result['claims'][0],'id':'other-claim','claim_text':QUOTE,
                  'citation_ids':['other-citation'],'checks':['source_wording_passed']}
    legacy_cite={**result['citations'][0],'id':'other-citation','claim_id':'other-claim','checker_version':'m08-v4'}
    result['claims'].append(legacy_claim)
    result['citations'].append(legacy_cite)
    with pytest.raises(ValueError,match='checker version'):
        service._validate_completed(result,[mapping])


def test_new_answer_cannot_relabel_legacy_wording_check_or_remove_support_check():
    service, result, mapping = saved_result('m08-v5', ANSWER)
    result['claims'][0]['checks'].remove('support_supported')
    with pytest.raises(ValueError): service._validate_completed(result, [mapping])
    result['claims'][0]['checks'] = ['source_wording_passed']
    with pytest.raises(ValueError): service._validate_completed(result, [mapping])


def test_application_notices_do_not_turn_old_or_new_briefs_into_unverified_context():
    from app.briefs.render import unverified_context
    from app.evidence.policy import GENERATED_NOTICE, LEGACY_NOTICE, policy_notice
    for version,notice in [('m08-v4',LEGACY_NOTICE),('m08-v5',GENERATED_NOTICE)]:
        assert policy_notice(version)==notice
        assert unverified_context({'limitations':[notice],'unanswered_questions':[],
                                   'conflicts':[],'claims':[],'evidence':[]})==[]
