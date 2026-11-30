from app.evidence.verifier import verify_claim, locate


def source():
    return {'chunk_id':'chunk', 'source_span_id':'span', 'chunk_text':'Risk was 0.75 in adults.', 'span_text':'Risk was 0.75 in adults.', 'chunk_start':0, 'chunk_end':24, 'source_start':0, 'source_end':24, 'coverage':'abstract_only', 'quantitative_extraction_eligible':True}


def test_locator_requires_exact_allowed_mapping_and_quote():
    s = source()
    assert locate(s, 'chunk', 'span', 0, 24, 'Risk was 0.75 in adults.')
    assert not locate(s, 'other', 'span', 0, 24, 'Risk was 0.75 in adults.')
    assert not locate(s, 'chunk', 'span', 0, 24, 'Risk was 0.76 in adults.')
    assert not locate(s, 'chunk', 'span', 1, 24, 'Risk was 0.75 in adults.')


def test_support_is_independent_of_valid_identity_and_numbers():
    s = source()
    assert verify_claim('Risk was 0.75 in adults.', [s], 'supported')['status'] == 'supported'
    assert verify_claim('Risk was 0.75 in adults.', [s], 'unsupported')['status'] == 'unresolved'
    assert verify_claim('Risk was 0.75 in adults.', [s], 'unknown')['status'] == 'unresolved'
    assert verify_claim('Risk was 0.75 in adults.', [], 'supported')['status'] == 'unresolved'


def test_mismatched_number_and_unsafe_table_fail():
    s = source()
    assert 'numeric_failed' in verify_claim('Risk was 0.80 in adults.', [s], 'supported')['checks']
    s['quantitative_extraction_eligible'] = False
    assert 'numeric_failed' in verify_claim('Risk was 0.75 in adults.', [s], 'supported')['checks']


def test_independent_study_and_participant_counts_have_no_basis():
    s = source()
    for claim in ('There were 4 independent studies.', 'A total of 100 participants were included.'):
        assert 'count_basis_missing' in verify_claim(claim, [s], 'supported')['checks']


def test_swapped_values_fail_even_when_both_numbers_appear():
    s = source()
    s['span_text'] = 'Risk was 0.75 in adults and 0.80 in children.'
    assert 'numeric_failed' in verify_claim('Risk was 0.80 in adults and 0.75 in children.', [s], 'supported')['checks']


def test_any_study_count_has_no_count_summary():
    s = source()
    assert 'count_basis_missing' in verify_claim('Four studies were included.', [s], 'supported')['checks']


def test_support_fingerprint_changes_for_same_text_with_changed_citation():
    from app.evidence.verifier import support_fingerprint
    claim = {'id':'claim','revision':1,'claim_text':'A finding','evidence_ids':['a']}
    citation = {'chunk_id':'a','source_span_id':'s','version_id':'v','source_start':0,'source_end':2,'quote':'ab'}
    first = support_fingerprint(claim, [citation])
    changed = dict(citation, source_start=1, source_end=3, quote='bc')
    assert first != support_fingerprint(claim, [changed])
    assert first != support_fingerprint(dict(claim,evidence_ids=['b']), [citation])


def test_terminal_decimal_and_unicode_negative_are_quantitative():
    s = source()
    s['quantitative_extraction_eligible'] = False
    for claim in ('The odds ratio was 0.75.', 'The effect was −0.25.'):
        assert 'numeric_failed' in verify_claim(claim, [s], 'supported')['checks']


def test_spelled_out_thirteen_and_independent_replication_are_unresolved():
    s = source()
    for claim in ('Thirteen studies replicated the association.', 'Independent replication was observed.'):
        assert 'count_basis_missing' in verify_claim(claim, [s], 'supported')['checks']


def test_implicit_counts_and_nonoverlap_have_no_basis():
    s=source()
    for claim in ('Both studies replicated the finding.','A pair of studies replicated the finding.','The cohorts were disjoint.','The cohorts did not overlap.'):
        assert 'count_basis_missing' in verify_claim(claim,[s],'supported')['checks']


def test_written_numbers_require_safe_exact_source_text():
    unsafe={'quote':'The odds ratio was 0.75.','quantitative_extraction_eligible':False}
    assert 'numeric_failed' in verify_claim('The odds ratio was one.',[unsafe],'supported')['checks']
    safe={'quote':'The odds ratio was one.','quantitative_extraction_eligible':True}
    assert verify_claim('The odds ratio was one.',[safe],'supported')['status']=='supported'
    assert 'numeric_failed' in verify_claim('The odds ratio was two.',[safe],'supported')['checks']


def test_study_identity_and_distinct_study_language_need_reviewed_basis():
    citation={'quote':'The passage reports no significant improvement in AUC.','quantitative_extraction_eligible':True}
    claims=['Another study reported that HSD17B13 did not significantly improve the respective AUCs.',
            'An additional study reported an association.', 'A separate cohort showed an association.',
            'A different analysis reported the finding.', 'Other studies observed the finding.',
            'The study reported an association.', 'A clinical trial reported an association.']
    for claim in claims:
        result=verify_claim(claim,[citation],'supported')
        assert result['status']=='unresolved' and 'count_basis_missing' in result['checks']
    exact={'quote':'An association was reported.','quantitative_extraction_eligible':True}
    assert verify_claim('An association was reported.',[exact],'supported')['status']=='supported'


def test_scientific_claims_require_verbatim_text_in_each_exact_citation():
    quote='HSD17B13 and TM6SF2 both did not show significant improvements of the respective AUCs.'
    citation={'quote':quote,'quantitative_extraction_eligible':True}
    for claim in ('HSD17B13 rs72613567 did not show significant improvement of the respective AUCs.',
                  'PNPLA3 and TM6SF2 both did not show significant improvements of the respective AUCs.',
                  'HSD17B13 and TM6SF2 both showed significant improvements of the respective AUCs.',
                  'HSD17B13 and TM6SF2 both did not show significant improvements in European adults.'):
        result=verify_claim(claim,[citation],'supported')
        assert result['status']=='unresolved' and 'source_wording_failed' in result['checks']
    assert verify_claim(quote,[citation],'supported')['status']=='supported'
    assert verify_claim(quote,[citation],'unknown')['status']=='unresolved'
    assert 'source_wording_failed' in verify_claim(quote,[citation,{'quote':'A different passage.','quantitative_extraction_eligible':True}],'supported')['checks']


def test_exact_substring_still_requires_semantic_support_for_negation():
    citation={'quote':'There was no evidence of association with fibrosis.','quantitative_extraction_eligible':True}
    result=verify_claim('evidence of association with fibrosis',[citation],'unsupported')
    assert 'source_wording_passed' in result['checks'] and 'support_unsupported' in result['checks']
    assert result['status']=='unresolved'
