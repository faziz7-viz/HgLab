"""Actual PostgreSQL ranking and scope equivalence on isolated pinned rows."""
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from test_hybrid_service import hybrid, prepared


def project_sources(hybrid, sources):
    """Create reviewed illustrative metadata before freezing a dense generation."""
    from test_chunking_service import seed_source, config
    from app.chunking.service import ChunkingService
    sets = []
    for source in sources:
        metadata = source.get('metadata', {})
        document, version, _, _ = seed_source(
            hybrid.settings, text=source.get('text', 'Illustrative source body with sufficient context.'),
            span_changes={'section_path': source.get('section', ['Context'])},
            version_changes=source.get('version_changes'),
        )
        if metadata:
            with hybrid.store.connect() as connection:
                revision = uuid4()
                connection.execute("INSERT INTO document_metadata_revisions(id,workspace_id,document_id,revision,metadata,provenance) VALUES(%s,%s,%s,2,%s,'{}')",
                                   (revision, hybrid.settings.workspace_id, document, Jsonb({'publication_status': 'not_checked', **metadata})))
                connection.execute('UPDATE documents SET metadata_revision_id=%s WHERE id=%s', (revision, document))
        saved = ChunkingService(hybrid.settings).build(document, version, config())['chunk_set']
        sets.append(saved['id'])
    parent = hybrid.dense.submit(sets, uuid4())['snapshot']
    hybrid.dense.process_next()
    assert hybrid.dense.get_snapshot(parent['id'])['status'] == 'dense_ready'
    snapshot = hybrid.submit(parent['id'], uuid4())['snapshot']
    hybrid.process_next()
    assert hybrid.get_snapshot(snapshot['id'])['status'] == 'ready'
    return hybrid.get_snapshot(snapshot['id'])


@pytest.mark.parametrize(('text', 'expected'), [
    ('rs123 rs1234 RS123', ['rs123', 'rs1234']),
    ('HSD17B13 PNPLA3 BRCA1 TP53 APOE', ['apoe', 'brca1', 'hsd17b13', 'pnpla3', 'tp53']),
    ('NM_000546.6:c.215C>G (p.Arg72Pro), c.76+1G>T', ['c.76+1g>t', 'nm_000546.6:c.215c>g', 'p.arg72pro']),
    ('loss‐of‐function loss-of-function', ['loss-of-function']),
    ('rs123,rs456;BRCA1/PNPLA3', ['brca1', 'pnpla3', 'rs123', 'rs456']),
    ('c.[76A>T;83G>C] p.(Arg72Pro)', ['c.[76a>t;83g>c]', 'p.(arg72pro)']),
    ('p.(Arg72Pro),rs123', ['p.(arg72pro)', 'rs123']),
    ('c.[76A>T;83G>C],rs123', ['c.[76a>t;83g>c]', 'rs123']),
    ('c.76A>T/BRCA1', ['brca1', 'c.76a>t']),
    ('(NM_000546.6:c.215C>G),rs123', ['nm_000546.6:c.215c>g', 'rs123']),
    ('What genes cause liver disease? !!!', []),
])
def test_identifier_extraction_preserves_complete_tokens_without_inferred_genes(text, expected):
    from app.retrieval.lexical import identifiers
    assert identifiers(text, query=True) == expected


def test_identifier_extraction_is_bounded():
    from app.retrieval.lexical import identifiers
    assert len(identifiers(' '.join(f'rs{i}' for i in range(100)), query=True)) == 32
    assert identifiers('X' * 129, query=True) == []


@pytest.mark.parametrize(('adjacent', 'standalone'), [
    ('p.(Arg72Pro),rs123', 'p.(Arg72Pro)'),
    ('c.[76A>T;83G>C],rs123', 'c.[76A>T;83G>C]'),
    ('c.76A>T/BRCA1', 'c.76A>T'),
])
def test_postgres_exact_identifiers_preserve_adjacent_hgvs_atoms(hybrid, adjacent, standalone):
    _, _, _, snapshot = prepared(hybrid, text='Illustrative variant ' + adjacent + ' in a source passage.')
    items = hybrid.dense._eligible(hybrid.dense.store.snapshot(snapshot['dense_snapshot_id']))
    identities = [item['chunk']['id'] for item in items]
    separate = hybrid.lexical.search(snapshot['id'], standalone, identities, 40)
    together = hybrid.lexical.search(snapshot['id'], adjacent, identities, 40)
    assert separate and together
    assert separate[0]['exact_match_count'] == 1
    assert together[0]['exact_match_count'] == 2


def test_weighted_english_simple_exact_ranks_and_punctuation_query(hybrid):
    from app.retrieval.lexical import LexicalIndex
    from app.retrieval.filters import FilterSpec
    _, _, _, snapshot = prepared(hybrid, text='Illustrative rs123 HSD17B13 loss-of-function NM_000546.6:c.215C>G. ' * 30)
    items = hybrid.dense._eligible(hybrid.dense.store.snapshot(snapshot['dense_snapshot_id']))
    ids = [item['chunk']['id'] for item in items]
    hits = hybrid.lexical.search(snapshot['id'], 'rs123 HSD17B13 rs123', ids, 40)
    assert hits and hits[0]['exact_match_count'] == 2
    assert hybrid.lexical.search(snapshot['id'], 'rs1234', ids, 40) == []
    assert hybrid.lexical.search(snapshot['id'], '!!!', ids, 40) == []
    for question in ['NM_000546.6:c.215C>G', 'loss‐of‐function', 'hsd17b13']:
        assert hybrid.lexical.search(snapshot['id'], question, ids, 40)
    assert [hit['rank'] for hit in hits] == list(range(1, len(hits) + 1))
    assert all(hit['score'] >= 0 for hit in hits)
    with hybrid.store.connect() as connection:
        indexes = connection.execute("SELECT indexdef FROM pg_indexes WHERE tablename='hybrid_lexical_rows'").fetchall()
        assert sum('USING gin' in row['indexdef'] for row in indexes) >= 3
        with pytest.raises(psycopg.errors.RaiseException, match='immutable'):
            connection.execute("UPDATE hybrid_lexical_rows SET body='tampered' WHERE snapshot_id=%s", (snapshot['id'],))


def test_lexical_projection_reconciles_identity_hash_and_vectors(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    items = hybrid.dense._eligible(hybrid.dense.store.snapshot(snapshot['dense_snapshot_id']))
    assert hybrid.lexical.reconcile(snapshot['id'], items)
    with hybrid.store.connect() as connection:
        connection.execute('DELETE FROM hybrid_lexical_rows WHERE snapshot_id=%s AND chunk_id=(SELECT chunk_id FROM hybrid_lexical_rows WHERE snapshot_id=%s LIMIT 1)', (snapshot['id'], snapshot['id']))
    assert not hybrid.lexical.reconcile(snapshot['id'], items)


def test_postgres_weights_title_section_body_and_exact_count_is_distinct(hybrid):
    snapshot = project_sources(hybrid, [
        {'metadata': {'title': 'Illustrative kinase'}, 'text': 'Illustrative body without the query word.'},
        {'metadata': {'title': 'Illustrative section source'}, 'section': ['kinase'], 'text': 'Illustrative body without the query word.'},
        {'metadata': {'title': 'Illustrative body source'}, 'text': 'Illustrative kinase.'},
    ])
    identities = [item['chunk']['id'] for item in hybrid.dense._eligible(hybrid.dense.store.snapshot(snapshot['dense_snapshot_id']))]
    hits = hybrid.lexical.search(snapshot['id'], 'kinase', identities, 40)
    with hybrid.store.connect() as connection:
        titles = {str(row['chunk_id']): row['title'] for row in connection.execute('SELECT chunk_id,title FROM hybrid_lexical_rows WHERE snapshot_id=%s', (snapshot['id'],))}
    assert [titles[hit['chunk_id']] for hit in hits] == ['Illustrative kinase', 'Illustrative section source', 'Illustrative body source']
    assert hits[0]['score'] > hits[1]['score'] > hits[2]['score']


@pytest.mark.parametrize('filters', [
    {}, {'year_min': 2020}, {'year_max': 2020}, {'source_types': ['review']},
    {'full_text_only': True}, {'human_status': 'human'}, {'target_ids': ['BRCA1']},
    {'phenotype_ids': ['MONDO:1']}, {'ancestries': ['EUR']},
    {'target_ids': ['not-present']}, {'human_status': 'human', 'include_unknown': True},
    {'year_min': 2020, 'year_max': 2021, 'include_unknown': True},
    {'target_ids': ['brca1'], 'ancestries': ['eur'], 'full_text_only': True},
])
def test_sql_scope_equivalence_with_known_and_unknown_metadata(hybrid, filters):
    from app.retrieval.filters import FilterSpec, matches_metadata, project_metadata, compile_pinecone
    snapshot = project_sources(hybrid, [
        {'metadata': {'title': 'Illustrative reviewed human source', 'publication_year': 2020, 'source_type': 'review',
                      'human_status': 'human', 'target_ids': ['BRCA1', 'TP53'], 'phenotype_ids': ['MONDO:1'], 'ancestries': ['EUR']}},
        {'metadata': {'title': 'Illustrative nonhuman source', 'publication_year': 2019, 'source_type': 'primary_research',
                      'human_status': 'nonhuman', 'target_ids': ['PNPLA3'], 'phenotype_ids': ['MONDO:2'], 'ancestries': ['AFR']}},
        {'metadata': {'title': 'Illustrative unknown fields', 'target_ids': [], 'human_status': 'not-reviewed'}},
        {'metadata': {'title': 'Illustrative abstract', 'publication_year': 2021, 'source_type': 'abstract'},
         'version_changes': {'access_level': 'abstract_only'}},
    ])
    parent = hybrid.dense.store.snapshot(snapshot['dense_snapshot_id'])
    items = hybrid.dense._eligible(parent)
    spec = FilterSpec.model_validate(filters)
    expected = {item['chunk']['id'] for item in items if matches_metadata(project_metadata(item), spec)}
    sql = hybrid.lexical.eligible_ids(snapshot['id'], spec)
    assert set(sql) == expected
    if sql:
        provider = compile_pinecone(str(hybrid.settings.workspace_id), str(parent['id']), [member['version_id'] for member in snapshot['members']], sql)
        assert set(provider['chunk_id']['$in']) == expected
        assert set(provider['version_id']['$in']) == {member['version_id'] for member in snapshot['members']}


def test_lexical_tampered_projection_fails_reconciliation_even_with_original_hash(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    items = hybrid.dense._eligible(hybrid.dense.store.snapshot(snapshot['dense_snapshot_id']))
    with hybrid.store.connect() as connection:
        row = connection.execute('DELETE FROM hybrid_lexical_rows WHERE snapshot_id=%s RETURNING *', (snapshot['id'],)).fetchone()
        connection.execute('INSERT INTO hybrid_lexical_rows(snapshot_id,workspace_id,chunk_id,title,section,body,metadata,identifiers,projection_hash) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                           (snapshot['id'], hybrid.settings.workspace_id, row['chunk_id'], row['title'], row['section'], 'Tampered illustrative body', Jsonb(row['metadata']), row['identifiers'], row['projection_hash']))
    assert not hybrid.lexical.reconcile(snapshot['id'], items)


@pytest.mark.parametrize('filters', [
    {}, {'year_min': 2020}, {'year_max': 2020}, {'source_types': ['review']},
    {'full_text_only': True}, {'human_status': 'human'}, {'target_ids': ['BRCA1']},
    {'phenotype_ids': ['MONDO:1']}, {'ancestries': ['EUR']},
    {'target_ids': ['not-present']}, {'human_status': 'human', 'include_unknown': True},
    {'year_min': 2020, 'year_max': 2021, 'include_unknown': True},
    {'target_ids': ['brca1'], 'ancestries': ['eur'], 'full_text_only': True},
])
def test_sql_eligible_ids_equal_independent_canonical_matches(hybrid, filters):
    from app.retrieval.filters import FilterSpec, matches_metadata, project_metadata
    _, _, _, snapshot = prepared(hybrid)
    items = hybrid.dense._eligible(hybrid.dense.store.snapshot(snapshot['dense_snapshot_id']))
    spec = FilterSpec.model_validate(filters)
    expected = {item['chunk']['id'] for item in items if matches_metadata(project_metadata(item), spec)}
    assert set(hybrid.lexical.eligible_ids(snapshot['id'], spec)) == expected
