from uuid import uuid4
from app.graph.manifest import build_manifest


def test_excluded_document_assertion_excludes_analysis_and_edges():
    ids = [str(uuid4()) for _ in range(10)]
    doc, other, study, link, analysis, cohort, use, a1, a2, snapshot = ids
    def record(id, kind, data, assertions):
        return {'id': id, 'revision_id': str(uuid4()), 'type': kind, 'data': data,
                'source_assertion_ids': assertions, 'status': 'fixture_curated',
                'identity_ambiguity': False, 'latest_review': {'id': str(uuid4())}}
    records = [record(study, 'study', {'label': 'Study', 'potential_duplicate_ids': []}, [a1]),
               record(link, 'document_study', {'document_id': doc, 'study_id': study}, [a1]),
               record(analysis, 'analysis', {'study_id': study, 'label': 'Hidden'}, [a2]),
               record(cohort, 'cohort', {'canonical_name': 'Resource'}, [a1]),
               record(use, 'cohort_use', {'analysis_id': analysis, 'cohort_id': cohort}, [a1])]
    detail = {'snapshot': {'id': snapshot, 'dataset_id': str(uuid4()), 'revision': 0}, 'records': records,
              'assertions': [{'id': a1, 'document_id': doc}, {'id': a2, 'document_id': other}], 'reviews': []}
    result = build_manifest(detail, [doc], 'illustrative')
    assert analysis not in {n['id'] for n in result['nodes']}
    assert use not in {n['id'] for n in result['nodes']}
    assert all(a2 not in e['source_assertion_ids'] for e in result['edges'])


def test_graph_configuration_requires_literal_loopback_and_secret():
    from app.config import Settings
    from pydantic import ValidationError
    import pytest
    base = {'database_url': 'postgresql://localhost/test'}
    with pytest.raises(ValidationError): Settings(**base, neo4j_enabled=True, neo4j_password=None)
    with pytest.raises(ValidationError): Settings(**base, neo4j_uri='bolt://localhost:17687')
    with pytest.raises(ValidationError): Settings(**base, neo4j_uri='bolt://user:pass@127.0.0.1:17687')
    assert Settings(**base, neo4j_enabled=True, neo4j_password='local').neo4j_enabled
