"""Independent M11 proof checks. No synthetic object proves a live integration.

These functions use no production workflow validator. Source-binding checks
verify recorded support and exact source spans, not scientific truth or human
review. Callers must separately identify how each proof was obtained.
"""
from datetime import datetime
import importlib.util
import json
import math
from pathlib import Path
import re
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
STAGES = ('validate_scope', 'normalize_query', 'prepare_retrieval', 'retrieve_dense',
          'retrieve_lexical', 'fuse', 'rerank', 'select_context', 'bind_draft',
          'extract_evidence', 'check_overlap', 'reconcile_evidence', 'draft_answer',
          'verify_citations', 'repair', 'recheck', 'finalize')
TERMINAL = {'completed', 'insufficient', 'degraded', 'failed', 'cancelled'}
STATUSES = TERMINAL | {'queued', 'running', 'interrupted'}
ERRORS = set('INVALID_REQUEST REQUEST_TOO_LARGE NOT_FOUND ENRICHMENT_NOT_ENABLED PROFILE_UNAVAILABLE CONFIGURATION_MISMATCH IDEMPOTENCY_CONFLICT SNAPSHOT_NOT_READY SNAPSHOT_REVOKED FILTER_SCOPE_MISMATCH SOURCE_UNAVAILABLE REGISTRY_SOURCE_UNAVAILABLE CHECKPOINT_UNAVAILABLE RUN_CONCURRENCY_LIMIT RUN_BUDGET_EXCEEDED DAILY_BUDGET_EXCEEDED RUN_NOT_RESUMABLE RUN_DEADLINE_EXCEEDED PROVIDER_OUTCOME_UNKNOWN PROVIDER_UNAVAILABLE PROVIDER_RESPONSE_INVALID RETRIEVAL_FAILED VERIFICATION_FAILED WORKER_OWNERSHIP_LOST EVENT_CURSOR_INVALID INTERNAL_ERROR'.split())
WARNINGS = set('EMPTY_SCOPE NO_RETRIEVAL_RESULTS NO_SELECTED_CONTEXT NO_ACCEPTED_EVIDENCE NO_SUPPORTED_CLAIMS PARTIAL_SUPPORT RERANK_FALLBACK GRAPH_NOT_ASSESSABLE GRAPH_UNAVAILABLE GRAPH_STALE GRAPH_TRUNCATED GRAPH_BOUNDED_SUBSET IDENTITY_REVIEW_REQUIRED OVERLAP_UNKNOWN REPAIR_BUDGET_UNAVAILABLE PROVIDER_COST_UNCERTAIN PRICE_INCOMPLETE CANDIDATES_REJECTED EVIDENCE_REJECTED CLAIMS_REJECTED CONFLICT_PROPOSAL_REJECTED WORKER_INTERRUPTED TRACE_DELIVERY_FAILED CACHED_RESULT_REUSED SOURCE_VERIFICATION_UNAVAILABLE SCOPE_BREADTH_LIMITATION MACHINE_REVIEW_ONLY'.split())
LIMITATIONS = set('GRAPH_NOT_ASSESSABLE GRAPH_UNAVAILABLE GRAPH_STALE GRAPH_TRUNCATED GRAPH_BOUNDED_SUBSET IDENTITY_REVIEW_REQUIRED OVERLAP_UNKNOWN REPAIR_BUDGET_UNAVAILABLE PROVIDER_COST_UNCERTAIN PRICE_INCOMPLETE SCOPE_BREADTH_LIMITATION MACHINE_REVIEW_ONLY'.split())
SKIPS = set('EMPTY_SCOPE NO_RETRIEVAL_RESULTS NO_SELECTED_CONTEXT NO_ACCEPTED_EVIDENCE NO_SUPPORTED_CLAIMS GRAPH_NOT_ASSESSABLE REPAIR_NOT_NEEDED REPAIR_BUDGET_UNAVAILABLE CANCEL_REQUESTED'.split())
RUN_FIELDS = set('run_id schema_version status answer_status created_at execution_started_at finished_at deadline_at execution_ms remaining_ms queued_ms cancel_requested_at profile_id configuration_hash query_hash corpus_snapshot_id evidence_registry_snapshot_id registry_revision filter_hash search_id context_id draft_id assessment_id graph_result_ids draft_url evidence_url overlap_url progress warnings limitations usage resume_allowed resume_count error trace'.split())


def closed(value, fields):
    assert isinstance(value, dict) and set(value) == set(fields)


def bounded_json(value, maximum):
    try:
        assert len(json.dumps(value, allow_nan=False).encode()) <= maximum
    except (ValueError, TypeError, RecursionError):
        raise AssertionError('Invalid bounded JSON proof') from None


def number(value, maximum=None, integer=False):
    assert type(value) is int if integer else type(value) in (int, float)
    assert math.isfinite(value) and value >= 0 and (maximum is None or value <= maximum)


def identity(value):
    assert isinstance(value, str)
    try:
        assert str(UUID(value)) == value
    except (ValueError, AttributeError):
        raise AssertionError('Invalid identity') from None


def distinct(values, maximum, *, ids=True):
    assert isinstance(values, list) and len(values) <= maximum and len(set(values)) == len(values)
    if ids:
        for value in values: identity(value)


def fingerprint(value):
    assert isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def timestamp(value):
    assert isinstance(value, str)
    try:
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        assert result.tzinfo is not None and result.utcoffset().total_seconds() == 0
        return result
    except (ValueError, AttributeError):
        raise AssertionError('Invalid UTC timestamp') from None


def warnings(values):
    assert isinstance(values, list) and len(values) <= 32
    for value in values:
        closed(value, ('code', 'message', 'stage'))
        assert value['code'] in WARNINGS
        assert isinstance(value['message'], str) and 1 <= len(value['message']) <= 300
        assert value['stage'] is None or value['stage'] in STAGES


def usage(value):
    closed(value, 'generation_calls repair_count embedding_calls rerank_calls graph_queries new_estimated_usd reused_estimated_usd reserved_usd uncertain_usd cost_status uncertain'.split())
    for key, cap in [('generation_calls', 5), ('repair_count', 1), ('embedding_calls', 1), ('rerank_calls', 1), ('graph_queries', 3)]:
        number(value[key], cap, integer=True)
    for key in ('new_estimated_usd', 'reused_estimated_usd', 'reserved_usd', 'uncertain_usd'):
        number(value[key])
    assert value['cost_status'] in ('partial', 'unknown') and type(value['uncertain']) is bool
    assert value['uncertain_usd'] == 0 or value['uncertain']
    assert value['new_estimated_usd'] + value['reserved_usd'] <= .25 + 1e-9


def verify_run(run):
    closed(run, RUN_FIELDS)
    bounded_json(run, 65536)
    assert run['schema_version'] == 'm11-run-v1' and run['profile_id'] == 'papers-m11-v1'
    assert run['status'] in STATUSES and run['answer_status'] in ('pending', 'supported', 'partial', 'insufficient')
    for key in ('run_id', 'corpus_snapshot_id', 'evidence_registry_snapshot_id'):
        identity(run[key])
    for key in ('search_id', 'context_id', 'draft_id', 'assessment_id'):
        if run[key] is not None: identity(run[key])
    for key in ('configuration_hash', 'query_hash', 'filter_hash'): fingerprint(run[key])
    number(run['registry_revision'], 2147483647, integer=True)
    created = timestamp(run['created_at'])
    started = timestamp(run['execution_started_at']) if run['execution_started_at'] else None
    deadline = timestamp(run['deadline_at']) if run['deadline_at'] else None
    assert (started is None) == (deadline is None)
    if started:
        assert started >= created and (deadline - started).total_seconds() == 120
    finished = timestamp(run['finished_at']) if run['finished_at'] else None
    assert bool(finished) == (run['status'] in TERMINAL)
    if finished: assert finished >= (started or created)
    if run['cancel_requested_at']: assert timestamp(run['cancel_requested_at']) >= created
    for key in ('execution_ms', 'remaining_ms'): number(run[key], 120000, integer=True)
    number(run['queued_ms'], 2147483647, integer=True)
    distinct(run['graph_result_ids'], 3)
    assert run['draft_url'] == ('/api/v1/evidence-drafts/' + run['draft_id'] if run['draft_id'] else None)
    for endpoint in ('evidence', 'overlap'):
        assert run[endpoint + '_url'] == f'/api/v1/runs/{run["run_id"]}/{endpoint}'
    progress = run['progress']
    closed(progress, ('current_stages', 'completed_stages', 'stage_count', 'last_event_seq'))
    for key, cap in [('current_stages', 2), ('completed_stages', 17)]:
        distinct(progress[key], cap, ids=False)
        assert set(progress[key]) <= set(STAGES)
    assert not set(progress['current_stages']) & set(progress['completed_stages'])
    assert type(progress['stage_count']) is int and progress['stage_count'] == 17
    number(progress['last_event_seq'], 500, integer=True)
    warnings(run['warnings'])
    distinct(run['limitations'], 32, ids=False)
    assert set(run['limitations']) <= LIMITATIONS
    usage(run['usage'])
    assert type(run['resume_allowed']) is bool
    number(run['resume_count'], 2, integer=True)
    if run['resume_allowed']:
        assert run['status'] == 'interrupted' and run['remaining_ms'] > 0 and run['resume_count'] < 2
        assert not run['usage']['uncertain']
    if run['error']:
        closed(run['error'], ('code', 'retryable'))
        assert run['error']['code'] in ERRORS and type(run['error']['retryable']) is bool
        assert run['status'] in ('failed', 'cancelled', 'interrupted')
        if run['error']['code'] == 'PROVIDER_OUTCOME_UNKNOWN':
            assert not run['error']['retryable'] and not run['resume_allowed'] and run['usage']['uncertain']
    if run['status'] == 'failed': assert run['error']
    if run['status'] == 'insufficient': assert run['answer_status'] == 'insufficient'
    if run['status'] in ('completed', 'degraded'): assert run['answer_status'] in ('supported', 'partial')
    closed(run['trace'], ('id', 'delivery_status'))
    identity(run['trace']['id'])
    assert run['trace']['delivery_status'] in ('disabled', 'pending', 'submitted', 'failed')
    return {'scope': 'run_contract', 'run_id': run['run_id'], 'status': run['status']}


def _independent_module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _assessment(run, assessment):
    assert isinstance(assessment, dict) and assessment['basis'] == 'original_draft'
    for field, run_field in [('id', 'assessment_id'), ('draft_id', 'draft_id'), ('context_id', 'context_id'),
                              ('snapshot_id', 'corpus_snapshot_id'), ('evidence_registry_snapshot_id', 'evidence_registry_snapshot_id'), ('registry_revision', 'registry_revision')]:
        assert assessment[field] == run[run_field]
    distinct(assessment['document_ids'], 200)
    distinct([s['id'] for s in assessment['summaries']], 6)
    for summary in assessment['summaries']:
        for field in ('member_ids', 'document_ids', 'unresolved_record_ids'): distinct(summary[field], 200)
    _independent_module('m09_smoke').verify_assessment(assessment)


def verify_evidence(run, evidence, *, context=None, details=None, source_pins=None):
    verify_run(run)
    closed(evidence, ('run_id', 'status', 'answer_status', 'input', 'draft', 'assessment', 'availability', 'unavailable_reason'))
    for field in ('run_id', 'status', 'answer_status'): assert evidence[field] == run[field]
    closed(evidence['input'], ('question', 'normalized_question', 'filters', 'corpus_snapshot_id'))
    assert evidence['input']['corpus_snapshot_id'] == run['corpus_snapshot_id']
    assert evidence['availability'] in ('pending', 'available', 'empty', 'unavailable')
    assert evidence['unavailable_reason'] is None or evidence['unavailable_reason'] in ERRORS
    draft, assessment = evidence['draft'], evidence['assessment']
    if evidence['availability'] != 'available':
        assert draft is None
        if evidence['availability'] == 'empty':
            assert run['status'] == 'insufficient' and assessment is None and run['draft_id'] is None
            assert evidence['unavailable_reason'] is None and run['usage']['generation_calls'] == 0
        elif evidence['availability'] == 'pending':
            assert run['status'] not in TERMINAL and evidence['unavailable_reason'] is None
        return {'scope': 'structural_only', 'availability': evidence['availability']}
    assert run['status'] in ('completed', 'degraded', 'insufficient') and evidence['unavailable_reason'] is None
    assert isinstance(draft, dict) and draft['status'] == 'completed' and draft['answer_status'] == run['answer_status']
    _assessment(run, assessment)
    for key, source in [('id', 'draft_id'), ('context_id', 'context_id'), ('search_id', 'search_id'), ('snapshot_id', 'corpus_snapshot_id'), ('query_hash', 'query_hash')]:
        assert draft[key] == run[source]
    number(draft['revision'], 2, integer=True)
    assert draft['revision'] >= 1
    calls = draft['usage']['generation_calls']
    number(calls, 5, integer=True)
    number(draft['usage']['output_tokens'], calls * 2000, integer=True)
    for key, cap in [('evidence', 8), ('claims', 8), ('citations', 24)]:
        assert isinstance(draft[key], list)
        distinct([item['id'] for item in draft[key]], cap)
    evidences = {item['id']: item for item in draft['evidence']}
    citations = {item['id']: item for item in draft['citations']}
    summaries = {item['id']: item for item in assessment['summaries']}
    used_citations = set()
    supported = 0
    for claim in draft['claims']:
        number(claim['revision'], 2, integer=True)
        assert 1 <= claim['revision'] <= draft['revision']
        distinct(claim['evidence_ids'], 8)
        distinct(claim['citation_ids'], 24)
        distinct(claim['count_summary_ids'], 6)
        assert set(claim['evidence_ids']) <= evidences.keys()
        assert set(claim['citation_ids']) <= citations.keys()
        assert set(claim['count_summary_ids']) <= summaries.keys()
        for citation_id in claim['citation_ids']:
            citation = citations[citation_id]
            assert citation['claim_id'] == claim['id'] and citation['claim_revision'] == claim['revision']
            assert citation['document_id'] in assessment['document_ids']
            assert any(citation['chunk_id'] in evidences[eid]['chunk_ids'] and citation['source_span_id'] in evidences[eid]['source_span_ids'] for eid in claim['evidence_ids'])
            used_citations.add(citation_id)
        if claim['verification_status'] == 'supported':
            supported += 1
            assert claim['evidence_ids'] and claim['citation_ids']
            for citation_id in claim['citation_ids']:
                citation = citations[citation_id]
                assert citation['identity_check'] == citation['location_check'] == 'passed'
                assert citation['numeric_check'] in ('passed', 'not_applicable') and citation['support_check'] == 'supported'
                assert claim['claim_text'] and claim['claim_text'] in citation['quote']
    assert used_citations == citations.keys()
    assert (supported == 0) == (run['answer_status'] == 'insufficient')
    if context is None or details is None:
        return {'scope': 'structural_only', 'availability': 'available', 'supported_claims': supported}
    for key in ('context_id', 'search_id', 'query_hash'):
        assert context['id' if key == 'context_id' else key] == run[key]
    assert context['snapshot_id'] == run['corpus_snapshot_id']
    # Public context candidates intentionally omit metadata revision IDs.
    # Require a separate reader's projection of the run's frozen corpus pins;
    # never infer a metadata identity from the citation being checked.
    closed(source_pins, ('run_id', 'corpus_snapshot_id', 'dense_snapshot_id', 'members'))
    assert source_pins['run_id'] == run['run_id']
    assert source_pins['corpus_snapshot_id'] == run['corpus_snapshot_id']
    identity(source_pins['dense_snapshot_id'])
    members = source_pins['members']
    assert isinstance(members, list) and len(members) <= 100
    for member in members:
        closed(member, ('document_id', 'version_id', 'metadata_revision_id', 'chunk_set_id'))
        for value in member.values(): identity(value)
    distinct([member['chunk_set_id'] for member in members], 100)
    pinned = {member['chunk_set_id']: member for member in members}
    candidates = {item['candidate']['chunk_id']: item['candidate'] for item in context['candidates']}
    for citation in citations.values():
        chunk_id = citation['chunk_id']
        assert chunk_id in context['context_chunk_ids'] and chunk_id in candidates and chunk_id in details
        candidate, detail = candidates[chunk_id], details[chunk_id]
        assert candidate['chunk_set_id'] in pinned
        member = pinned[candidate['chunk_set_id']]
        for field in ('document_id', 'version_id'):
            assert citation[field] == candidate[field] == member[field]
        assert citation['metadata_revision_id'] == member['metadata_revision_id']
        assert detail['chunk']['id'] == chunk_id and detail['chunk']['document_id'] == citation['document_id']
        assert detail['chunk']['document_version_id'] == citation['version_id']
        assert detail['chunk']['chunk_set_id'] == candidate['chunk_set_id']
        start, end = citation['source_start'], citation['source_end']
        number(start, integer=True); number(end, integer=True)
        assert end > start and len(citation['quote']) == end - start
        spans = [span for span in detail['source_excerpts'] if span['source_span_id'] == citation['source_span_id'] and span['source_start'] <= start < end <= span['source_end']]
        assert len(spans) == 1
        span = spans[0]
        assert span['context_text'][start-span['context_start']:end-span['context_start']] == citation['quote']
    return {'scope': 'source_bindings', 'availability': 'available', 'supported_claims': supported}


def verify_overlap(run, overlap, *, assessment=None):
    verify_run(run)
    closed(overlap, ('run_id', 'assessment_id', 'evidence_registry_snapshot_id', 'coverage', 'status', 'results', 'warnings'))
    for key in ('run_id', 'assessment_id', 'evidence_registry_snapshot_id'): assert overlap[key] == run[key]
    assert overlap['coverage'] in ('pending', 'not_assessable', 'bounded_subset', 'available', 'unavailable')
    assert overlap['status'] in ('pending', 'ready', 'stale', 'unavailable', 'truncated', 'not_assessed')
    warnings(overlap['warnings'])
    results = overlap['results']
    assert isinstance(results, list) and len(results) <= 3
    distinct([item['id'] for item in results], 3)
    distinct([item['template'] for item in results], 3, ids=False)
    codes = {warning['code'] for warning in overlap['warnings']}
    status, coverage = overlap['status'], overlap['coverage']
    assert (status, coverage) in {
        ('pending', 'pending'), ('not_assessed', 'not_assessable'),
        ('ready', 'available'), ('ready', 'bounded_subset'),
        ('stale', 'bounded_subset'), ('truncated', 'bounded_subset'),
        ('unavailable', 'unavailable'),
    }
    withdrawn = 'SOURCE_VERIFICATION_UNAVAILABLE' in codes
    if withdrawn:
        assert status == 'unavailable' and not results
    else:
        assert [item['id'] for item in results] == run['graph_result_ids']
    if status == 'unavailable': assert withdrawn or 'GRAPH_UNAVAILABLE' in codes
    if status in ('pending', 'not_assessed'): assert not results
    if status in ('ready', 'stale', 'truncated'): assert results
    if status == 'stale': assert 'GRAPH_STALE' in codes
    if status == 'truncated': assert 'GRAPH_TRUNCATED' in codes
    if coverage == 'bounded_subset': assert 'GRAPH_BOUNDED_SUBSET' in codes
    if coverage == 'available':
        assert not codes & {'GRAPH_BOUNDED_SUBSET', 'GRAPH_STALE', 'GRAPH_TRUNCATED', 'GRAPH_UNAVAILABLE'}
    if results:
        assert assessment is not None
        _assessment(run, assessment)
        assert [item['id'] for item in results] == run['graph_result_ids']
    for result in results:
        assert result['template'] in ('shared_resource', 'overlap', 'meta_membership')
        distinct(result['root_ids'], 2 if result['template'] == 'overlap' else 1)
        assert result['root_ids']
        _independent_module('m10_smoke').verify_graph(result, assessment)
        if result['state'] == 'unavailable': assert status == 'unavailable'
        if result['state'] == 'stale': assert status in ('stale', 'truncated', 'unavailable')
        if result['state'] == 'truncated' or result['truncated']: assert status in ('truncated', 'unavailable')
        if status == 'ready': assert result['state'] == 'ready' and not result['truncated']
    return {'scope': 'overlap_bindings', 'run_id': run['run_id']}


def verify_stage_order(events, *, cancel_after_seq=None):
    assert isinstance(events, list) and 0 < len(events) <= 500
    run_id = events[0]['run_id']; identity(run_id)
    completed, succeeded, started, terminal = set(), set(), set(), False
    skip_stages = {
        'EMPTY_SCOPE': set(STAGES[6:-1]),
        'NO_RETRIEVAL_RESULTS': set(STAGES[6:-1]),
        'NO_SELECTED_CONTEXT': set(STAGES[8:-1]),
        'NO_ACCEPTED_EVIDENCE': set(STAGES[10:-1]),
        'NO_SUPPORTED_CLAIMS': {'repair', 'recheck'},
        'GRAPH_NOT_ASSESSABLE': {'check_overlap'},
        'REPAIR_NOT_NEEDED': {'repair', 'recheck'},
        'REPAIR_BUDGET_UNAVAILABLE': {'repair', 'recheck'},
        'CANCEL_REQUESTED': set(STAGES),
    }
    cancelled, empty_branch, allowed_starts = False, False, set(STAGES)
    prerequisites = {'normalize_query': {'validate_scope'}, 'prepare_retrieval': {'normalize_query'},
                     'retrieve_dense': {'prepare_retrieval'}, 'retrieve_lexical': {'prepare_retrieval'},
                     'fuse': {'retrieve_dense', 'retrieve_lexical'}, 'rerank': {'fuse'},
                     'select_context': {'rerank'}, 'bind_draft': {'select_context'}, 'extract_evidence': {'bind_draft'},
                     'check_overlap': {'extract_evidence'}, 'reconcile_evidence': {'check_overlap'},
                     'draft_answer': {'reconcile_evidence'}, 'verify_citations': {'draft_answer'},
                     'repair': {'verify_citations'}, 'recheck': {'repair'}}
    previous_time = None
    for seq, event in enumerate(events, 1):
        closed(event, ('run_id', 'seq', 'type', 'occurred_at', 'status', 'stage', 'stage_status', 'code', 'summary', 'usage'))
        assert event['run_id'] == run_id and type(event['seq']) is int and event['seq'] == seq
        assert not terminal and event['status'] in STATUSES
        when = timestamp(event['occurred_at'])
        assert previous_time is None or when >= previous_time
        previous_time = when
        assert event['code'] is None or event['code'] in ERRORS | WARNINGS | SKIPS
        assert isinstance(event['summary'], str) and len(event['summary']) <= 300
        bounded_json(event, 4096)
        if event['usage'] is not None: usage(event['usage'])
        kind, stage = event['type'], event['stage']
        if kind in ('stage_started', 'stage_completed'):
            assert stage in STAGES
            if kind == 'stage_started':
                assert cancel_after_seq is None or seq <= cancel_after_seq or stage == 'finalize'
                assert stage in allowed_starts
                assert stage not in started and prerequisites.get(stage, set()) <= completed
                if stage in ('extract_evidence', 'draft_answer', 'verify_citations', 'repair', 'recheck'):
                    required = {'validate_scope', 'normalize_query', 'prepare_retrieval', 'retrieve_dense',
                                'retrieve_lexical', 'fuse', 'select_context', 'bind_draft'}
                    if stage != 'extract_evidence': required |= {'extract_evidence', 'reconcile_evidence'}
                    if stage in ('verify_citations', 'repair', 'recheck'): required.add('draft_answer')
                    if stage in ('repair', 'recheck'): required.add('verify_citations')
                    if stage == 'recheck': required.add('repair')
                    assert required <= succeeded
                assert event['stage_status'] == 'running'
                started.add(stage)
            else:
                assert stage not in completed and event['stage_status'] in ('succeeded', 'skipped')
                assert stage in started or event['stage_status'] == 'skipped'
                if event['stage_status'] == 'skipped':
                    reason = event['code']
                    assert reason in skip_stages and stage in skip_stages[reason]
                    if reason == 'CANCEL_REQUESTED':
                        cancelled = True
                        allowed_starts &= {'finalize'}
                    elif reason in ('EMPTY_SCOPE', 'NO_RETRIEVAL_RESULTS'):
                        empty_branch = True
                        # Selection may record an empty canonical context. No
                        # reranking, graph query or synthesis can restart.
                        allowed_starts &= {'select_context', 'finalize'}
                    elif reason in ('NO_SELECTED_CONTEXT', 'NO_ACCEPTED_EVIDENCE', 'NO_SUPPORTED_CLAIMS'):
                        empty_branch = True
                        allowed_starts &= {'finalize'}
                    elif reason in ('REPAIR_NOT_NEEDED', 'REPAIR_BUDGET_UNAVAILABLE'):
                        allowed_starts &= {'finalize'}
                else:
                    succeeded.add(stage)
                completed.add(stage)
        elif kind in ('completed', 'failed', 'cancelled'):
            assert stage is None and event['stage_status'] is None
            assert event['status'] in ({'completed', 'insufficient', 'degraded'} if kind == 'completed' else {kind})
            if cancelled: assert event['status'] in ('cancelled', 'failed')
            if empty_branch: assert event['status'] in ('insufficient', 'cancelled', 'failed')
            if kind == 'failed': assert event['code'] in ERRORS
            terminal = True
        else:
            assert kind in ('warning', 'budget_update')
    return {'scope': 'stage_order', 'run_id': run_id, 'events': len(events)}


def _audit(proof):
    closed(proof, ('run', 'checkpoint_id', 'checkpoint_state', 'stages', 'calls', 'budget', 'evidence_ids', 'citation_ids'))
    run = proof['run']; verify_run(run); identity(proof['checkpoint_id'])
    state = proof['checkpoint_state']
    allowed = set('schema_version run_id workspace_id input_ref profile_id configuration_hash corpus_snapshot_id registry_snapshot_id registry_revision scope_ref prepared_search_id dense_result_ref lexical_result_ref search_id rerank_response_ref context_id draft_id assessment_id extraction_ref draft_proposal_ref verification_ref graph_result_ids overlap_ref reconciliation_ref revision repair_count outcome_ref usage_ref'.split())
    assert isinstance(state, dict) and set(state) <= allowed and len(json.dumps(state).encode()) <= 32768
    for key, source in [('run_id', 'run_id'), ('configuration_hash', 'configuration_hash'), ('corpus_snapshot_id', 'corpus_snapshot_id'), ('registry_snapshot_id', 'evidence_registry_snapshot_id'), ('registry_revision', 'registry_revision')]:
        assert state[key] == run[source]
    assert state['schema_version'] == 'm11-state-v1' and state['profile_id'] == 'papers-m11-v1'
    for key, value in state.items():
        if key in ('revision', 'repair_count', 'registry_revision'): number(value, integer=True)
        elif key == 'graph_result_ids': distinct(value, 3)
        elif key not in ('schema_version', 'profile_id', 'configuration_hash'): identity(value)
    stages = {}
    for stage in proof['stages']:
        closed(stage, ('stage', 'revision', 'input_hash', 'output_ref', 'output_hash', 'canonical_refs'))
        assert stage['stage'] in STAGES
        number(stage['revision'], 2, integer=True); assert stage['revision'] >= 1
        key = (stage['stage'], stage['revision']); assert key not in stages
        stages[key] = stage
        fingerprint(stage['input_hash']); fingerprint(stage['output_hash']); identity(stage['output_ref'])
        ref = {'retrieve_dense': 'dense_result_ref', 'retrieve_lexical': 'lexical_result_ref'}.get(stage['stage'])
        if ref: assert state[ref] == stage['output_ref']
        if stage['stage'] == 'fuse':
            closed(stage['canonical_refs'], ('search_id',))
            identity(stage['canonical_refs']['search_id'])
            assert stage['canonical_refs']['search_id'] == state['search_id'] == run['search_id']
        else:
            closed(stage['canonical_refs'], ())
    calls = {}
    normalized_operations = set()
    counts = {'embedding_calls':0, 'rerank_calls':0, 'generation_calls':0, 'repair_count':0}
    settled_total = uncertain_total = reserved_calls = 0.0
    for call in proof['calls']:
        closed(call, ('operation', 'revision', 'request_hash', 'state', 'response_ref', 'response_hash', 'submission_count', 'reserved_usd', 'estimated_usd', 'uncertain_usd'))
        assert call['operation'] in ('embedding', 'query_embedding', 'dense_query', 'rerank', 'extract', 'draft', 'support', 'repair', 'recheck')
        number(call['revision'], 2, integer=True); assert call['revision'] >= 1
        normalized = 'embedding' if call['operation'] == 'query_embedding' else call['operation']
        expected_revision = 2 if normalized in ('repair', 'recheck') else 1
        assert call['revision'] == expected_revision and normalized not in normalized_operations
        normalized_operations.add(normalized)
        key = (call['operation'], call['revision']); assert key not in calls
        calls[key] = call
        assert type(call['submission_count']) is int and call['submission_count'] == 1
        fingerprint(call['request_hash'])
        assert call['state'] in ('received', 'submitted', 'unknown')
        for field in ('reserved_usd', 'estimated_usd', 'uncertain_usd'): number(call[field])
        cap = .0008 if normalized == 'embedding' else .002 if normalized == 'rerank' else 0 if normalized == 'dense_query' else .039
        assert call['estimated_usd'] <= cap + 1e-10
        if call['state'] in ('submitted', 'unknown'):
            assert math.isclose(call['reserved_usd'], cap, abs_tol=1e-10)
            assert math.isclose(call['uncertain_usd'], cap, abs_tol=1e-10)
            assert call['estimated_usd'] == 0
        elif call['state'] == 'received':
            if call['reserved_usd']:
                assert math.isclose(call['reserved_usd'], cap, abs_tol=1e-10) and call['estimated_usd'] == 0
                expected_uncertain = cap if run['status'] in TERMINAL else 0
                assert math.isclose(call['uncertain_usd'], expected_uncertain, abs_tol=1e-10)
            else:
                assert call['uncertain_usd'] == 0
        if normalized == 'embedding': counts['embedding_calls'] += 1
        if normalized == 'rerank': counts['rerank_calls'] += 1
        if normalized in ('extract', 'draft', 'support', 'repair', 'recheck'): counts['generation_calls'] += 1
        if normalized == 'repair': counts['repair_count'] += 1
        settled_total += call['estimated_usd']; uncertain_total += call['uncertain_usd']; reserved_calls += call['reserved_usd']
        if call['state'] == 'received':
            identity(call['response_ref']); fingerprint(call['response_hash'])
        else:
            assert call['response_ref'] is None and call['response_hash'] is None
            if call['state'] in ('submitted', 'unknown'):
                assert not run['resume_allowed'] and run['usage']['uncertain']
    budget = proof['budget']
    closed(budget, ('admission_day', 'envelope_id', 'admission_count', 'reserved_usd', 'settled_usd', 'uncertain_usd'))
    identity(budget['envelope_id'])
    assert type(budget['admission_count']) is int and budget['admission_count'] == 1
    assert re.fullmatch(r'\d{4}-\d{2}-\d{2}', budget['admission_day'])
    for field in ('reserved_usd', 'settled_usd', 'uncertain_usd'): number(budget[field])
    assert budget['reserved_usd'] + budget['settled_usd'] <= .25 + 1e-9
    assert all(count == run['usage'][field] for field, count in counts.items())
    assert math.isclose(settled_total, budget['settled_usd'], abs_tol=1e-10)
    assert math.isclose(uncertain_total, budget['uncertain_usd'], abs_tol=1e-10)
    assert reserved_calls <= budget['reserved_usd'] + 1e-10
    for field, budget_field in [('new_estimated_usd', 'settled_usd'), ('uncertain_usd', 'uncertain_usd'), ('reserved_usd', 'reserved_usd')]:
        assert math.isclose(run['usage'][field], budget[budget_field], abs_tol=1e-10)
    for field, cap in [('evidence_ids', 8), ('citation_ids', 24)]: distinct(proof[field], cap)
    return stages, calls


def verify_recovery(before, after):
    old_stages, old_calls = _audit(before)
    new_stages, new_calls = _audit(after)
    fields = ('run_id', 'execution_started_at', 'deadline_at', 'profile_id', 'configuration_hash', 'corpus_snapshot_id', 'evidence_registry_snapshot_id', 'registry_revision', 'query_hash', 'filter_hash')
    assert all(before['run'][field] == after['run'][field] for field in fields)
    assert after['run']['remaining_ms'] <= before['run']['remaining_ms']
    assert all(new_stages.get(key) == value for key, value in old_stages.items())
    assert all(new_calls.get(key) == value for key, value in old_calls.items())
    for field in ('admission_day', 'envelope_id', 'admission_count'):
        assert before['budget'][field] == after['budget'][field]
    assert after['budget']['uncertain_usd'] >= before['budget']['uncertain_usd']
    assert after['budget']['settled_usd'] >= before['budget']['settled_usd']
    for field in ('evidence_ids', 'citation_ids'): assert set(before[field]) <= set(after[field])
    return {'scope': 'recovery_audit', 'run_id': after['run']['run_id'], 'preserved_stages': len(old_stages), 'preserved_calls': len(old_calls)}


if __name__ == '__main__':
    raise SystemExit('M11 checker library only: the live acceptance runner is not implemented. No live check ran.')
