"""Pure M13 runner tests. Transport/source fixtures are synthetic, never live evidence."""
import importlib.util
import json
from pathlib import Path
from uuid import UUID

import pytest

ROOT = Path(__file__).resolve().parents[3]


def module():
    path = ROOT / 'scripts/m13_live.py'
    assert path.is_file(), 'M13 bounded runner is missing'
    spec = importlib.util.spec_from_file_location('m13_live_test', path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def uid(n):
    return str(UUID(int=n))


@pytest.mark.parametrize('method,path', [
    ('GET', 'https://example.com/api/runs'), ('GET', '//example.com/api/runs'),
    ('POST', '/api/briefs/' + uid(1) + '/reviews'), ('POST', '/api/runs/' + uid(1) + '/resume'),
    ('POST', '/api/corpus-snapshots/' + uid(1) + '/retry'), ('DELETE', '/api/runs/' + uid(1)),
    ('GET', '/api/hybrid/searches/' + uid(1) + '?extra=1'),
    ('LOCAL', '/worker/global'), ('GET', '/api/chunks/../../secret'),
])
def test_fixed_allowlist_excludes_attestation_retry_global_worker_and_arbitrary_routes(method, path):
    with pytest.raises(AssertionError):
        module().validate_route(method, path)


def test_intent_precedes_egress_and_uncertain_operation_never_retries(tmp_path):
    m = module(); output = tmp_path / 'private.json'
    report = m.new_report('a' * 64); seen = []
    class Ambiguous:
        def json(self, method, path, **kwargs):
            saved = json.loads(output.read_text())['operations']['D01_baseline_search']
            assert saved['phase'] == 'submitted'
            assert saved['key'] == kwargs['key'] and saved['body'] == kwargs['body']
            seen.append(saved['key'])
            raise TimeoutError('SYNTHETIC TRANSPORT AMBIGUITY')
    journal = m.Journal(Ambiguous(), output, report)
    body = {'question': 'SYNTHETIC TEST ONLY'}
    with pytest.raises(TimeoutError): journal.submit('D01_baseline_search', 'POST', '/api/hybrid/search', body)
    with pytest.raises(AssertionError): journal.submit('D01_baseline_search', 'POST', '/api/hybrid/search', body)
    assert len(seen) == 1
    assert output.stat().st_mode & 0o777 == 0o600
    with pytest.raises(AssertionError): m.confirmed_continuation(report, 'a' * 64)


def test_confirmed_receipt_reuse_has_no_egress_and_detects_body_change(tmp_path):
    m = module(); output = tmp_path / 'private.json'; report = m.new_report('a' * 64); seen = []
    class Success:
        def json(self, *args, **kwargs): seen.append(kwargs['key']); return {'synthetic': True}
    journal = m.Journal(Success(), output, report)
    assert journal.submit('D01_baseline_search', 'POST', '/api/hybrid/search', {}) == {'synthetic': True}
    assert journal.confirmed('D01_baseline_search', 'POST', '/api/hybrid/search', {}) == {'synthetic': True}
    assert len(seen) == 1
    with pytest.raises(AssertionError): journal.confirmed('D01_baseline_search', 'POST', '/api/hybrid/search', {'changed': True})
    m.confirmed_continuation(report, 'a' * 64)
    with pytest.raises(AssertionError): m.confirmed_continuation(report, 'b' * 64)


@pytest.mark.parametrize('status,headers,raw', [
    (302, {'Location': 'https://example.com'}, b'{}'),
    (200, {'Content-Encoding': 'gzip'}, b'{}'),
    (200, {'Content-Type': 'text/html'}, b'{}'),
    (200, {}, b'{"a":1,"a":2}'), (200, {}, b'{"n":NaN}'),
])
def test_transport_rejects_redirect_encoding_media_and_noncanonical_json(status, headers, raw):
    import httpx
    m = module()
    transport = httpx.MockTransport(lambda request: httpx.Response(status,
        headers={'Content-Type': 'application/json', **headers}, stream=httpx.ByteStream(raw)))
    with m.LocalHTTP(transport=transport) as http:
        with pytest.raises((AssertionError, m.HarnessFailure, ValueError)):
            http.json('GET', '/api/hybrid/searches/' + uid(1))


def test_cached_result_usage_is_not_new_usage_and_negative_delta_fails():
    m = module()
    search = {'cached': True, 'usage': {'estimated_embedding_usd': .001, 'reserved_embedding_usd': 0,
        'embedding_calls': 1, 'read_units': 2, 'write_units': 0}}
    context = {'cached': True, 'usage': {'estimated_rerank_usd': .002, 'reserved_rerank_usd': 0, 'rerank_calls': 1}}
    usage = m.retrieval_usage(search, context, 0.5, 0.5)
    assert usage['recorded_estimate_usd'] == .003
    assert usage['new_cost_usd'] == usage['embedding_calls'] == usage['rerank_calls'] == 0
    with pytest.raises(AssertionError): m.retrieval_usage(search, context, .5, .4)


def test_batch_limit_includes_next_operation_reservation_and_shared_daily_cap():
    m = module()
    assert m.check_budget(.1, 1.8, .25) == pytest.approx(1.7)
    for initial, current, reserve in [(.1, 2.0, .25), (4, 4.8, .25), (.2, .1, .01)]:
        with pytest.raises(AssertionError): m.check_budget(initial, current, reserve)


def test_original_artifact_reader_rejects_symlink_and_hash_substitution(tmp_path):
    from hashlib import sha256
    m = module(); raw = 'SYNTHETIC original α'.encode(); fingerprint = sha256(raw).hexdigest()
    (tmp_path / fingerprint[:2]).mkdir(); path = tmp_path / fingerprint[:2] / fingerprint
    path.write_bytes(raw)
    assert m.read_artifact(tmp_path, fingerprint) == raw
    path.write_bytes(b'SYNTHETIC corrupted')
    with pytest.raises(AssertionError): m.read_artifact(tmp_path, fingerprint)
    path.unlink(); path.symlink_to(tmp_path / 'missing')
    with pytest.raises(OSError): m.read_artifact(tmp_path, fingerprint)


def test_generation_order_keeps_all_development_repetitions_before_heldout():
    m = module()
    benchmark = {'questions': [{'question_id': qid, 'split': split} for qid, split in [('D11', 'dev'), ('H01', 'heldout'), ('D13', 'dev')]],
        'manifest': {'generation_cases': [{'case_id': qid + '-' + str(repeat), 'question_id': qid, 'repeat': repeat}
            for qid, repeat in [('D11', 1), ('H01', 1), ('D13', 1), ('D11', 2), ('D13', 2)]]}}
    assert [c['case_id'] for c in m.generation_order(benchmark)] == ['D11-1', 'D13-1', 'D11-2', 'D13-2', 'H01-1']


def test_machine_completed_source_supported_unrelated_answer_cannot_pass_no_answer():
    m = module()
    question = {'answerability': 'no_answer', 'forbidden_inferences': ['Do not assert treatment benefit.']}
    checks = m.initial_semantic_checks(question, citations_valid=True, source_scope_valid=True,
        empty_scope=False, generation_calls=3, answer_status='supported')
    assert checks['expected_behavior'] == 'unassessed'
    assert checks['review_status'] == 'unassessed' and checks['human_review_status'] == 'pending'
    assert checks['forbidden_inferences'][0]['status'] == 'unassessed'
    assert m.initial_semantic_checks(question, citations_valid=True, source_scope_valid=True,
        empty_scope=True, generation_calls=1, answer_status='supported')['expected_behavior'] == 'fail'


def retrieval_fixture():
    m = module(); text = 'SYNTHETIC SOURCE ONLY'; span = uid(10); chunk = uid(11)
    identity = {'document_id': uid(1), 'version_id': uid(2), 'metadata_revision_id': uid(3)}
    prepared = {'config_id': 'baseline', 'hybrid_snapshot_id': uid(4), 'hybrid_configuration_hash': 'a' * 64,
        'chunk_set_id': uid(5), 'chunks': [{'chunk_id': chunk, **identity, 'text': text,
            'text_sha256': m.sha256(text.encode()).hexdigest(), 'mappings': [{'source_span_id': span,
                'start': 0, 'end': len(text), 'chunk_start': 0, 'chunk_end': len(text)}]}]}
    filters = {'synthetic_filter': True}; parameters = {'synthetic_parameters': True}
    config = {'retrieval_parameters': parameters, 'context_config': {'synthetic_config': True}}
    question = {'text': 'SYNTHETIC QUESTION', 'filters': filters}
    candidate = {'chunk_id': chunk, 'document_id': uid(1), 'version_id': uid(2), 'chunk_set_id': uid(5), 'text': text, 'rank': 1}
    search = {'id': uid(6), 'snapshot_id': uid(4), 'configuration_hash': 'a' * 64,
        'query_hash': m.sha256(question['text'].encode()).hexdigest(), 'filters': filters, 'parameters': parameters,
        'scope_counts': {'eligible_chunks': 1}, 'branches': {name: {'hits': [{'chunk_id': chunk, 'rank': 1}]} for name in ['dense', 'lexical']}, 'results': [candidate]}
    context = {'search_id': uid(6), 'snapshot_id': uid(4), 'query_hash': search['query_hash'],
        'configuration_hash': m.digest(config['context_config']), 'mode': 'reranked',
        'candidates': [{'candidate': candidate, 'rerank_rank': 1, 'included': True}], 'context_chunk_ids': [chunk]}
    return m, question, config, prepared, search, context


def test_rank_projection_checks_every_source_candidate_and_never_counts_fallback_as_rerank():
    from copy import deepcopy
    m, question, config, prepared, search, context = retrieval_fixture()
    eligible = [c['chunk_id'] for c in prepared['chunks']]
    result = m.project_rankings(question, config, prepared, search, context, eligible)
    assert result['rankings']['rerank'][0]['chunk_id'] == uid(11)
    fallback = deepcopy(context); fallback['mode'] = 'fused_fallback'
    fallback['candidates'][0]['rerank_rank'] = None
    assert m.project_rankings(question, config, prepared, search, fallback, eligible)['rankings']['rerank'] is None
    for field, value in [('version_id', uid(80)), ('chunk_set_id', uid(81)), ('text', 'SYNTHETIC corrupted')]:
        bad = deepcopy(search); bad['results'][0][field] = value
        with pytest.raises(AssertionError): m.project_rankings(question, config, prepared, bad, context, eligible)
    with pytest.raises(AssertionError): m.project_rankings(question, config, prepared, search, context, [])


def test_branch_duplicate_wrong_rank_and_context_candidate_substitution_fail():
    from copy import deepcopy
    m, question, config, prepared, search, context = retrieval_fixture(); eligible = [uid(11)]
    bad = deepcopy(search); bad['branches']['dense']['hits'] *= 2
    with pytest.raises(AssertionError): m.project_rankings(question, config, prepared, bad, context, eligible)
    bad = deepcopy(search); bad['branches']['dense']['hits'][0]['rank'] = 2
    with pytest.raises(AssertionError): m.project_rankings(question, config, prepared, bad, context, eligible)
    bad = deepcopy(context); bad['candidates'][0]['candidate']['text'] = 'SYNTHETIC replaced'
    with pytest.raises(AssertionError): m.project_rankings(question, config, prepared, search, bad, eligible)


def test_query_hash_preserves_unicode_and_internal_whitespace_and_settled_reservations():
    from hashlib import sha256
    m = module()
    assert m.normalized_query_hash('  α  β\r\nγ\r  ') == sha256('α  β\nγ'.encode()).hexdigest()
    search = {'cached': False, 'usage': {'reserved_embedding_usd': .001, 'estimated_embedding_usd': .001, 'uncertain': False}}
    context = {'cached': False, 'usage': {'reserved_rerank_usd': .002, 'estimated_rerank_usd': .002, 'uncertain': False}}
    assert m.retrieval_usage(search, context, 0, .003)['uncertain_reserved_usd'] == 0


def test_private_source_proof_checks_original_parsed_ranges_and_current_metadata():
    from copy import deepcopy
    from hashlib import sha256
    m = module(); raw = 'SYNTHETIC α\n\nSYNTHETIC β'; h = lambda s: sha256(s.encode()).hexdigest()
    metadata = {'publication_year': 2021, 'source_type': 'primary_research'}
    public = {'document_id': uid(1), 'version_id': uid(2), 'metadata_revision_id': uid(3),
        'artifact_sha256': h('original'), 'parsed_artifact_sha256': h(raw),
        'metadata': {'publication_year': 2021, 'source_type': 'primary_research', 'coverage': 'full_text',
            'human_status': None, 'target_ids': None, 'phenotype_ids': None, 'ancestries': None},
        'spans': [{'source_span_id': uid(4), 'length': 11, 'sha256': h(raw[:11]), 'locator': 'Synthetic A'},
                  {'source_span_id': uid(5), 'length': 11, 'sha256': h(raw[13:]), 'locator': 'Synthetic B'}]}
    version = {'id': uid(2), 'document_id': uid(1), 'parsed_artifact_hash': h(raw), 'raw_text_hash': h(raw), 'access_level': 'full_text'}
    spans = [{'id': uid(4 + i), 'document_version_id': uid(2), 'parsed_artifact_hash': h(raw),
        'char_start': start, 'char_end': end, 'raw_text': raw[start:end]} for i, (start, end) in enumerate([(0, 11), (13, 24)])]
    result = m.prove_source(public, version, spans, metadata, raw)
    assert result['spans'][1]['text'] == 'SYNTHETIC β'
    bad = deepcopy(spans); bad[1]['char_start'] = 12
    with pytest.raises(AssertionError): m.prove_source(public, version, bad, metadata, raw)
    with pytest.raises(AssertionError): m.prove_source(public, version, spans, {**metadata, 'publication_year': 2022}, raw)


def frozen_fixture(tmp_path):
    spec = importlib.util.spec_from_file_location('m13_fixture_tools', Path(__file__).with_name('test_m13_evaluation.py'))
    fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
    path = fixture.write_fixture(tmp_path / 'evals')
    m = module(); core = m._module('m13_core_fixture', 'm13_evaluation.py')
    benchmark = core.load_benchmark(tmp_path / 'evals'); preparation = core.load_preparation(path, benchmark)
    return m, core, benchmark, preparation, path


def retrieval_adapter(m, benchmark, preparation, *, fail_context=False):
    prepared = preparation['configs'][0]; config = benchmark['configs'][0]; question = benchmark['questions'][0]
    chunk = prepared['chunks'][0]
    candidate = {'chunk_id': chunk['chunk_id'], 'document_id': chunk['document_id'], 'version_id': chunk['version_id'],
        'chunk_set_id': prepared['chunk_set_id'], 'text': chunk['text'], 'rank': 1}
    class SyntheticAdapter:
        calls = 0
        def budget(self): return {'total_usd': .1, 'active_reviews': 0, 'utc_day': '2026-11-04'}
        def json(self, method, path, **kwargs):
            self.calls += 1
            if path == '/api/hybrid/search':
                return {'id': uid(10), 'snapshot_id': prepared['hybrid_snapshot_id'], 'configuration_hash': prepared['hybrid_configuration_hash'],
                    'query_hash': m.normalized_query_hash(question['text']), 'filters': question['filters'], 'parameters': config['retrieval_parameters'],
                    'scope_counts': {'eligible_chunks': 1}, 'branches': {name: {'hits': [{'chunk_id': chunk['chunk_id'], 'rank': 1}]} for name in ['lexical', 'dense']},
                    'results': [candidate], 'created_at': '2026-11-04T10:00:00Z', 'cached': True, 'usage': {'estimated_embedding_usd': .001}}
            assert path == '/api/contexts'
            if fail_context: raise TimeoutError('SYNTHETIC CONTEXT AMBIGUITY')
            return {'id': uid(11), 'search_id': uid(10), 'snapshot_id': prepared['hybrid_snapshot_id'],
                'query_hash': m.normalized_query_hash(question['text']), 'configuration_hash': m.digest(config['context_config']),
                'mode': 'reranked', 'candidates': [{'candidate': candidate, 'rerank_rank': 1, 'included': True}],
                'context_chunk_ids': [chunk['chunk_id']], 'created_at': '2026-11-04T10:00:01Z', 'cached': True,
                'usage': {'estimated_rerank_usd': .002}}
    return SyntheticAdapter()


@pytest.mark.parametrize('fail_context', [False, True])
def test_retrieval_case_round_trips_core_contract_and_retains_incomplete_denominators(tmp_path, fail_context):
    m, core, benchmark, preparation, path = frozen_fixture(tmp_path)
    adapter = retrieval_adapter(m, benchmark, preparation, fail_context=fail_context)
    report = m.new_report(benchmark['freeze_sha256']); report.update(benchmark_path=str(tmp_path / 'evals'),
        evaluator_sha256=m.sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest(), preparation_sha256=preparation['sha256'])
    runner = m.Harness(adapter, tmp_path / 'report.json', report, benchmark, path); runner.preparation = preparation
    if fail_context:
        with pytest.raises(TimeoutError): runner.retrieval_case(benchmark['questions'][0], benchmark['configs'][0], preparation['configs'][0])
        assert report['rows'][0]['status'] == 'failed'
    else:
        runner.retrieval_case(benchmark['questions'][0], benchmark['configs'][0], preparation['configs'][0])
        assert report['rows'][0]['status'] == 'completed'
    result = core.score_results(benchmark, report['rows'], preparation)
    assert result['release_status'] == 'withheld_human_evaluation_pending'
    assert result['generation']['required'] == 32 and result['generation']['present'] == 0
    assert len(report['rows']) == 1 and adapter.calls == 2


def test_cli_requires_optin_before_any_adapter_is_constructed(tmp_path, monkeypatch):
    m = module(); seen = []
    monkeypatch.setattr(m, 'ActualLocal', lambda *a: seen.append(True))
    with pytest.raises(SystemExit): m.main(['--phase', 'prepare', '--output', str(tmp_path / 'report.json'), '--preparation', str(tmp_path / 'preparation.json')])
    assert not seen


def test_real_graph_comparison_rejects_another_questions_sidecar():
    m = module()
    row = {'question_id': 'D07', 'run_id': uid(1), 'draft_id': uid(2), 'context_id': uid(3),
        'assessment_id': uid(4), 'registry_snapshot_id': uid(5), 'registry_revision': 0}
    raw = {'run': {'run_id': uid(9)}}
    with pytest.raises(AssertionError): m.real_graph_comparison(row, raw)


def test_cli_existing_report_is_inspection_only_and_preserves_bytes(tmp_path, monkeypatch, capsys):
    m, core, benchmark, preparation, private_path = frozen_fixture(tmp_path)
    report_path = tmp_path / 'report.json'; report = m.new_report(benchmark['freeze_sha256'])
    report['status'] = 'failed'; m.save_private(report_path, report); original = report_path.read_bytes(); calls = []
    monkeypatch.setattr(m.m11, 'validate_output', lambda path: Path(path))
    monkeypatch.setattr(m, 'ActualLocal', lambda *args: calls.append('forbidden'))
    assert m.main(['--live', '--phase', 'prepare', '--benchmark', str(tmp_path / 'evals'),
        '--output', str(report_path), '--preparation', str(private_path)]) == 0
    assert json.loads(capsys.readouterr().out)['mode'] == 'inspection_only'
    assert report_path.read_bytes() == original and calls == []


def test_unknown_stream_size_is_bounded_and_fifo_report_never_waits(tmp_path):
    import httpx
    import os
    m = module(); reads = []
    class Oversize(httpx.SyncByteStream):
        def __iter__(self):
            reads.append('first'); yield b'x' * (m.MAXIMUM + 1)
            reads.append('forbidden'); yield b'{}'
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request: httpx.Response(200,
        headers={'Content-Type': 'application/json'}, stream=Oversize()))) as http:
        with pytest.raises(AssertionError): http.json('GET', '/api/chunks/' + uid(1))
    assert reads == ['first']
    path = tmp_path / 'fifo.json'; os.mkfifo(path)
    with pytest.raises(AssertionError): m.read_private(path)


def test_failed_generation_preserves_partial_observations_and_required_case(tmp_path, monkeypatch):
    m, core, benchmark, preparation, private_path = frozen_fixture(tmp_path)
    report = m.new_report(benchmark['freeze_sha256']); report['preparation_sha256'] = preparation['sha256']
    runner = m.Harness(None, tmp_path / 'report.json', report, benchmark, private_path)
    case = benchmark['manifest']['generation_cases'][0]
    def fail(*args):
        runner.observe_generation(case, 'run', {'run_id': uid(33), 'status': 'completed'})
        raise AssertionError('SYNTHETIC SAFETY VIOLATION; do not leak private details')
    monkeypatch.setattr(runner, '_generation_case', fail)
    with pytest.raises(AssertionError): runner.generation_case(case, benchmark['questions'][0], preparation['configs'][0])
    saved = json.loads((tmp_path / 'report.json').read_text())
    assert saved['incomplete_cases'][case['case_id']]['status'] == 'failed'
    assert saved['partial_generation'][case['case_id']]['run']['run_id'] == uid(33)
    scores = core.score_results(benchmark, saved['rows'], preparation)
    assert scores['generation']['required'] == 32 and scores['generation']['present'] == 0


def test_real_graph_checker_uses_actual_service_count_summary_shape():
    m = module(); fixture = json.loads((Path(__file__).parent / 'fixtures/m12-service-output.json').read_text())
    assert fixture['fixture_metadata']['synthetic'] is True
    facts = fixture['source_facts']; run = facts['run']
    row = {'question_id': 'D07', **{k: run[k] for k in ('run_id', 'draft_id', 'context_id', 'assessment_id', 'registry_revision')},
        'registry_snapshot_id': run['evidence_registry_snapshot_id']}
    raw = {'question_id': 'D07', 'run': run, 'evidence': facts['evidence'], 'overlap': facts['overlap'], 'search': None}
    result = m.real_graph_comparison(row, raw)
    assert result['independent_studies'] is result['unique_participants'] is None


@pytest.mark.parametrize('attack', ['outside_rerank', 'reversed', 'three_per_document'])
def test_context_selection_obeys_rerank_order_membership_and_document_cap(attack):
    from copy import deepcopy
    m, question, config, prepared, search, context = retrieval_fixture()
    original_chunk = prepared['chunks'][0]; original_candidate = search['results'][0]
    prepared['chunks'] = []; search['results'] = []; context['candidates'] = []
    for index in range(3):
        identity = uid(11 + index)
        prepared['chunks'].append({**deepcopy(original_chunk), 'chunk_id': identity})
        candidate = {**deepcopy(original_candidate), 'chunk_id': identity, 'rank': index + 1}
        search['results'].append(candidate)
        context['candidates'].append({'candidate': candidate, 'rerank_rank': index + 1, 'included': True})
    for name in ('dense', 'lexical'):
        search['branches'][name]['hits'] = [{'chunk_id': uid(11 + index), 'rank': index + 1} for index in range(3)]
    search['scope_counts']['eligible_chunks'] = 3
    context['context_chunk_ids'] = [uid(11 + index) for index in range(3)]
    if attack == 'outside_rerank':
        context['candidates'][2]['rerank_rank'] = None
        for row in context['candidates'][:2]: row['included'] = False
        context['context_chunk_ids'] = [uid(13)]
    elif attack == 'reversed':
        context['candidates'][2]['included'] = False
        context['context_chunk_ids'] = [uid(12), uid(11)]
    with pytest.raises(AssertionError):
        m.project_rankings(question, config, prepared, search, context, [uid(11 + index) for index in range(3)])


@pytest.mark.parametrize('field', ['search_id', 'search_cached', 'search_created_at', 'usage', 'timing_ms'])
def test_offline_replay_binds_metadata_cache_cost_and_timing_to_original_receipts(tmp_path, field):
    m, core, benchmark, preparation, path = frozen_fixture(tmp_path)
    report = m.new_report(benchmark['freeze_sha256']); report.update(benchmark_path=str(tmp_path / 'evals'),
        evaluator_sha256=m.sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest(), preparation_sha256=preparation['sha256'])
    runner = m.Harness(retrieval_adapter(m, benchmark, preparation), tmp_path / 'report.json', report, benchmark, path)
    runner.preparation = preparation
    runner.retrieval_case(benchmark['questions'][0], benchmark['configs'][0], preparation['configs'][0])
    m.replay(benchmark, preparation, report)
    row = report['rows'][0]
    if field == 'search_id': row[field] = uid(99)
    elif field == 'search_cached': row[field] = False
    elif field == 'search_created_at': row[field] = '2026-11-04T11:00:00Z'
    elif field == 'usage': row[field]['recorded_estimate_usd'] = .2
    else: row[field]['pipeline'] += 100
    with pytest.raises(AssertionError): m.replay(benchmark, preparation, report)


def test_workflow_cache_flags_come_from_own_stage_receipts_not_saved_get_flags():
    m = module(); run = {'search_id': uid(1), 'context_id': uid(2)}
    scope = {'cache_stages': {
        'prepare_retrieval': {'search_id': uid(1), 'cached': True}, 'fuse': {'search_id': uid(1), 'cached': True},
        'rerank': {'context_id': uid(2), 'cached': True}, 'select_context': {'context_id': uid(2), 'cached': True}}}
    assert m.generation_cache(scope, run) == {'retrieval_cached': True, 'context_cached': True}
    scope['cache_stages']['fuse']['cached'] = False
    with pytest.raises(AssertionError): m.generation_cache(scope, run)


def test_snapshot_timestamp_wire_equivalence_does_not_allow_other_field_changes():
    m = module(); frozen = {'created_at': '2026-11-01T03:57:56.781934+00:00', 'configuration_hash': 'a' * 64}
    public = {'created_at': '2026-11-01T03:57:56.781934Z', 'configuration_hash': 'a' * 64, 'status': 'ready'}
    m.verify_frozen_snapshot(frozen, public)
    with pytest.raises(AssertionError): m.verify_frozen_snapshot(frozen, {**public, 'created_at': '2026-11-01T03:57:57.781934Z'})
    with pytest.raises(AssertionError): m.verify_frozen_snapshot(frozen, {**public, 'configuration_hash': 'b' * 64})


@pytest.mark.parametrize('unresolved', [0, .002, None])
def test_paid_search_before_context_failure_keeps_known_cost_and_unknown_accounting(tmp_path, unresolved):
    m, core, benchmark, preparation, path = frozen_fixture(tmp_path)
    adapter = retrieval_adapter(m, benchmark, preparation, fail_context=True)
    original_json = adapter.json; calls = []
    def paid(*args, **kwargs):
        result = original_json(*args, **kwargs)
        result['cached'] = False
        result['usage'] = {'estimated_embedding_usd': .001, 'embedding_calls': 1, 'reserved_embedding_usd': .001, 'uncertain': False}
        return result
    def budget():
        calls.append(True)
        if len(calls) > 1 and unresolved is None: raise TimeoutError('SYNTHETIC READ ONLY ACCOUNTING UNAVAILABLE')
        return {'total_usd': .1 if len(calls) == 1 else .101 + unresolved, 'active_reviews': 0, 'utc_day': '2026-11-04'}
    adapter.json = paid; adapter.budget = budget
    report = m.new_report(benchmark['freeze_sha256']); report.update(benchmark_path=str(tmp_path / 'evals'),
        evaluator_sha256=m.sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest(), preparation_sha256=preparation['sha256'])
    runner = m.Harness(adapter, tmp_path / 'report.json', report, benchmark, path); runner.preparation = preparation
    with pytest.raises(TimeoutError): runner.retrieval_case(benchmark['questions'][0], benchmark['configs'][0], preparation['configs'][0])
    row = report['rows'][0]; raw = report['raw']['D01_baseline']
    assert row['status'] == 'failed' and row['search_id'] == uid(10) and row['context_id'] is None
    assert row['search_cached'] is False and row['timing_ms']['search'] is not None
    assert row['rankings']['dense'] and row['rankings']['rerank'] is None
    assert row['usage']['new_cost_usd'] == pytest.approx(.001) and row['usage']['embedding_calls'] == 1
    assert row['usage']['uncertain_reserved_usd'] == pytest.approx(unresolved or 0)
    assert raw['accounting']['status'] == ('observed_budget_delta' if unresolved is not None else 'unavailable_known_usage_lower_bound')
    m.replay(benchmark, preparation, report)
    row['usage']['new_cost_usd'] = 0
    with pytest.raises(AssertionError): m.replay(benchmark, preparation, report)


def test_unknown_rerank_reservation_is_not_double_counted_as_spent_cost():
    m = module()
    search = {'cached': True, 'usage': {'estimated_embedding_usd': .001}}
    context = {'cached': False, 'usage': {'estimated_rerank_usd': 0, 'reserved_rerank_usd': .002, 'uncertain': True, 'rerank_calls': 1}}
    usage = m.retrieval_usage(search, context, .1, .102)
    assert usage['new_cost_usd'] == 0 and usage['uncertain_reserved_usd'] == pytest.approx(.002)


def test_replay_rejects_rewritten_request_even_when_attacker_rehashes_it(tmp_path):
    m, core, benchmark, preparation, path = frozen_fixture(tmp_path)
    report = m.new_report(benchmark['freeze_sha256']); report.update(benchmark_path=str(tmp_path / 'evals'),
        evaluator_sha256=m.sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest(), preparation_sha256=preparation['sha256'])
    runner = m.Harness(retrieval_adapter(m, benchmark, preparation), tmp_path / 'report.json', report, benchmark, path)
    runner.preparation = preparation
    runner.retrieval_case(benchmark['questions'][0], benchmark['configs'][0], preparation['configs'][0])
    operation = report['operations']['D01_baseline_search']; operation['body']['question'] = 'DIFFERENT SYNTHETIC QUESTION'
    operation['request_hash'] = m.m12.request_hash(operation['method'], operation['path'], operation['body'])
    with pytest.raises(AssertionError): m.replay(benchmark, preparation, report)


def test_resuming_confirmed_partial_case_refreshes_budget_before_new_egress(tmp_path):
    m, core, benchmark, preparation, path = frozen_fixture(tmp_path)
    adapter = retrieval_adapter(m, benchmark, preparation)
    adapter.budget = lambda: {'total_usd': 2, 'active_reviews': 0, 'utc_day': '2026-11-04'}
    original = {'total_usd': .1, 'active_reviews': 0, 'utc_day': '2026-11-04'}
    report = m.new_report(benchmark['freeze_sha256']); report.update(benchmark_path=str(tmp_path / 'evals'),
        evaluator_sha256=m.sha256((ROOT / 'scripts/m13_evaluation.py').read_bytes()).hexdigest(),
        initial_budget=original, case_accounting={'D01_baseline': {'before': original}})
    runner = m.Harness(adapter, tmp_path / 'report.json', report, benchmark, path)
    with pytest.raises(AssertionError): runner.before_case('D01_baseline', .25)
    assert adapter.calls == 0 and report['case_accounting']['D01_baseline']['before'] == original


def test_generation_receipts_require_exact_admission_and_targeted_worker_binding(tmp_path):
    m = module(); report = m.new_report('a' * 64)
    class Synthetic:
        def json(self, *args, **kwargs): return {'run_id': uid(1), 'reused': False}
        def local(self, path, body): return {'run_id': uid(1), 'returncode': 0, 'targeted': True}
    journal = m.Journal(Synthetic(), tmp_path / 'report.json', report)
    body = {'question': 'SYNTHETIC ONLY'}
    journal.submit('generation_D01_1_admit', 'POST', '/api/runs', body)
    journal.submit('generation_D01_1_worker', 'LOCAL', '/workflow/run_once/' + uid(1), {})
    assert m.verify_operation(report, 'generation_D01_1_admit', 'POST', '/api/runs', body)['response']['run_id'] == uid(1)
    assert m.verify_operation(report, 'generation_D01_1_worker', 'LOCAL', '/workflow/run_once/' + uid(1), {})['response']['targeted']
    with pytest.raises(AssertionError): m.verify_operation(report, 'generation_D01_1_worker', 'LOCAL', '/workflow/run_once/' + uid(2), {})
    report['operations']['generation_D01_1_admit']['key'] = 'invalid-original-key'
    with pytest.raises(AssertionError): m.verify_operation(report, 'generation_D01_1_admit', 'POST', '/api/runs', body)


def test_unscored_partial_generation_exposes_known_usage_and_incomplete_total(tmp_path):
    from copy import deepcopy
    m, core, benchmark, preparation, path = frozen_fixture(tmp_path)
    fixture = json.loads((Path(__file__).parent / 'fixtures/m12-service-output.json').read_text())
    run = deepcopy(fixture['source_facts']['run']); m.checker.verify_run(run)
    report = m.new_report(benchmark['freeze_sha256']); report['preparation_sha256'] = preparation['sha256']
    report['incomplete_cases'] = {'D01-1': {'status': 'failed'}}
    report['partial_generation'] = {'D01-1': {'run': run}}
    class Synthetic:
        def json(self, *args, **kwargs): return {'run_id': run['run_id'], 'reused': False}
    question = benchmark['questions'][0]
    m.Journal(Synthetic(), tmp_path / 'report.json', report).submit('generation_D01_1_admit', 'POST', '/api/runs',
        {'question': question['text'], 'corpus_snapshot_id': preparation['configs'][0]['hybrid_snapshot_id'],
         'filters': question['filters'], 'include_open_targets': False, 'profile_id': 'papers-m11-v1'})
    scores = m.replay(benchmark, preparation, report)
    accounting = scores['execution_accounting']
    assert accounting['incomplete_generation_case_ids'] == ['D01-1']
    assert accounting['known_unscored_generation_usage'][0]['run_id'] == run['run_id']
    assert accounting['known_new_cost_lower_bound_usd'] == run['usage']['new_estimated_usd']
    assert accounting['unknown_cost_is_zero'] is False
    assert scores['cost']['scope'] == 'scored_rows_only_excludes_reported_incomplete_cases'


def test_chunk_request_uses_actual_browser_proxy_contract_and_full_returned_config(tmp_path):
    """Invoke the real web handler with a synthetic upstream; no live HTTP occurs."""
    import subprocess
    m, core, benchmark, preparation, path = frozen_fixture(tmp_path)
    config = benchmark['configs'][1]['chunk_config']
    body = m.chunk_build_body(config)
    assert body == {'version_id': m.VERSION_ID, 'config': {'max_tokens': 300, 'overlap_tokens': 50}}
    program = r'''
import {submitChunkBuild} from "./src/lib/ingestion-backend.ts";
let input = ""; for await (const part of process.stdin) input += part;
const {body, fullConfig, documentId, versionId} = JSON.parse(input);
const makeRequest = value => new Request(`http://127.0.0.1:3000/api/documents/${documentId}/chunk-sets`, {
  method:"POST", headers:{host:"127.0.0.1:3000",origin:"http://127.0.0.1:3000","content-type":"application/json"}, body:JSON.stringify(value)});
const chunkSet={id:documentId,workspace_id:documentId,document_id:documentId,document_version_id:versionId,
  parsed_artifact_hash:"a".repeat(64),config:fullConfig,config_hash:"b".repeat(64),parser_version:"synthetic-fixture-v1",
  created_at:"2026-11-04T12:00:00Z",chunk_count:1,total_text_tokens:5,total_embedding_input_tokens:15,
  total_overlap_tokens:0,exclusions:[],warnings:["Synthetic fixture only; not live evidence."],coverage:"full_text",indexing_status:"not_started"};
let forwarded=[];
const upstream=async(url, init)=>{forwarded.push({url:String(url),body:JSON.parse(String(init.body))});return Response.json({chunk_set:chunkSet,reused:false});};
const rejected=await submitChunkBuild(makeRequest({version_id:versionId,config:fullConfig}),documentId,upstream);
const before=forwarded.length;
const accepted=await submitChunkBuild(makeRequest(body),documentId,upstream);
console.log(JSON.stringify({rejected_status:rejected.status,rejected_body:await rejected.json(),forwarded_before_corrected:before,
  accepted_status:accepted.status,accepted_body:await accepted.json(),forwarded}));
'''
    result = subprocess.run(['node', '--experimental-strip-types', '--input-type=module', '-e', program],
        cwd=ROOT / 'apps/web', input=json.dumps({'body': body, 'fullConfig': config, 'documentId': m.SOURCE_ID, 'versionId': m.VERSION_ID}),
        text=True, capture_output=True, timeout=10, check=False)
    assert result.returncode == 0 and len(result.stdout) < 20000
    actual = json.loads(result.stdout)
    assert actual['rejected_status'] == 400 and actual['rejected_body']['code'] == 'INVALID_REQUEST'
    assert actual['forwarded_before_corrected'] == 0 and len(actual['forwarded']) == 1
    assert actual['forwarded'][0]['body'] == body and actual['accepted_status'] == 200
    assert actual['accepted_body']['chunk_set']['config'] == config


def test_non_success_http_failure_receipt_is_durable_without_resolving_intent(tmp_path):
    import httpx
    m = module(); report = m.new_report('a' * 64); path = tmp_path / 'report.json'
    raw = b'{"code":"INVALID_REQUEST","message":"PRIVATE BODY MUST NOT BE LOGGED"}'
    with m.LocalHTTP(transport=httpx.MockTransport(lambda request: httpx.Response(400,
            headers={'Content-Type': 'application/json'}, stream=httpx.ByteStream(raw)))) as adapter:
        with pytest.raises(m.HTTPFailure): m.Journal(adapter, path, report).submit('prepare_chunks', 'POST',
            '/api/documents/' + m.SOURCE_ID + '/chunk-sets', {'version_id': m.VERSION_ID, 'config': {'max_tokens': 300, 'overlap_tokens': 50}})
    saved = json.loads(path.read_text()); operation = saved['operations']['prepare_chunks']
    assert operation['phase'] == 'submitted' and 'response' not in operation
    assert operation['http_failure'] == {'status_code': 400, 'error_code': 'INVALID_REQUEST',
        'response_sha256': m.sha256(raw).hexdigest(), 'response_bytes': len(raw)}
    assert 'PRIVATE BODY' not in path.read_text()
    with pytest.raises(AssertionError): m.confirmed_continuation(saved, 'a' * 64)


def test_malformed_deep_error_json_keeps_bounded_status_and_hash_only():
    m = module(); raw = b'[' * 5000 + b']' * 5000
    error = m.HTTPFailure(503, raw)
    assert error.diagnostic == {'status_code': 503, 'error_code': None,
        'response_sha256': m.sha256(raw).hexdigest(), 'response_bytes': len(raw)}


def failed_checkpoint_fixture():
    """Synthetic canonical H08-shaped failure; never actual provider/source data."""
    from copy import deepcopy
    from test_m11_smoke import recovery_sample, run_sample
    m = module(); audit = deepcopy(recovery_sample()[0]); run = run_sample('failed', 'pending')
    run['error'] = {'code': 'VERIFICATION_FAILED', 'retryable': False}
    run['progress']['completed_stages'] = run['progress']['completed_stages'][:13]
    run['progress']['last_event_seq'] = 28
    run['usage'].update(embedding_calls=0, rerank_calls=0, new_estimated_usd=.006, reused_estimated_usd=.002)
    audit['run'] = run; audit['checkpoint_state']['revision'] = 1
    audit['stages'].append({'stage': 'draft_answer', 'revision': 1, 'input_hash': 'e' * 64,
        'output_ref': uid(48), 'output_hash': 'f' * 64, 'canonical_refs': {}})
    audit['calls'] = [{'operation': op, 'revision': 1, 'request_hash': 'a' * 64, 'state': 'received',
        'response_ref': uid(50+i), 'response_hash': 'b' * 64, 'submission_count': 1,
        'reserved_usd': 0, 'estimated_usd': .002, 'uncertain_usd': 0} for i, op in enumerate(('extract', 'draft', 'support'))]
    audit['budget'].update(envelope_id=run['run_id'], reserved_usd=0, settled_usd=.006)
    canonical = {'id': run['run_id'], 'workspace_id': audit['checkpoint_state']['workspace_id'],
        'status': 'failed', 'answer_status': 'pending', 'error_code': 'VERIFICATION_FAILED'}
    events = [{'run_id': run['run_id'], 'workspace_id': canonical['workspace_id'],
        'sequence': seq, 'type': kind, 'status': status, 'stage': stage, 'stage_status': stage_status,
        'code': code, 'event_key': event_key, 'occurred_at': when}
        for seq,kind,status,stage,stage_status,code,event_key,when in [
            (27,'stage_started','running','verify_citations','running',None,'stage_started:verify_citations:1','2026-11-03T10:00:10Z'),
            (28,'failed','failed',None,None,'VERIFICATION_FAILED','failed:terminal:1','2026-11-03T10:00:11Z')]]
    failure = {'canonical_run': canonical, 'events': events,
        'owned_draft': {'id': run['draft_id'], 'status': 'failed', 'answer_status': 'insufficient',
            'claim_ids': [], 'evidence_ids': [], 'citation_ids': []},
        'pending_writes': [[uid(70), '__error__', "ReviewError('VERIFICATION_FAILED')"]],
        'branch': 'verify_citations'}
    channels = {**audit['checkpoint_state'], 'branch:to:verify_citations': None,
        'join:retrieve_dense+retrieve_lexical:fuse': set()}
    m.checker._audit(audit)
    return m, audit, failure, channels


def test_terminal_verification_failure_preserves_exact_checkpoint_error_without_relaxing_m11():
    m, audit, failure, channels = failed_checkpoint_fixture()
    with pytest.raises(AssertionError):
        m.m11.project_checkpoint(channels, run=audit['run'], pending_writes=failure['pending_writes'])
    state = m.project_failed_checkpoint(channels, audit=audit, failure=failure)
    assert state == audit['checkpoint_state']
    audit['checkpoint_failure'] = failure
    m.verify_generation_audit(audit)
    assert audit['checkpoint_failure']['pending_writes'][0][2] == "ReviewError('VERIFICATION_FAILED')"
    assert audit['run']['status'] == 'failed' and audit['evidence_ids'] == audit['citation_ids'] == []


@pytest.mark.parametrize('attack', ['error_string', 'unknown_channel', 'task_id', 'extra_write', 'canonical_status',
    'canonical_run', 'canonical_workspace', 'event_run', 'event_workspace', 'event_code', 'event_gap',
    'event_stage', 'event_key', 'missing_branch', 'completed_verify', 'unsettled_support', 'published_citation', 'state_pin'])
def test_failed_checkpoint_proof_rejects_mismatched_or_unknown_failure(attack):
    m, audit, failure, channels = failed_checkpoint_fixture()
    if attack == 'error_string': failure['pending_writes'][0][2] = "ReviewError('OTHER_FAILURE')"
    if attack == 'unknown_channel': failure['pending_writes'][0][1] = '__unknown__'
    if attack == 'task_id': failure['pending_writes'][0][0] = 'not-a-uuid'
    if attack == 'extra_write': failure['pending_writes'].append([uid(71), 'branch:to:verify_citations', None])
    if attack == 'canonical_status': failure['canonical_run']['status'] = 'completed'
    if attack == 'canonical_run': failure['canonical_run']['id'] = uid(99)
    if attack == 'canonical_workspace': failure['canonical_run']['workspace_id'] = uid(99)
    if attack == 'event_run': failure['events'][1]['run_id'] = uid(99)
    if attack == 'event_workspace': failure['events'][1]['workspace_id'] = uid(99)
    if attack == 'event_code': failure['events'][1]['code'] = 'PROVIDER_UNAVAILABLE'
    if attack == 'event_gap': failure['events'][0]['sequence'] -= 1
    if attack == 'event_stage': failure['events'][0]['stage'] = 'extract_evidence'
    if attack == 'event_key': failure['events'][0]['event_key'] = 'stage_started:verify_citations:2'
    if attack == 'missing_branch': channels.pop('branch:to:verify_citations')
    if attack == 'completed_verify': audit['stages'][-1]['stage'] = 'verify_citations'
    if attack == 'unsettled_support': audit['calls'][-1]['reserved_usd'] = .039
    if attack == 'published_citation': audit['citation_ids'].append(uid(75))
    if attack == 'state_pin': channels['run_id'] = uid(99)
    with pytest.raises(AssertionError): m.project_failed_checkpoint(channels, audit=audit, failure=failure)


def test_failed_audit_replay_cannot_omit_or_change_known_error_proof():
    m, audit, failure, channels = failed_checkpoint_fixture()
    with pytest.raises(AssertionError): m.verify_generation_audit(audit)
    audit['checkpoint_failure'] = failure
    m.verify_generation_audit(audit)
    failure['events'][-1]['sequence'] -= 1
    with pytest.raises(AssertionError): m.verify_generation_audit(audit)


def synthetic_failed_capture_adapter(monkeypatch):
    from copy import deepcopy
    from types import SimpleNamespace
    from contextlib import contextmanager
    import langgraph.checkpoint.postgres
    m, audit, failure, channels = failed_checkpoint_fixture(); run = audit['run']
    row = {**failure['canonical_run'], 'corpus_snapshot_id': run['corpus_snapshot_id'],
        'registry_snapshot_id': run['evidence_registry_snapshot_id'], 'registry_revision': run['registry_revision'],
        **{k: run[k] for k in ('configuration_hash', 'query_hash', 'filter_hash')}}
    stages = []
    for stage in audit['stages']:
        payload = {'search_id': run['search_id']} if stage['stage'] == 'fuse' else {'synthetic': True}
        stages.append({k: v for k, v in stage.items() if k != 'canonical_refs'} | {
            'payload': payload, 'output_hash': m.sha256(json.dumps(payload,sort_keys=True,separators=(',', ':')).encode()).hexdigest()})
    journal = [{'operation': op, 'revision': 1, 'request_hash': 'a'*64, 'state': 'received',
        'response_hash': m.digest({'response': {'synthetic': True}, 'usage': {}}),
        'response': {'synthetic': True}, 'usage': {}} for op in ('extract', 'draft', 'support')]
    budgets = [{'operation': op, 'revision': 1, 'admission_day': '2026-11-03', 'reserved_usd': .039,
        'actual_usd': .002} for op in ('extract', 'draft', 'support')]
    drafts = [{'id': run['draft_id'], 'status': 'failed', 'result': {'status': 'failed',
        'answer_status': 'insufficient', 'claims': [], 'citations': [], 'evidence': []}}]
    queries = []
    class Connection:
        def execute(self, sql, params=None):
            queries.append(sql)
            assert sql.startswith(('SELECT', 'SET TRANSACTION'))
            if sql.startswith('SET TRANSACTION'): return None
            assert params == (row['workspace_id'], run['run_id'])
            value = next(value for name,value in [
                ('review_stage_results',stages), ('review_call_journal',journal), ('review_call_budgets',budgets),
                ('review_budget_envelopes',{'admission_day': '2026-11-03','remaining_usd':0}),
                ('evidence_drafts',drafts), ('review_events',list(reversed(failure['events']))), ('review_runs',row)] if 'FROM '+name+' ' in sql)
            return SimpleNamespace(fetchone=lambda:deepcopy(value),fetchall=lambda:deepcopy(value))
    for event in failure['events']:
        event['occurred_at']=event['occurred_at'].replace('T10:', 'T05:').replace('Z','-05:00')
    connection = Connection()
    @contextmanager
    def connect(): yield connection
    class Saver:
        def __init__(self, c): assert c is connection
        def get_tuple(self, config):
            assert config == {'configurable': {'thread_id': run['run_id']}}
            return SimpleNamespace(config=config, checkpoint={'id':audit['checkpoint_id'],'channel_values':channels},
                pending_writes=failure['pending_writes'])
    monkeypatch.setattr(langgraph.checkpoint.postgres, 'PostgresSaver', Saver)
    adapter = object.__new__(m.ActualLocal); adapter.settings = SimpleNamespace(workspace_id=row['workspace_id'])
    adapter.connection = connect; adapter.get_run = lambda identity: deepcopy(run)
    return m, adapter, queries


def test_actual_capture_contract_records_failed_canonical_checkpoint_using_read_only_scoped_queries(monkeypatch):
    m, adapter, queries = synthetic_failed_capture_adapter(monkeypatch)
    audit = adapter.capture(uid(1), require_checkpoint=False)
    m.verify_generation_audit(audit)
    assert audit['run']['status'] == 'failed'
    assert audit['checkpoint_failure']['pending_writes'] == [[uid(70),'__error__',"ReviewError('VERIFICATION_FAILED')"]]
    assert audit['budget']['settled_usd'] == .006 and audit['budget']['uncertain_usd'] == 0
    assert any('FROM review_events ' in sql for sql in queries)


def test_confirmed_failed_generation_records_once_without_new_admission_worker_or_provider_and_replays(tmp_path):
    from copy import deepcopy
    m, core, benchmark, preparation, private_path = frozen_fixture(tmp_path)
    _, audit, failure, _ = failed_checkpoint_fixture()
    question = benchmark['questions'][0]; case = benchmark['manifest']['generation_cases'][0]
    prepared = preparation['configs'][0]; run = audit['run']
    prepared.update(hybrid_snapshot_id=uid(2), dense_snapshot_id=uid(80), chunk_set_id=uid(81))
    private_path.write_text(json.dumps({k:v for k,v in preparation.items() if k!='sha256'}))
    preparation=core.load_preparation(private_path,benchmark); prepared=preparation['configs'][0]
    search_adapter = retrieval_adapter(m, benchmark, preparation)
    search = search_adapter.json('POST','/api/hybrid/search'); context = search_adapter.json('POST','/api/contexts')
    run.update(corpus_snapshot_id=prepared['hybrid_snapshot_id'], configuration_hash=benchmark['configs'][0]['workflow_profile_sha256'],
        query_hash=m.normalized_query_hash(question['text']), search_id=search['id'], context_id=context['id'])
    audit['checkpoint_state'].update(corpus_snapshot_id=run['corpus_snapshot_id'], configuration_hash=run['configuration_hash'], search_id=search['id'])
    next(s for s in audit['stages'] if s['stage']=='fuse')['canonical_refs']['search_id'] = search['id']
    audit['checkpoint_failure'] = failure
    inputs = {'question': question['text'], 'normalized_question': question['text'],
        'filters': question['filters'], 'corpus_snapshot_id': run['corpus_snapshot_id']}
    scope = {'input': inputs, 'scope': {'eligible_chunk_ids': [c['chunk_id'] for c in core.eligible_chunks(benchmark, preparation, 'baseline', question['filters'])]},
        'cache_stages': {name: {field: run[field], 'cached': True} for names,field in [
            (('prepare_retrieval','fuse'),'search_id'), (('rerank','select_context'),'context_id')] for name in names}}
    evidence = {'run_id':run['run_id'],'status':'failed','answer_status':'pending','input':inputs,
        'draft':None,'assessment':None,'availability':'unavailable','unavailable_reason':'VERIFICATION_FAILED'}
    overlap = {'run_id':run['run_id'],'assessment_id':run['assessment_id'],
        'evidence_registry_snapshot_id':run['evidence_registry_snapshot_id'],'results':[],
        'status':'not_assessed','coverage':'not_assessable','warnings':[]}
    pins = {'run_id':run['run_id'],'corpus_snapshot_id':run['corpus_snapshot_id'],'dense_snapshot_id':prepared['dense_snapshot_id'],
        'members':[{'document_id':m.SOURCE_ID,'version_id':m.VERSION_ID,'metadata_revision_id':m.METADATA_ID,'chunk_set_id':prepared['chunk_set_id']}]}
    class ReadOnly:
        requests = []
        def budget(self): return {'total_usd':.106,'active_reviews':0,'utc_day':'2026-11-04'}
        def get_run(self, identity): assert identity==run['run_id']; return deepcopy(run)
        def run_scope(self, identity): assert identity==run['run_id']; return deepcopy(scope)
        def capture(self, identity, **kwargs): assert identity==run['run_id']; return deepcopy(audit)
        def source_pins(self, identity): assert identity==run['run_id']; return deepcopy(pins)
        def local(self,*args): pytest.fail('Confirmed failed workflow must never run worker again')
        def json(self, method, path, **kwargs):
            assert method == 'GET', 'Confirmed admission must not be submitted again'
            self.requests.append(path)
            if path.endswith('/evidence'): return deepcopy(evidence)
            if path.endswith('/overlap'): return deepcopy(overlap)
            if path.startswith('/api/hybrid/searches/'): return deepcopy(search)
            if path.startswith('/api/contexts/'): return deepcopy(context)
            assert path.startswith('/api/chunks/'); return {'synthetic_detail':True}
    report = m.new_report(benchmark['freeze_sha256']); report['preparation_sha256']=preparation['sha256']
    report.update(benchmark_path=str(tmp_path/'evals'), evaluator_sha256=m.sha256((ROOT/'scripts/m13_evaluation.py').read_bytes()).hexdigest())
    label = 'generation_'+case['case_id'].replace('-','_'); output=tmp_path/'report.json'
    class OriginalReceipt:
        def json(self,*args,**kwargs): return {'run_id':run['run_id'],'reused':False}
        def local(self,*args): return {'run_id':run['run_id'],'returncode':0,'targeted':True}
    original = m.Journal(OriginalReceipt(),output,report)
    original.submit(label+'_admit','POST','/api/runs',{'question':question['text'],'corpus_snapshot_id':run['corpus_snapshot_id'],
        'filters':question['filters'],'include_open_targets':False,'profile_id':'papers-m11-v1'})
    original.submit(label+'_worker','LOCAL','/workflow/run_once/'+run['run_id'],{})
    before={'total_usd':.1,'active_reviews':0,'utc_day':'2026-11-04'}
    report.update(initial_budget=before,case_accounting={label:{'before':before}},
        incomplete_cases={case['case_id']:{'status':'failed','failure_type':'AssertionError'}},
        partial_generation={case['case_id']:{'run':deepcopy(run)}})
    original_operations = deepcopy(report['operations'])
    m.confirmed_continuation(report,benchmark['freeze_sha256'])
    runner=m.Harness(ReadOnly(),output,report,benchmark,private_path);runner.preparation=preparation
    runner.generation_case(case,question,prepared)
    assert report['operations']==original_operations and len(report['rows'])==1
    row=report['rows'][0]
    assert row['status']==row['run_status']=='failed' and row['error_code']=='VERIFICATION_FAILED'
    assert row['answer_status'] is row['answer_text'] is None and row['generation_calls']==3
    assert row['usage']['new_cost_usd']==.006 and row['usage']['uncertain_reserved_usd']==0
    assert report['partial_generation']==report['incomplete_cases']=={}
    scores=m.replay(benchmark,preparation,report)
    assert scores['generation']['required']==32 and scores['generation']['present']==1
    assert scores['cost']['new_cost_usd']==.006
    raw=report['raw'][label]; raw['audit']['checkpoint_failure']['events'][-1]['code']='PROVIDER_UNAVAILABLE'
    row['raw_sha256']=m.digest(raw)
    with pytest.raises(AssertionError): m.replay(benchmark,preparation,report)


def test_failed_audit_requires_checkpoint_and_empty_owned_failed_draft():
    from copy import deepcopy
    m, audit, failure, channels = failed_checkpoint_fixture()
    audit['checkpoint_failure']=failure
    bad=deepcopy(audit); bad['checkpoint_id']=None
    with pytest.raises(AssertionError): m.verify_generation_audit(bad)
    bad=deepcopy(audit); bad['checkpoint_failure']['owned_draft']['claim_ids']=[uid(99)]
    with pytest.raises(AssertionError): m.verify_generation_audit(bad)


@pytest.mark.parametrize('field,value',[('availability','pending'),('draft',{}),('assessment',{}),('unavailable_reason','PROVIDER_UNAVAILABLE')])
def test_failed_evidence_requires_actual_terminal_unavailability_reason(field,value):
    m,audit,failure,channels=failed_checkpoint_fixture()
    evidence={'availability':'unavailable','draft':None,'assessment':None,'unavailable_reason':'VERIFICATION_FAILED'}
    m.verify_failed_evidence(audit['run'],evidence)
    evidence[field]=value
    with pytest.raises(AssertionError):m.verify_failed_evidence(audit['run'],evidence)


@pytest.mark.parametrize('attack',['run_id','corpus_snapshot_id','dense_snapshot_id','document_id','version_id','metadata_revision_id','chunk_set_id'])
def test_failed_generation_source_pins_remain_bound_even_when_evidence_is_unavailable(attack):
    m,audit,failure,channels=failed_checkpoint_fixture();run=audit['run']
    prepared={'hybrid_snapshot_id':run['corpus_snapshot_id'],'dense_snapshot_id':uid(80),'chunk_set_id':uid(81)}
    pins={'run_id':run['run_id'],'corpus_snapshot_id':run['corpus_snapshot_id'],'dense_snapshot_id':uid(80),
        'members':[{'document_id':m.SOURCE_ID,'version_id':m.VERSION_ID,'metadata_revision_id':m.METADATA_ID,'chunk_set_id':uid(81)}]}
    m.verify_generation_pins(run,pins,prepared)
    if attack in pins:pins[attack]=uid(99)
    else:pins['members'][0][attack]=uid(99)
    with pytest.raises(AssertionError):m.verify_generation_pins(run,pins,prepared)


@pytest.mark.parametrize('attack',['real_counts','synthetic_unknown','complete_missing'])
def test_replay_rejects_unverified_graph_claims_and_incomplete_graph_completion(tmp_path,attack):
    m,core,benchmark,preparation,path=frozen_fixture(tmp_path)
    report=m.new_report(benchmark['freeze_sha256']);report['preparation_sha256']=preparation['sha256']
    if attack=='real_counts':report['real_graph_comparisons']=[{'independent_studies':999,'unique_participants':999999,'measured_semantic_benefit':True}]
    if attack=='synthetic_unknown':report['synthetic_graph']={'wrong':{'safe_to_sum':True,'result':{'state':'ready'}}}
    if attack=='complete_missing':report['phases']=['prepare','retrieval','generation','graph']
    with pytest.raises((AssertionError,KeyError)):m.replay(benchmark,preparation,report)


def test_graph_fixture_assessments_are_distinct_from_pinned_historical_results():
    m=module()
    expected=[('5841bd29-b6ae-43a3-8d7c-22a547629801','ae9f08ad-ebb5-4eee-aa81-fde96750a1cd'),
        ('26f9d397-68fe-428f-a81c-e5e260c6d437','96eba31c-20d9-4f88-8aaa-d309b3983520'),
        ('dde8b16a-5888-4108-a0d8-0de093178d00','cf2f6c69-7e5d-49bc-95e8-8b36de194e77'),
        ('0a3af82e-5e4d-47d6-b47e-6d70cfcb233c','75b6a9f3-a4b3-4386-b262-45a508b9c07b')]
    assert [(s['assessment_id'],s['historical_result_id']) for s in m.SYNTHETIC_GRAPH_CASES]==expected


def synthetic_graph_replay_fixture(tmp_path,monkeypatch):
    from copy import deepcopy
    from test_m10_smoke import sample
    m,core,benchmark,preparation,path=frozen_fixture(tmp_path)
    result,assessment=sample();result['max_nodes']=100;result['created_at']='2026-11-04T10:00:00Z'
    spec={'name':'subset_overlap','assessment_id':assessment['id'],'historical_result_id':result['id'],
        'template':result['template'],'root_ids':result['root_ids'],'historical_sha256':m.digest(result)}
    monkeypatch.setattr(m,'SYNTHETIC_GRAPH_CASES',(spec,))
    status={'assessment_id':assessment['id'],'dataset':{'id':assessment['dataset_id'],'kind':'illustrative','label':'Synthetic test only'},
        'evidence_registry_snapshot_id':assessment['evidence_registry_snapshot_id'],'registry_revision':assessment['registry_revision'],
        'current_registry_revision':assessment['registry_revision'],'projection_revision':assessment['registry_revision'],
        'state':'ready','reason':None,'event':None,'warnings':[],
        'roots':{'shared_resource':[],'overlap':[{'id':i,'label':'Synthetic test only'} for i in spec['root_ids']],'meta_membership':[]},
        'saved_results':[{'id':result['id'],'template':result['template'],'root_ids':result['root_ids'],'created_at':result['created_at']}]}
    preflight={'current_status':status,'assessment':assessment,'historical_result':result}
    returned=deepcopy(result);returned['id']=uid(999);returned['created_at']='2026-11-04T10:01:00Z'
    report=m.new_report(benchmark['freeze_sha256']);report['preparation_sha256']=preparation['sha256']
    report['synthetic_graph_preflight']={'subset_overlap':preflight}
    class Synthetic:
        def json(self,*args,**kwargs):return deepcopy(returned)
    m.Journal(Synthetic(),tmp_path/'graph.json',report).submit('synthetic_graph_subset_overlap','POST','/api/graph/query',
        {'assessment_id':spec['assessment_id'],'template':spec['template'],'root_ids':spec['root_ids'],'max_nodes':100})
    return m,benchmark,preparation,report,spec,preflight,returned


@pytest.mark.parametrize('attack',['safe_sum','study_count','semantic_benefit','assertion_id','historical_id','historical_hash',
    'assessment_id','status_dataset','status_roots','request_body','response','readback','result_template','missing_edge'])
def test_graph_replay_binds_historical_current_result_derivations_and_exact_receipt(tmp_path,monkeypatch,attack):
    from copy import deepcopy
    m,benchmark,preparation,report,spec,preflight,result=synthetic_graph_replay_fixture(tmp_path,monkeypatch)
    diagnostic=m.synthetic_graph_diagnostic(spec,preflight,result,deepcopy(result))
    report['synthetic_graph']={spec['name']:diagnostic}
    m.replay(benchmark,preparation,report)
    if attack=='safe_sum':diagnostic['safe_to_sum']=True
    if attack=='study_count':diagnostic['independent_studies']=999
    if attack=='semantic_benefit':diagnostic['measured_semantic_benefit']=True
    if attack=='assertion_id':diagnostic['source_assertion_ids']=[uid(333)]
    if attack=='historical_id':preflight['historical_result']['id']=uid(333)
    if attack=='historical_hash':preflight['historical_result']['explanation']='Changed synthetic proof'
    if attack=='assessment_id':preflight['assessment']['id']=uid(333)
    if attack=='status_dataset':preflight['current_status']['dataset']['kind']='research'
    if attack=='status_roots':preflight['current_status']['roots']['overlap']=[]
    op=report['operations']['synthetic_graph_subset_overlap']
    if attack=='request_body':
        op['body']['assessment_id']=uid(333);op['request_hash']=m.m12.request_hash(op['method'],op['path'],op['body'])
    if attack=='response':op['response']['safe_to_sum']=True;op['response_hash']=m.digest(op['response'])
    if attack=='readback':diagnostic['result_readback']['id']=uid(333)
    if attack=='result_template':diagnostic['result']['template']='meta_membership'
    if attack=='missing_edge':diagnostic['result']['edges']=[]
    with pytest.raises((AssertionError,KeyError)):m.replay(benchmark,preparation,report)


def test_graph_partial_preflight_and_submitted_receipt_stay_partial_and_cannot_complete(tmp_path,monkeypatch):
    m,benchmark,preparation,report,spec,preflight,result=synthetic_graph_replay_fixture(tmp_path,monkeypatch)
    operation=report['operations']['synthetic_graph_subset_overlap']
    operation['phase']='submitted';operation.pop('response');operation.pop('response_hash')
    summary=m.replay(benchmark,preparation,report)['graph_diagnostics']
    assert summary['status']=='partial' and summary['synthetic_present']==0
    assert report['operations']['synthetic_graph_subset_overlap']['phase']=='submitted'
    with pytest.raises(AssertionError):m.replay(benchmark,preparation,report,require_graph_complete=True)
    report['phases']=['prepare','retrieval','generation','graph']
    with pytest.raises(AssertionError):m.replay(benchmark,preparation,report)


@pytest.mark.parametrize('attack',['independent_studies','unique_participants','measured_semantic_benefit','dense_passage_ids','raw_sha256'])
def test_real_graph_comparisons_are_recomputed_from_their_own_generation_evidence(attack):
    from copy import deepcopy
    m=module();fixture=json.loads((Path(__file__).parent/'fixtures/m12-service-output.json').read_text())
    facts=fixture['source_facts'];run=facts['run']
    row={'kind':'generation','case_id':'D07-1','question_id':'D07',
        **{k:run[k] for k in ('run_id','draft_id','context_id','assessment_id','registry_revision')},
        'registry_snapshot_id':run['evidence_registry_snapshot_id']}
    raw={'question_id':'D07','run':run,'evidence':facts['evidence'],'overlap':facts['overlap'],'search':None}
    row['raw_sha256']=m.digest(raw)
    report={'rows':[row],'raw':{'generation_D07_1':raw},'operations':{},'real_graph_comparisons':[m.real_graph_comparison(row,raw)]}
    benchmark={'manifest':{'graph_question_ids':['D07','D08','D10']}}
    assert m.verify_graph_reports(benchmark,report)['real_present']==1
    changed=deepcopy(report)
    changed['real_graph_comparisons'][0][attack]=[uid(99)] if attack=='dense_passage_ids' else 'f'*64 if attack=='raw_sha256' else 999
    with pytest.raises(AssertionError):m.verify_graph_reports(benchmark,changed)
    with pytest.raises(AssertionError):m.verify_graph_reports(benchmark,report,require_complete=True)


def test_consistently_rehashed_synthetic_graph_cannot_replace_pinned_source_relationship(tmp_path,monkeypatch):
    from copy import deepcopy
    m,benchmark,preparation,report,spec,preflight,result=synthetic_graph_replay_fixture(tmp_path,monkeypatch)
    diagnostic=m.synthetic_graph_diagnostic(spec,preflight,result,deepcopy(result))
    report['synthetic_graph']={spec['name']:diagnostic}
    result['edges'][0]['relation']='explicitly_disjoint'
    next(r for r in result['records'] if r['type']=='overlap_assertion')['data']['relation']='explicitly_disjoint'
    diagnostic['result_readback']=deepcopy(result)
    diagnostic['relationships'][0]['relation']='explicitly_disjoint'
    operation=report['operations']['synthetic_graph_subset_overlap']
    operation['response']=deepcopy(result);operation['response_hash']=m.digest(operation['response'])
    # Generic graph safety still passes, but the pinned source says subset.
    m._module('m13_graph_attack_checker','m10_smoke.py').verify_graph(result,preflight['assessment'])
    with pytest.raises(AssertionError):m.replay(benchmark,preparation,report)
