"""Synthetic proof objects test the independent checker, never live acceptance.

Mutations model acceptance bugs: forged bindings, unchecked source claims,
replayed paid requests, reset execution deadlines and misleading terminal states.
"""
import copy
import importlib.util
from pathlib import Path
from uuid import UUID

import pytest

PATH = Path(__file__).resolve().parents[3] / 'scripts/m11_smoke.py'


def checker():
    assert PATH.exists(), 'M11 independent acceptance checker missing'
    spec = importlib.util.spec_from_file_location('m11_smoke_under_test', PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def uid(n):
    return str(UUID(int=n))


def run_sample(status='completed', answer='supported'):
    """Hand-written synthetic status; values do not come from the checker."""
    terminal = status in ('completed', 'insufficient', 'degraded', 'failed', 'cancelled')
    return {
        'run_id': uid(1), 'schema_version': 'm11-run-v1', 'status': status,
        'answer_status': answer, 'created_at': '2026-11-03T10:00:00Z',
        'execution_started_at': '2026-11-03T10:00:01Z',
        'finished_at': '2026-11-03T10:00:11Z' if terminal else None,
        'deadline_at': '2026-11-03T10:02:01Z', 'execution_ms': 10000,
        'remaining_ms': 110000, 'queued_ms': 1000, 'cancel_requested_at': None,
        'profile_id': 'papers-m11-v1', 'configuration_hash': 'a' * 64,
        'query_hash': 'b' * 64, 'corpus_snapshot_id': uid(2),
        'evidence_registry_snapshot_id': uid(3), 'registry_revision': 4,
        'filter_hash': 'c' * 64, 'search_id': uid(4), 'context_id': uid(5),
        'draft_id': uid(6), 'assessment_id': uid(7), 'graph_result_ids': [],
        'draft_url': '/api/v1/evidence-drafts/' + uid(6),
        'evidence_url': '/api/v1/runs/' + uid(1) + '/evidence',
        'overlap_url': '/api/v1/runs/' + uid(1) + '/overlap',
        'progress': {'current_stages': [], 'completed_stages': [
            'validate_scope', 'normalize_query', 'prepare_retrieval', 'retrieve_dense',
            'retrieve_lexical', 'fuse', 'rerank', 'select_context', 'bind_draft',
            'extract_evidence', 'check_overlap', 'reconcile_evidence', 'draft_answer',
            'verify_citations', 'repair', 'recheck', 'finalize'],
            'stage_count': 17, 'last_event_seq': 31},
        'warnings': [], 'limitations': ['MACHINE_REVIEW_ONLY'],
        'usage': {'generation_calls': 3, 'repair_count': 0, 'embedding_calls': 1,
                  'rerank_calls': 1, 'graph_queries': 0, 'new_estimated_usd': .012,
                  'reused_estimated_usd': 0, 'reserved_usd': 0, 'uncertain_usd': 0,
                  'cost_status': 'partial', 'uncertain': False},
        'resume_allowed': status == 'interrupted', 'resume_count': 0,
        'error': {'code': 'PROVIDER_UNAVAILABLE', 'retryable': False} if status == 'failed' else None,
        'trace': {'id': uid(8), 'delivery_status': 'disabled'},
    }


def evidence_sample():
    run = run_sample()
    doc, version, metadata, chunk, span = map(uid, range(10, 15))
    text = 'The PNPLA3 model predicted fibrosis.'
    missing = {'status': 'not_extracted', 'value': None}
    evidence = {'id': uid(15), 'claim_text': text, 'source_span_ids': [span],
                'chunk_ids': [chunk], 'gene_variant': missing.copy(),
                'phenotype': missing.copy(), 'population': missing.copy(), 'study_id': None,
                'analysis_ids': [], 'source_coverage': 'full_text', 'reported_measures': [],
                'limitations': [], 'extraction_status': 'extracted'}
    claim = {'id': uid(16), 'revision': 1, 'claim_text': text, 'evidence_ids': [uid(15)],
             'citation_ids': [uid(17)], 'verification_status': 'supported', 'checks': [],
             'limitations': [], 'count_summary_ids': []}
    citation = {'id': uid(17), 'claim_id': uid(16), 'claim_revision': 1, 'document_id': doc,
                'version_id': version, 'metadata_revision_id': metadata, 'chunk_id': chunk,
                'source_span_id': span, 'source_start': 0, 'source_end': len(text),
                'quote': text, 'title': 'Synthetic source', 'doi': None, 'canonical_url': None,
                'coverage': 'full_text', 'identity_check': 'passed', 'location_check': 'passed',
                'numeric_check': 'not_applicable', 'support_check': 'supported',
                'rationale': 'Synthetic unit-test source mapping only.',
                'checked_at': '2026-11-03T10:00:10Z', 'checker_version': 'm08-v1'}
    draft = {'id': uid(6), 'context_id': uid(5), 'search_id': uid(4), 'snapshot_id': uid(2),
             'query_hash': 'b' * 64, 'configuration_hash': 'd' * 64,
             'created_at': '2026-11-03T10:00:03Z', 'finished_at': '2026-11-03T10:00:10Z',
             'status': 'completed', 'answer_status': 'supported',
             'model': 'gpt-5.4-mini-2026-03-17', 'revision': 1, 'cached': False,
             'warnings': [], 'limitations': [], 'unanswered_questions': [], 'conflicts': [],
             'evidence': [evidence], 'claims': [claim], 'citations': [citation],
             'usage': {'generation_calls': 3, 'input_tokens': 30, 'output_tokens': 30,
                       'estimated_generation_usd': .01, 'reserved_generation_usd': 0,
                       'uncertain': False, 'cost_status': 'partial'},
             'stages': [], 'trace_id': uid(18), 'trace_delivery_status': 'disabled'}
    summaries = []
    for i, (unit, members, value) in enumerate([
        ('documents', [doc], 1), ('identified_studies', [], 0), ('analysis_records', [], 0),
        ('cohort_records', [], 0), ('unique_participants', [], None), ('independent_studies', [], None),
    ]):
        summaries.append({'id': uid(20 + i), 'assessment_id': uid(7), 'unit': unit,
                          'scope': 'included_context_documents', 'document_ids': [doc],
                          'member_ids': members, 'value': value, 'unresolved_record_ids': [],
                          'overlap_assessment': 'unassessed', 'reason': 'Unknown' if value is None else None,
                          'method_version': 'm09-v1', 'snapshot_id': uid(2),
                          'evidence_registry_snapshot_id': uid(3),
                          'statement': f'{value} {unit}' if value is not None else None})
    assessment = {'id': uid(7), 'dataset_id': uid(9), 'draft_id': uid(6), 'context_id': uid(5),
                  'snapshot_id': uid(2), 'evidence_registry_snapshot_id': uid(3),
                  'registry_revision': 4, 'basis': 'original_draft', 'document_ids': [doc],
                  'summaries': summaries, 'created_at': '2026-11-03T10:00:03Z'}
    wrapper = {'run_id': uid(1), 'status': 'completed', 'answer_status': 'supported',
               'input': {'question': 'Synthetic question?', 'normalized_question': 'Synthetic question?',
                         'filters': {'year_min': None, 'year_max': None, 'source_types': [], 'full_text_only': False,
                                     'human_status': None, 'target_ids': [], 'phenotype_ids': [], 'ancestries': [], 'include_unknown': False},
                         'corpus_snapshot_id': uid(2)},
               'draft': draft, 'assessment': assessment, 'availability': 'available', 'unavailable_reason': None}
    context = {'id': uid(5), 'search_id': uid(4), 'snapshot_id': uid(2), 'query_hash': 'b' * 64,
               'context_chunk_ids': [chunk], 'candidates': [{'candidate': {'chunk_id': chunk,
                    'document_id': doc, 'version_id': version, 'chunk_set_id': uid(19)}}]}
    details = {chunk: {'chunk': {'id': chunk, 'document_id': doc, 'document_version_id': version, 'chunk_set_id': uid(19)},
                       'source_excerpts': [{'source_span_id': span, 'source_start': 0, 'source_end': len(text),
                                            'context_start': 0, 'context_text': text}]}}
    return run, wrapper, context, details


def source_pins_sample():
    return {'run_id': uid(1), 'corpus_snapshot_id': uid(2), 'dense_snapshot_id': uid(40),
            'members': [{'document_id': uid(10), 'version_id': uid(11),
                         'metadata_revision_id': uid(12), 'chunk_set_id': uid(19)}]}


def overlap_sample():
    run, evidence, _, _ = evidence_sample()
    assessment = evidence['assessment']
    graph = {'id': uid(30), 'assessment_id': uid(7), 'dataset_id': uid(9),
             'evidence_registry_snapshot_id': uid(3), 'registry_revision': 4,
             'current_registry_revision': 4, 'projection_revision': 4,
             'template': 'overlap', 'root_ids': [uid(10)], 'max_hops': 2, 'max_nodes': 100,
             'returned_node_count': 1, 'nodes': [{'id': uid(10), 'type': 'Document', 'record_revision_id': None}],
             'edges': [], 'records': [], 'assertions': [], 'reviews': [], 'state': 'ready',
             'truncated': False, 'overlap_assessment': 'unassessed', 'independent_studies': None,
             'unique_participants': None, 'safe_to_sum': False, 'explanation': 'Synthetic graph; overlap unknown.'}
    run['graph_result_ids'] = [uid(30)]
    wrapper = {'run_id': uid(1), 'assessment_id': uid(7), 'evidence_registry_snapshot_id': uid(3),
               'coverage': 'available', 'status': 'ready', 'results': [graph], 'warnings': []}
    return run, wrapper, assessment


def recovery_sample():
    run = run_sample('interrupted', 'pending')
    run['draft_id'] = run['assessment_id'] = run['draft_url'] = None
    run['context_id'] = None
    run['usage']['generation_calls'] = run['usage']['rerank_calls'] = 0
    run['usage'].update(new_estimated_usd=.00002, reserved_usd=.24998)
    run['progress'] = {'current_stages': [], 'completed_stages': [
        'validate_scope', 'normalize_query', 'prepare_retrieval', 'retrieve_dense', 'retrieve_lexical', 'fuse'],
        'stage_count': 17, 'last_event_seq': 13}
    proof = {'run': run, 'checkpoint_id': uid(40),
             'checkpoint_state': {'schema_version': 'm11-state-v1', 'run_id': uid(1), 'workspace_id': uid(41),
                'profile_id': 'papers-m11-v1', 'configuration_hash': 'a' * 64, 'corpus_snapshot_id': uid(2),
                'registry_snapshot_id': uid(3), 'registry_revision': 4,
                'dense_result_ref': uid(42), 'lexical_result_ref': uid(43), 'search_id': uid(4)},
             'stages': [{'stage': stage, 'revision': 1, 'input_hash': 'e' * 64,
                         'output_ref': ref, 'output_hash': 'f' * 64,
                         'canonical_refs': {'search_id':uid(4)} if stage == 'fuse' else {}}
                        for stage, ref in [('retrieve_dense', uid(42)), ('retrieve_lexical', uid(43)), ('fuse', uid(47))]],
             'calls': [{'operation': 'query_embedding', 'revision': 1, 'request_hash': 'a' * 64,
                        'state': 'received', 'response_ref': uid(44), 'response_hash': 'b' * 64,
                        'submission_count': 1, 'reserved_usd': 0, 'estimated_usd': .00002, 'uncertain_usd': 0}],
             'budget': {'admission_day': '2026-11-03', 'envelope_id': uid(45), 'admission_count': 1,
                        'reserved_usd': .24998, 'settled_usd': .00002, 'uncertain_usd': 0},
             'evidence_ids': [], 'citation_ids': []}
    after = copy.deepcopy(proof)
    after['checkpoint_id'] = uid(46)
    after['run']['status'] = 'running'
    after['run']['resume_allowed'] = False
    after['run']['resume_count'] = 1
    after['run']['remaining_ms'] = 100000
    return proof, after


def event_sample():
    events = []
    for stage in ['validate_scope', 'normalize_query', 'prepare_retrieval', 'retrieve_dense',
                  'retrieve_lexical', 'fuse', 'rerank', 'select_context', 'bind_draft',
                  'extract_evidence', 'check_overlap', 'reconcile_evidence', 'draft_answer', 'verify_citations']:
        for kind, state in [('stage_started', 'running'), ('stage_completed', 'succeeded')]:
            events.append({'run_id': uid(1), 'seq': len(events) + 1, 'type': kind,
                'occurred_at': f'2026-11-03T10:00:{len(events) + 1:02d}Z', 'status': 'running',
                'stage': stage, 'stage_status': state, 'code': None, 'summary': 'Synthetic stage proof.', 'usage': None})
    return events


def test_synthetic_run_is_valid_but_not_live_acceptance():
    assert checker().verify_run(run_sample())['scope'] == 'run_contract'


@pytest.mark.parametrize('fault', ['unknown_field', 'raw_question', 'uuid', 'hash', 'bool_integer', 'generation_cap',
    'repair_cap', 'embedding_cap', 'rerank_cap', 'graph_cap', 'nan', 'negative_cost', 'unknown_cost_status',
    'uncertain_unflagged', 'unknown_resumable', 'unknown_retryable', 'error_as_success', 'failed_without_error',
    'reviewed', 'insufficient_supported', 'terminal_resumable', 'unfinished_terminal', 'finished_active',
    'deadline_reset', 'timezone', 'stage_overlap', 'unknown_stage', 'three_current', 'wrong_stage_count',
    'event_cap', 'duplicate_graph', 'foreign_url', 'warning_code', 'warning_prose', 'limitation_prose',
    'resume_cap', 'timing_overflow', 'negative_remaining', 'draft_url_mismatch'])
def test_forged_run_contract_is_rejected(fault):
    r = run_sample()
    if fault == 'unknown_field': r['extra'] = True
    if fault == 'raw_question': r['question'] = 'Private source question'
    if fault == 'uuid': r['run_id'] = 'invented'
    if fault == 'hash': r['query_hash'] = 'B' * 64
    if fault == 'bool_integer': r['usage']['generation_calls'] = True
    if fault == 'generation_cap': r['usage']['generation_calls'] = 6
    if fault == 'repair_cap': r['usage']['repair_count'] = 2
    if fault == 'embedding_cap': r['usage']['embedding_calls'] = 2
    if fault == 'rerank_cap': r['usage']['rerank_calls'] = 2
    if fault == 'graph_cap': r['usage']['graph_queries'] = 4
    if fault == 'nan': r['usage']['new_estimated_usd'] = float('nan')
    if fault == 'negative_cost': r['usage']['reserved_usd'] = -.01
    if fault == 'unknown_cost_status': r['usage']['cost_status'] = 'complete'
    if fault == 'uncertain_unflagged': r['usage']['uncertain_usd'] = .02
    if fault in ('unknown_resumable', 'unknown_retryable'):
        r = run_sample('failed', 'pending')
        r['error'] = {'code': 'PROVIDER_OUTCOME_UNKNOWN', 'retryable': fault == 'unknown_retryable'}
        r['usage']['uncertain'] = True
        r['usage']['uncertain_usd'] = .02
        r['resume_allowed'] = fault == 'unknown_resumable'
    if fault == 'error_as_success': r['error'] = {'code': 'INTERNAL_ERROR', 'retryable': False}
    if fault == 'failed_without_error': r['status'] = 'failed'
    if fault == 'reviewed': r['answer_status'] = 'reviewed'
    if fault == 'insufficient_supported': r['status'] = 'insufficient'
    if fault == 'terminal_resumable': r['resume_allowed'] = True
    if fault == 'unfinished_terminal': r['finished_at'] = None
    if fault == 'finished_active': r['status'] = 'running'
    if fault == 'deadline_reset': r['deadline_at'] = '2026-11-03T10:03:01Z'
    if fault == 'timezone': r['created_at'] = '2026-11-03T10:00:00'
    if fault == 'stage_overlap': r['progress']['current_stages'] = ['extract_evidence']
    if fault == 'unknown_stage': r['progress']['completed_stages'][0] = 'external_enrichment'
    if fault == 'three_current': r['progress']['completed_stages'] = []; r['progress']['current_stages'] = ['fuse', 'rerank', 'select_context']
    if fault == 'wrong_stage_count': r['progress']['stage_count'] = 18
    if fault == 'event_cap': r['progress']['last_event_seq'] = 501
    if fault == 'duplicate_graph': r['graph_result_ids'] = [uid(30), uid(30)]
    if fault == 'foreign_url': r['evidence_url'] = '/api/v1/runs/' + uid(99) + '/evidence'
    if fault == 'warning_code': r['warnings'] = [{'code': 'MODEL_SAID_OK', 'message': 'Synthetic', 'stage': None}]
    if fault == 'warning_prose': r['warnings'] = [{'code': 'OVERLAP_UNKNOWN', 'message': 'x' * 301, 'stage': None}]
    if fault == 'limitation_prose': r['limitations'] = ['No overlapping patients were found']
    if fault == 'resume_cap': r['resume_count'] = 3
    if fault == 'timing_overflow': r['execution_ms'] = 120001
    if fault == 'negative_remaining': r['remaining_ms'] = -1
    if fault == 'draft_url_mismatch': r['draft_url'] = '/api/v1/evidence-drafts/' + uid(99)
    check = checker().verify_run
    with pytest.raises(AssertionError): check(r)


def test_source_checks_require_actual_context_and_details():
    r, e, c, d = evidence_sample()
    m = checker()
    assert m.verify_evidence(r, e)['scope'] == 'structural_only'
    result = m.verify_evidence(r, e, context=c, details=d, source_pins=source_pins_sample())
    assert result['scope'] == 'source_bindings' and result['supported_claims'] == 1


@pytest.mark.parametrize('fault', ['foreign_run', 'foreign_draft', 'foreign_context', 'foreign_search', 'foreign_snapshot',
    'foreign_query', 'foreign_registry', 'foreign_revision', 'reassessment', 'foreign_summary', 'false_count',
    'duplicate_summary', 'invented_evidence', 'invented_citation', 'source_quote', 'wrong_offset', 'foreign_metadata',
    'foreign_source_span', 'wrong_revision', 'unsupported_wording', 'wrong_number', 'wrong_unit', 'negation',
    'identity_count', 'unknown_support', 'pending_draft', 'missing_assessment', 'bool_revision', 'too_many_claims',
    'unavailable_with_draft', 'failed_as_empty', 'unknown_as_success', 'duplicate_evidence', 'duplicate_citation',
    'duplicate_document', 'summary_ids', 'draft_generation_cap', 'draft_output_cap', 'orphan_supported_citation'])
def test_forged_scientific_proofs_are_rejected(fault):
    r, e, c, d = evidence_sample()
    draft, assessment = e['draft'], e['assessment']
    if fault == 'foreign_run': e['run_id'] = uid(99)
    if fault == 'foreign_draft': draft['id'] = uid(99)
    if fault == 'foreign_context': draft['context_id'] = uid(99)
    if fault == 'foreign_search': draft['search_id'] = uid(99)
    if fault == 'foreign_snapshot': draft['snapshot_id'] = uid(99)
    if fault == 'foreign_query': draft['query_hash'] = 'f' * 64
    if fault == 'foreign_registry': assessment['evidence_registry_snapshot_id'] = uid(99)
    if fault == 'foreign_revision': assessment['registry_revision'] = 5
    if fault == 'reassessment': assessment['basis'] = 'explicit_reassessment'
    if fault == 'foreign_summary': assessment['summaries'][0]['assessment_id'] = uid(99)
    if fault == 'false_count': assessment['summaries'][0]['value'] = 99
    if fault == 'duplicate_summary': assessment['summaries'][1] = assessment['summaries'][0]
    if fault == 'invented_evidence': draft['claims'][0]['evidence_ids'] = [uid(99)]
    if fault == 'invented_citation': draft['claims'][0]['citation_ids'] = [uid(99)]
    if fault == 'source_quote': draft['citations'][0]['quote'] = 'Fabricated quotation.'
    if fault == 'wrong_offset': draft['citations'][0]['source_end'] += 1
    if fault == 'foreign_metadata': draft['citations'][0]['metadata_revision_id'] = uid(99)
    if fault == 'foreign_source_span': draft['citations'][0]['source_span_id'] = uid(99)
    if fault == 'wrong_revision': draft['citations'][0]['claim_revision'] = 2
    if fault == 'unsupported_wording': draft['claims'][0]['claim_text'] = 'The model prevented fibrosis.'
    if fault == 'wrong_number': draft['claims'][0]['claim_text'] = 'The model predicted 99 cases.'
    if fault == 'wrong_unit': draft['claims'][0]['claim_text'] = 'The effect was 2 mg.'
    if fault == 'negation': draft['claims'][0]['claim_text'] = 'The model did not predict fibrosis.'
    if fault == 'identity_count': draft['claims'][0]['claim_text'] = 'Three independent studies showed benefit.'
    if fault == 'unknown_support': draft['citations'][0]['support_check'] = 'unknown'
    if fault == 'pending_draft': draft['status'] = 'running'
    if fault == 'missing_assessment': e['assessment'] = None
    if fault == 'bool_revision': draft['claims'][0]['revision'] = True
    if fault == 'too_many_claims': draft['claims'] *= 9
    if fault == 'unavailable_with_draft': e['availability'] = 'unavailable'
    if fault == 'failed_as_empty': r = run_sample('failed', 'pending'); e.update(status='failed', answer_status='pending', availability='empty', draft=None, assessment=None)
    if fault == 'unknown_as_success': e['unavailable_reason'] = 'PROVIDER_OUTCOME_UNKNOWN'
    if fault == 'duplicate_evidence': draft['evidence'] *= 2
    if fault == 'duplicate_citation': draft['citations'] *= 2
    if fault == 'duplicate_document': assessment['document_ids'] *= 2
    if fault == 'summary_ids': assessment['summaries'][1]['id'] = assessment['summaries'][0]['id']
    if fault == 'draft_generation_cap': draft['usage']['generation_calls'] = 6
    if fault == 'draft_output_cap': draft['usage']['output_tokens'] = 6001
    if fault == 'orphan_supported_citation': draft['claims'][0]['citation_ids'] = []
    check = checker().verify_evidence
    with pytest.raises(AssertionError): check(r, e, context=c, details=d, source_pins=source_pins_sample())


def test_empty_insufficient_is_terminal_and_not_pending():
    r = run_sample('insufficient', 'insufficient')
    r.update(search_id=None, context_id=None, draft_id=None, assessment_id=None, draft_url=None)
    r['usage'].update(generation_calls=0, embedding_calls=0, rerank_calls=0)
    e = evidence_sample()[1]
    e.update(status='insufficient', answer_status='insufficient', draft=None, assessment=None, availability='empty')
    o = {'run_id': uid(1), 'assessment_id': None, 'evidence_registry_snapshot_id': uid(3),
         'coverage': 'not_assessable', 'status': 'not_assessed', 'results': [], 'warnings': []}
    m = checker()
    assert m.verify_evidence(r, e)['availability'] == 'empty'
    assert m.verify_overlap(r, o)['scope'] == 'overlap_bindings'
    e['availability'] = 'pending'
    with pytest.raises(AssertionError): m.verify_evidence(r, e)


def test_graph_uses_original_assessment_and_not_labels():
    r, o, a = overlap_sample()
    assert checker().verify_overlap(r, o, assessment=a)['scope'] == 'overlap_bindings'


@pytest.mark.parametrize('state', ['ready', 'stale', 'truncated'])
def test_operational_graph_failure_preserves_proven_partial_saved_results(state):
    r, o, a = overlap_sample()
    graph = o['results'][0]
    graph['state'] = state
    if state == 'stale': graph['current_registry_revision'] = 5
    if state == 'truncated': graph['truncated'] = True
    o.update(coverage='unavailable', status='unavailable', warnings=[
        {'code':'GRAPH_UNAVAILABLE', 'message':'Graph query incomplete.', 'stage':'check_overlap'}])
    assert checker().verify_overlap(r, o, assessment=a)['scope'] == 'overlap_bindings'


@pytest.mark.parametrize('fault', ['source_removed_with_content', 'unavailable_without_its_code',
    'ready_empty', 'bounded_without_warning', 'stale_without_warning', 'truncated_without_warning',
    'bounded_as_available', 'unavailable_as_bounded', 'missing_saved_ids'])
def test_graph_wrapper_cannot_promote_or_conceal_incomplete_results(fault):
    r, o, a = overlap_sample()
    if fault == 'source_removed_with_content':
        o.update(status='unavailable', coverage='unavailable', warnings=[
            {'code':'SOURCE_VERIFICATION_UNAVAILABLE','message':'Source unavailable.','stage':None}])
    if fault == 'unavailable_without_its_code':
        o.update(status='unavailable', coverage='unavailable', warnings=[
            {'code':'MACHINE_REVIEW_ONLY','message':'Machine checked.','stage':None}])
    if fault == 'ready_empty': o['results'] = []; r['graph_result_ids'] = []
    if fault == 'bounded_without_warning': o['coverage'] = 'bounded_subset'
    if fault == 'stale_without_warning':
        o.update(status='stale', coverage='bounded_subset')
        o['results'][0].update(state='stale', current_registry_revision=5)
    if fault == 'truncated_without_warning':
        o.update(status='truncated', coverage='bounded_subset')
        o['results'][0].update(state='truncated', truncated=True)
    if fault == 'bounded_as_available': o['warnings'] = [
        {'code':'GRAPH_BOUNDED_SUBSET','message':'Only selected roots checked.','stage':'check_overlap'}]
    if fault == 'unavailable_as_bounded': o.update(status='unavailable', coverage='bounded_subset')
    if fault == 'missing_saved_ids': o.update(status='pending', coverage='pending', results=[])
    with pytest.raises(AssertionError): checker().verify_overlap(r, o, assessment=a)


def test_bounded_ready_graph_retains_explicit_omitted_root_warning():
    r, o, a = overlap_sample()
    o['coverage'] = 'bounded_subset'
    o['warnings'] = [{'code':'GRAPH_BOUNDED_SUBSET','message':'Only selected roots checked.','stage':'check_overlap'}]
    assert checker().verify_overlap(r, o, assessment=a)['scope'] == 'overlap_bindings'


@pytest.mark.parametrize('fault', ['foreign_run', 'foreign_assessment', 'foreign_registry', 'foreign_revision', 'foreign_graph',
    'duplicate_graph', 'duplicate_template', 'participants', 'independence', 'safe_sum', 'forged_node', 'false_count',
    'stale_as_ready', 'unavailable_with_content', 'missing_assessment', 'unknown_template', 'too_many_roots',
    'unavailable_without_warning', 'truncated_as_complete'])
def test_overlap_binding_and_count_forgery_is_rejected(fault):
    r, o, a = overlap_sample()
    graph = o['results'][0]
    if fault == 'foreign_run': o['run_id'] = uid(99)
    if fault == 'foreign_assessment': o['assessment_id'] = uid(99)
    if fault == 'foreign_registry': graph['evidence_registry_snapshot_id'] = uid(99)
    if fault == 'foreign_revision': graph['registry_revision'] = 5
    if fault == 'foreign_graph': graph['id'] = uid(99)
    if fault == 'duplicate_graph': o['results'] *= 2
    if fault == 'duplicate_template':
        other = copy.deepcopy(graph); other['id'] = uid(31); o['results'].append(other); r['graph_result_ids'].append(uid(31))
    if fault == 'participants': graph['unique_participants'] = 100
    if fault == 'independence': graph['independent_studies'] = 1
    if fault == 'safe_sum': graph['safe_to_sum'] = True
    if fault == 'forged_node': graph['nodes'][0]['id'] = uid(99)
    if fault == 'false_count': graph['returned_node_count'] = 0
    if fault == 'stale_as_ready': graph['current_registry_revision'] = 5
    if fault == 'unavailable_with_content': o.update(coverage='unavailable', status='unavailable')
    if fault == 'missing_assessment': a = None
    if fault == 'unknown_template': graph['template'] = 'raw-cypher'
    if fault == 'too_many_roots': graph['root_ids'] = [uid(n) for n in range(100, 121)]
    if fault == 'unavailable_without_warning': o.update(coverage='unavailable', status='unavailable', results=[])
    if fault == 'truncated_as_complete': graph.update(truncated=True, state='truncated')
    check = checker().verify_overlap
    with pytest.raises(AssertionError): check(r, o, assessment=a)


def test_recovery_allows_new_downstream_work_without_repeating_completed_work():
    before, after = recovery_sample()
    after['calls'].append({'operation': 'rerank', 'revision': 1, 'request_hash': 'c' * 64,
        'state': 'received', 'response_ref': uid(50), 'response_hash': 'd' * 64, 'submission_count': 1,
        'reserved_usd': 0, 'estimated_usd': .002, 'uncertain_usd': 0})
    after['run']['usage']['rerank_calls'] = 1
    after['budget'].update(reserved_usd=.24798, settled_usd=.00202)
    after['run']['usage'].update(new_estimated_usd=.00202, reserved_usd=.24798)
    assert checker().verify_recovery(before, after)['scope'] == 'recovery_audit'


@pytest.mark.parametrize('fault', ['deadline_reset', 'start_reset', 'new_run', 'registry_repin', 'configuration_repin',
    'filter_repin', 'deleted_stage', 'changed_branch', 'changed_stage_hash', 'duplicate_stage', 'repeated_submission',
    'changed_response', 'deleted_call', 'new_envelope', 'new_admission', 'midnight_reset', 'released_unknown',
    'unknown_retried', 'unknown_resumable', 'duplicate_evidence', 'duplicate_citation', 'discarded_evidence',
    'raw_checkpoint', 'checkpoint_run', 'checkpoint_branch', 'checkpoint_size', 'paid_count_cap'])
def test_recovery_cannot_forge_continuity_or_erase_costs(fault):
    before, after = recovery_sample()
    if fault == 'deadline_reset': after['run']['deadline_at'] = '2026-11-03T10:03:01Z'
    if fault == 'start_reset': after['run']['execution_started_at'] = '2026-11-03T10:00:11Z'; after['run']['deadline_at'] = '2026-11-03T10:02:11Z'
    if fault == 'new_run': after['run']['run_id'] = uid(99)
    if fault == 'registry_repin': after['run']['evidence_registry_snapshot_id'] = uid(99)
    if fault == 'configuration_repin': after['run']['configuration_hash'] = 'f' * 64
    if fault == 'filter_repin': after['run']['filter_hash'] = 'f' * 64
    if fault == 'deleted_stage': after['stages'].pop()
    if fault == 'changed_branch': after['stages'][0]['output_ref'] = uid(99)
    if fault == 'changed_stage_hash': after['stages'][0]['output_hash'] = 'a' * 64
    if fault == 'duplicate_stage': after['stages'].append(after['stages'][0])
    if fault == 'repeated_submission': after['calls'][0]['submission_count'] = 2
    if fault == 'changed_response': after['calls'][0]['response_ref'] = uid(99)
    if fault == 'deleted_call': after['calls'] = []
    if fault == 'new_envelope': after['budget']['envelope_id'] = uid(99)
    if fault == 'new_admission': after['budget']['admission_count'] = 2
    if fault == 'midnight_reset': after['budget']['admission_day'] = '2026-11-04'
    if fault in ('released_unknown', 'unknown_retried', 'unknown_resumable'):
        for proof in (before, after):
            proof['calls'][0].update(state='unknown', response_ref=None, response_hash=None, reserved_usd=.01, estimated_usd=0, uncertain_usd=.01)
            proof['budget']['uncertain_usd'] = .01
            proof['run'].update(status='failed', finished_at='2026-11-03T10:00:11Z', resume_allowed=False,
                error={'code': 'PROVIDER_OUTCOME_UNKNOWN', 'retryable': False})
            proof['run']['usage'].update(uncertain=True, uncertain_usd=.01)
        if fault == 'released_unknown': after['calls'][0]['uncertain_usd'] = 0; after['budget']['uncertain_usd'] = 0
        if fault == 'unknown_retried': after['calls'][0]['submission_count'] = 2
        if fault == 'unknown_resumable': after['run']['resume_allowed'] = True
    if fault == 'duplicate_evidence': after['evidence_ids'] = [uid(60), uid(60)]
    if fault == 'duplicate_citation': after['citation_ids'] = [uid(61), uid(61)]
    if fault == 'discarded_evidence': before['evidence_ids'] = [uid(60)]
    if fault == 'raw_checkpoint': after['checkpoint_state']['question'] = 'Private question'
    if fault == 'checkpoint_run': after['checkpoint_state']['run_id'] = uid(99)
    if fault == 'checkpoint_branch': after['checkpoint_state']['dense_result_ref'] = uid(99)
    if fault == 'checkpoint_size': after['checkpoint_state']['input_ref'] = 'x' * 33000
    if fault == 'paid_count_cap': after['run']['usage']['generation_calls'] = 6
    check = checker().verify_recovery
    with pytest.raises(AssertionError): check(before, after)


def test_stage_order_proves_required_stages_before_generation():
    assert checker().verify_stage_order(event_sample())['scope'] == 'stage_order'


@pytest.mark.parametrize('fault', ['second_embedding_alias', 'second_revision_generation', 'false_call_count', 'false_settled_total', 'false_run_cost', 'erased_uncertain_charge', 'wrong_fused_search'])
def test_recovery_reconciles_journal_usage_and_budget(fault):
    before, after = recovery_sample()
    if fault == 'second_embedding_alias':
        extra = copy.deepcopy(after['calls'][0]); extra.update(operation='embedding', response_ref=uid(90)); after['calls'].append(extra)
    if fault == 'second_revision_generation':
        extra = copy.deepcopy(after['calls'][0]); extra.update(operation='draft', revision=2, response_ref=uid(90)); after['calls'].append(extra)
    if fault == 'false_call_count': after['run']['usage']['embedding_calls'] = 0
    if fault == 'false_settled_total': after['budget']['settled_usd'] = 0
    if fault == 'false_run_cost': after['run']['usage']['new_estimated_usd'] = 0
    if fault == 'wrong_fused_search': after['stages'][-1]['canonical_refs']['search_id'] = uid(91)
    if fault == 'erased_uncertain_charge':
        after['calls'][0].update(state='unknown', response_ref=None, response_hash=None, estimated_usd=0, reserved_usd=.0008, uncertain_usd=.0008)
        after['run'].update(status='failed', finished_at='2026-11-03T10:00:11Z', resume_allowed=False, error={'code':'PROVIDER_OUTCOME_UNKNOWN','retryable':False})
        after['run']['usage'].update(uncertain=True, uncertain_usd=.0008)
    with pytest.raises(AssertionError): checker().verify_recovery(before, after)


def test_skipped_completion_cannot_stand_in_for_retrieval_before_generation():
    events = event_sample()[:2]
    events[0].update(type='stage_completed', stage='reconcile_evidence', stage_status='skipped', code='REPAIR_NOT_NEEDED')
    events[1].update(type='stage_started', stage='draft_answer', stage_status='running')
    with pytest.raises(AssertionError): checker().verify_stage_order(events)


@pytest.mark.parametrize('stage,reason', [
    ('check_overlap', 'CANCEL_REQUESTED'),
    ('rerank', 'EMPTY_SCOPE'),
    ('rerank', 'NO_RETRIEVAL_RESULTS'),
])
def test_terminating_skip_cannot_resume_scientific_generation(stage, reason):
    events = event_sample()
    completion = next(e for e in events if e['stage'] == stage and e['type'] == 'stage_completed')
    completion.update(stage_status='skipped', code=reason)
    with pytest.raises(AssertionError): checker().verify_stage_order(events)


@pytest.mark.parametrize('reason', ['NO_SELECTED_CONTEXT', 'NO_ACCEPTED_EVIDENCE', 'NO_SUPPORTED_CLAIMS'])
def test_empty_branch_skip_reason_cannot_be_attached_to_an_earlier_stage(reason):
    events = event_sample()[:14]
    events[-1].update(stage_status='skipped', code=reason)
    with pytest.raises(AssertionError): checker().verify_stage_order(events)


@pytest.mark.parametrize('reason', ['CANCEL_REQUESTED', 'EMPTY_SCOPE', 'NO_RETRIEVAL_RESULTS'])
def test_terminating_skip_allows_safe_finalization_and_terminal_outcome(reason):
    events = event_sample()[:14]
    events[-1].update(stage_status='skipped', code=reason)
    terminal_status = 'cancelled' if reason == 'CANCEL_REQUESTED' else 'insufficient'
    for kind, stage, stage_status, status in [
        ('stage_started', 'finalize', 'running', 'running'),
        ('stage_completed', 'finalize', 'succeeded', 'running'),
        ('cancelled' if reason == 'CANCEL_REQUESTED' else 'completed', None, None, terminal_status),
    ]:
        event = copy.deepcopy(events[-1])
        event.update(seq=len(events)+1, type=kind, stage=stage, stage_status=stage_status,
                     status=status, code=None)
        events.append(event)
    assert checker().verify_stage_order(events)['scope'] == 'stage_order'


def test_cancellation_skip_cannot_end_as_success():
    events = event_sample()[:14]
    events[-1].update(stage_status='skipped', code='CANCEL_REQUESTED')
    terminal = copy.deepcopy(events[-1])
    terminal.update(seq=15, type='completed', stage=None, stage_status=None, status='completed', code=None)
    events.append(terminal)
    with pytest.raises(AssertionError): checker().verify_stage_order(events)


def test_terminal_unknown_outcome_preserves_charge_without_enabling_resume():
    before, _ = recovery_sample()
    before['run'].update(status='failed', finished_at='2026-11-03T10:00:11Z', search_id=None,
                         resume_allowed=False, error={'code':'PROVIDER_OUTCOME_UNKNOWN','retryable':False})
    before['run']['usage'].update(new_estimated_usd=0, reserved_usd=.0008, uncertain_usd=.0008, uncertain=True)
    before['run']['progress']['completed_stages'] = ['validate_scope', 'normalize_query', 'prepare_retrieval']
    before['stages'] = []
    for field in ('dense_result_ref', 'lexical_result_ref', 'search_id'):
        before['checkpoint_state'].pop(field)
    before['calls'][0].update(state='unknown', response_ref=None, response_hash=None,
                              estimated_usd=0, reserved_usd=.0008, uncertain_usd=.0008)
    before['budget'].update(reserved_usd=.0008, settled_usd=0, uncertain_usd=.0008)
    after = copy.deepcopy(before)
    assert checker().verify_recovery(before, after)['scope'] == 'recovery_audit'


def test_unknown_paid_outcome_cannot_erase_hold_even_if_all_totals_agree():
    before, _ = recovery_sample()
    before['run'].update(status='failed', finished_at='2026-11-03T10:00:11Z', resume_allowed=False,
                         error={'code':'PROVIDER_OUTCOME_UNKNOWN','retryable':False})
    before['run']['usage'].update(new_estimated_usd=0, reserved_usd=0, uncertain_usd=0, uncertain=True)
    before['calls'][0].update(state='unknown', response_ref=None, response_hash=None,
                              estimated_usd=0, reserved_usd=0, uncertain_usd=0)
    before['budget'].update(reserved_usd=0, settled_usd=0, uncertain_usd=0)
    with pytest.raises(AssertionError): checker().verify_recovery(before, copy.deepcopy(before))


def test_received_response_pending_parse_is_resumable_with_its_reserved_hold():
    before, _ = recovery_sample()
    before['stages'] = []
    before['run']['search_id'] = None
    before['run']['progress']['completed_stages'] = ['validate_scope','normalize_query','prepare_retrieval']
    for field in ('dense_result_ref','lexical_result_ref','search_id'): before['checkpoint_state'].pop(field)
    before['run']['usage'].update(new_estimated_usd=0, reserved_usd=.25)
    before['calls'][0].update(estimated_usd=0, reserved_usd=.0008, uncertain_usd=0)
    before['budget'].update(reserved_usd=.25, settled_usd=0, uncertain_usd=0)
    assert checker().verify_recovery(before, copy.deepcopy(before))['scope'] == 'recovery_audit'


@pytest.mark.parametrize('status,amount,valid', [('failed',0,False),('failed',.0008,True),
    ('interrupted',0,True),('interrupted',.0008,False)])
def test_received_unsettled_uncertainty_matches_terminal_or_resumable_state(status,amount,valid):
    before,_=recovery_sample()
    if status=='failed':before['run'].update(status='failed',finished_at='2026-11-03T10:00:11Z',
        resume_allowed=False,error={'code':'PROVIDER_RESPONSE_INVALID','retryable':False})
    before['calls'][0].update(estimated_usd=0,reserved_usd=.0008,uncertain_usd=amount)
    before['budget'].update(reserved_usd=.0008,settled_usd=0,uncertain_usd=amount)
    before['run']['usage'].update(new_estimated_usd=0,reserved_usd=.0008,uncertain_usd=amount,uncertain=bool(amount))
    if valid:assert checker().verify_recovery(before,copy.deepcopy(before))['scope']=='recovery_audit'
    else:
        with pytest.raises(AssertionError):checker().verify_recovery(before,copy.deepcopy(before))


def test_nonexistent_pre_send_journal_state_cannot_forge_a_submission():
    before,_=recovery_sample()
    before['calls'][0].update(state='failed_before_send',response_ref=None,response_hash=None)
    with pytest.raises(AssertionError):checker().verify_recovery(before,copy.deepcopy(before))


@pytest.mark.parametrize('fault', ['generation_first', 'missing_lexical', 'repeated_extract', 'repair_before_verify',
    'recheck_before_repair', 'duplicate_sequence', 'foreign_run', 'unknown_stage', 'skipped_without_reason',
    'work_after_cancel', 'two_terminal', 'generic_error_success', 'unknown_code', 'event_size'])
def test_bad_progress_history_does_not_prove_execution(fault):
    events = event_sample()
    if fault == 'generation_first': events = events[18:20]
    if fault == 'missing_lexical': events = [e for e in events if e['stage'] != 'retrieve_lexical']
    if fault == 'repeated_extract': events += copy.deepcopy(events[18:20])
    if fault in ('repair_before_verify', 'recheck_before_repair'):
        event = copy.deepcopy(events[-2]); event['stage'] = 'repair' if fault == 'repair_before_verify' else 'recheck'; events = events[:-2] + [event]
    if fault == 'duplicate_sequence': events[1]['seq'] = 1
    if fault == 'foreign_run': events[-1]['run_id'] = uid(99)
    if fault == 'unknown_stage': events[0]['stage'] = 'mcp_enrich'
    if fault == 'skipped_without_reason': events[1].update(stage_status='skipped', code=None)
    if fault == 'two_terminal':
        terminal = copy.deepcopy(events[-1]); terminal.update(type='completed', status='completed', stage=None, stage_status=None); events += [terminal, terminal.copy()]
    if fault == 'generic_error_success': events[-1].update(type='completed', status='failed', stage=None, stage_status=None, code='INTERNAL_ERROR')
    if fault == 'unknown_code': events[-1]['code'] = 'PROVIDER_RAW_ERROR'
    if fault == 'event_size': events[-1]['summary'] = 'x' * 4100
    if fault != 'duplicate_sequence':
        for i, event in enumerate(events, 1): event['seq'] = i
    check = checker().verify_stage_order
    with pytest.raises(AssertionError): check(events, cancel_after_seq=18 if fault == 'work_after_cancel' else None)

@pytest.mark.parametrize('fault', ['missing_pins', 'foreign_run', 'foreign_snapshot', 'foreign_dense', 'missing_member', 'duplicate_member', 'foreign_chunk_set', 'foreign_version', 'foreign_metadata', 'extra_field'])
def test_source_bindings_require_independent_frozen_metadata_pins(fault):
    r,e,c,d=evidence_sample();pins=source_pins_sample()
    if fault == 'missing_pins': pins=None
    elif fault == 'foreign_run': pins['run_id']=uid(99)
    elif fault == 'foreign_snapshot': pins['corpus_snapshot_id']=uid(99)
    elif fault == 'foreign_dense': pins['dense_snapshot_id']='invalid'
    elif fault == 'missing_member': pins['members']=[]
    elif fault == 'duplicate_member': pins['members']*=2
    elif fault == 'foreign_chunk_set': pins['members'][0]['chunk_set_id']=uid(99)
    elif fault == 'foreign_version': pins['members'][0]['version_id']=uid(99)
    elif fault == 'foreign_metadata': pins['members'][0]['metadata_revision_id']=uid(99)
    elif fault == 'extra_field': pins['members'][0]['untrusted']='text'
    with pytest.raises(AssertionError):
        checker().verify_evidence(r,e,context=c,details=d,source_pins=pins)


def test_actual_context_contract_does_not_invent_metadata_revision_field():
    r,e,c,d=evidence_sample()
    assert 'metadata_revision_id' not in c['candidates'][0]['candidate']
    assert checker().verify_evidence(r,e,context=c,details=d,source_pins=source_pins_sample())['scope']=='source_bindings'
