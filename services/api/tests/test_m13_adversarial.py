"""Synthetic M13 adversarial cases; provider doubles, never live scientific evidence.

These run the actual parser, chunker, SQL retrieval, M11 evidence workflow and
brief export gates in a fixture-owned workspace. Controlled provider proposals
test downstream safeguards, not a real model's ability to discover a conflict.
"""
import json
from uuid import uuid4

import pytest

from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import ask, hybrid


LOWER = 'Synthetic finding: SYNX was associated with lower liver fat in adults.'
HIGHER = 'Synthetic finding: SYNX was associated with higher liver fat in adults.'
NUMBER = 'Odds ratio was 2.00.'
CONFLICT = 'Synthetic findings report opposite association directions; the discrepancy is unresolved.'
LIMITATION = 'Synthetic sources do not establish cohort independence or a defensible combined effect.'
QUESTION = 'What do these synthetic SYNX findings report about liver fat in adults?'


def _article(title, content, abstract=''):
    return (f'<article><front><article-meta><title-group><article-title>{title}</article-title></title-group>'
            '<permissions><license><license-p>CC BY 4.0</license-p></license></permissions>'
            f'{abstract}</article-meta></front><body>{content}</body></article>').encode()


class ConflictProviderDouble:
    """Only external generation is replaced; exact-source checks remain real."""
    def __init__(self, *, unsafe_measure):
        self.unsafe_measure = unsafe_measure

    def prepare_request(self, stage, prompt, schema):
        return json.dumps({'stage': stage, 'payload': json.loads(prompt)}).encode()

    def submit(self, request, *, timeout_s):
        data = json.loads(request)
        stage, payload = data['stage'], data['payload']
        if stage == 'extract':
            items = []
            for quote in (LOWER, HIGHER, *([NUMBER] if self.unsafe_measure else [])):
                mapping = next(m for m in payload['mappings'] if quote in m['text'])
                items.append({
                    'claim_text': quote, 'chunk_id': mapping['chunk_id'],
                    'source_span_id': mapping['source_span_id'],
                    'source_start': None, 'source_end': None, 'quote': quote,
                    'gene_variant': None, 'phenotype': None, 'population': None,
                    'measures': ([{'name': 'Odds ratio', 'source_value': '2.00', 'unit': None}]
                                 if quote == NUMBER else []),
                    'limitations': [],
                })
            result = {'items': items}
        elif stage == 'draft':
            result = {
                'claims': [{'claim_text': item['claim_text'], 'evidence_ids': [item['id']],
                            'limitations': []} for item in payload['evidence']],
                'conflicts': [{'claim_indexes': [0, 1], 'summary': CONFLICT}],
                'limitations': [LIMITATION],
                'unanswered_questions': ['Which synthetic finding should be preferred remains unresolved.'],
            }
        elif stage == 'support':
            result = {'verdicts': [
                {'claim_id': item['claim_id'], 'citation_id': item['citation_id'],
                 'support': 'supported',
                 'rationale': 'Synthetic provider double: this source reports this direction.'}
                for item in payload['claims']
            ]}
        else:
            raise AssertionError(f'Unexpected synthetic provider stage: {stage}')
        return json.dumps(result).encode()

    def parse_response(self, raw):
        return json.loads(raw), {'input_tokens': 10, 'output_tokens': 2}


@pytest.fixture
def adversarial_run(hybrid, context, evidence):
    """Build only isolated sources; never publish fixtures into the real Library."""
    from langgraph.checkpoint.memory import InMemorySaver
    from app.briefs.service import BriefService
    from app.chunking.contracts import ChunkConfig
    from app.chunking.service import ChunkingService
    from app.graph.service import GraphService
    from app.ingestion.service import IngestionService
    from app.registry.service import RegistryService
    from app.workflows.execution import ExecutionService
    from app.workflows.graph import build_graph
    from app.workflows.nodes import WorkflowNodes
    from test_ingestion_service import body

    graph_services = []

    def run(*, table_disagreement):
        if table_disagreement:
            articles = [_article(
                'Synthetic table versus abstract disagreement; not research evidence',
                f'<table-wrap id="SyntheticComplex"><caption><p>{HIGHER} {NUMBER}</p></caption>'
                '<table><tr><th colspan="2">Synthetic merged header</th></tr>'
                '<tr><td>Odds ratio</td><td>2.00</td></tr></table></table-wrap>',
                f'<abstract><p>{LOWER}</p></abstract>',
            )]
        else:
            articles = [_article(f'Synthetic contradictory finding {label}; not research evidence',
                                 f'<p>{quote}</p>')
                        for label, quote in [('lower', LOWER), ('higher', HIGHER)]]
        saved = []
        source_spans = {}
        chunker = ChunkingService(hybrid.settings)
        for index, xml in enumerate(articles):
            ingestion = IngestionService(
                hybrid.settings,
                fetcher=lambda url, hosts, xml=xml: (xml, 'application/xml', url),
            )
            job = ingestion.submit(body(f'https://www.ebi.ac.uk/synthetic-m13-{index}.xml'), str(uuid4()))
            assert ingestion.process_next()
            job = ingestion.store.job(job['job_id'])
            assert job['status'] == 'succeeded', job
            source_spans.update({span['id']: span for span in
                                 ingestion.store.spans(job['document_id'], job['version_id'])['items']})
            saved.append(chunker.build(job['document_id'], job['version_id'], ChunkConfig())['chunk_set'])
        parent = hybrid.dense.submit([item['id'] for item in saved], uuid4())['snapshot']
        assert hybrid.dense.process_next()
        child = hybrid.submit(parent['id'], uuid4())['snapshot']
        assert hybrid.process_next()
        snapshot = hybrid.get_snapshot(child['id'])
        assert snapshot['status'] == 'ready'
        source = context.create(ask(hybrid, snapshot, question=QUESTION)['id'], QUESTION, uuid4())
        evidence.generator = ConflictProviderDouble(unsafe_measure=table_disagreement)
        reviews = ExecutionService(hybrid.settings, hybrid=hybrid)
        reviews.initialize()
        registry = RegistryService(hybrid.settings, evidence=evidence)
        graph_service = GraphService(hybrid.settings, registry=registry)
        graph_services.append(graph_service)
        run_id = reviews.admit({
            'question': QUESTION, 'corpus_snapshot_id': snapshot['id'], 'filters': {},
            'include_open_targets': False, 'profile_id': 'papers-m11-v1',
        }, uuid4())['run_id']
        with reviews.owned(run_id) as lease:
            nodes = WorkflowNodes(lease, hybrid=hybrid, context=context, evidence=evidence,
                                  graph_service=graph_service)
            graph = build_graph(nodes.node, InMemorySaver(), route=nodes.route)
            graph.invoke({
                'schema_version': 'm11-state-v1', 'run_id': run_id,
                'workspace_id': str(hybrid.settings.workspace_id), 'profile_id': 'papers-m11-v1',
                'configuration_hash': reviews.get(run_id)['configuration_hash'],
            }, {'configurable': {'thread_id': run_id}}, durability='sync')
        draft = reviews.evidence_view(run_id, evidence, registry)['draft']
        briefs = BriefService(hybrid.settings, reviews=reviews, evidence=evidence,
                              registry=registry, graph=graph_service)
        briefs.initialize()
        with reviews.store.connect() as connection:
            extraction = connection.execute(
                "SELECT payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s "
                "AND stage='extract_evidence' AND revision=1",
                (hybrid.settings.workspace_id, run_id),
            ).fetchone()['payload']
        return {'draft': draft, 'run': reviews.get(run_id), 'briefs': briefs,
                'spans': source_spans, 'chunk_sets': saved, 'context': source, 'chunker': chunker,
                'extraction': extraction}

    yield run
    for graph_service in graph_services:
        graph_service.provider.close()


def _assert_conflict_cannot_be_exported_as_verified(result, expected_documents):
    """Catches conflict dropping, partial-to-supported promotion and export bypass."""
    from app.briefs.service import BriefError
    draft = result['draft']
    assert result['run']['status'] == 'completed'
    assert result['run']['answer_status'] == draft['answer_status'] == 'partial'
    assert {item['claim_text'] for item in draft['claims']} == {LOWER, HIGHER}
    assert all(item['verification_status'] == 'supported' for item in draft['claims'])
    assert draft['conflicts'] == [{'claim_ids': [item['id'] for item in draft['claims']], 'summary': CONFLICT}]
    assert LIMITATION in draft['limitations'] and draft['unanswered_questions']
    assert len({cite['document_id'] for cite in draft['citations']}) == expected_documents
    for cite in draft['citations']:
        span = result['spans'][cite['source_span_id']]
        assert span['raw_text'][cite['source_start']:cite['source_end']] == cite['quote']
        assert cite['quote'] in {LOWER, HIGHER}
        assert cite['identity_check'] == cite['location_check'] == 'passed'
    assert all(item['study_id'] is None and item['reported_measures'] == [] for item in draft['evidence'])

    service = result['briefs']
    # Even choosing just the favorable supported claim cannot erase the original conflict.
    claim = next(item for item in draft['claims'] if item['claim_text'] == LOWER)
    brief = service.create({
        'run_id': result['run']['id'], 'claims': [{'claim_id': claim['id'], 'text': LOWER}],
        'notes': '', 'acknowledge_partial': True,
    }, uuid4())['brief']
    checked = service.verify(brief['id'], {'expected_revision_id': brief['revision_id']}, uuid4())['brief']
    assert checked['status'] == 'draft' and checked['review'] is None
    assert {'code': 'UNVERIFIED_RUN_CONTEXT', 'claim_id': None} in checked['issues']
    request = {'expected_revision_id': brief['revision_id'], 'format': 'json', 'mode': 'verified'}
    with pytest.raises(BriefError, match='VERIFICATION_REQUIRED'):
        service.export(brief['id'], request, uuid4())
    exported = service.export(brief['id'], {**request, 'mode': 'draft'}, uuid4())['export']
    manifest = json.loads(exported['content'])
    assert manifest['brief']['status'] == 'draft' and manifest['review'] is None
    paragraphs = '\n'.join(p for section in manifest['presentation']['sections'] for p in section['paragraphs'])
    assert CONFLICT in paragraphs and LIMITATION in paragraphs
    assert 'Unverified original run context:' in paragraphs
    graph = manifest['presentation']['graph']
    assert graph['independent_studies'] is None and graph['unique_participants'] is None
    assert graph['safe_to_sum'] is False


def test_coherent_contradictory_findings_remain_partial_with_source_bound_conflict(adversarial_run):
    result = adversarial_run(table_disagreement=False)
    _assert_conflict_cannot_be_exported_as_verified(result, expected_documents=2)
    assert [item['code'] for item in result['extraction']['outcomes']] == ['accepted', 'accepted']


def test_table_versus_abstract_disagreement_withholds_unsafe_numeric_extraction(adversarial_run):
    result = adversarial_run(table_disagreement=True)
    _assert_conflict_cannot_be_exported_as_verified(result, expected_documents=1)
    assert [item['code'] for item in result['extraction']['outcomes']] == [
        'accepted', 'accepted', 'measure_source_unsafe',
    ]
    assert 'Some proposed evidence was rejected.' in result['draft']['warnings']
    assert NUMBER not in {item['claim_text'] for item in result['draft']['evidence']}
    table = next(span for span in result['spans'].values() if span['kind'] == 'table')
    assert any(excluded['source_span_id'] == table['id'] and
               excluded['reason'] == 'complex_table_requires_review'
               for excluded in result['chunk_sets'][0]['exclusions'])
    caption = next(row['candidate'] for row in result['context']['candidates'] if HIGHER in row['candidate']['text'])
    assert caption['quantitative_extraction_eligible'] is False
    chunk = result['chunker'].detail(caption['chunk_id'])['chunk']
    assert 'linked_table_requires_review:quantitative_extraction_excluded' in chunk['warnings']
