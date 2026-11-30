"""Deterministic, source-scoped projection of reviewed registry records."""
import hashlib
import json
from uuid import UUID, uuid5


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def build_manifest(detail, document_ids, kind):
    docs = set(document_ids)
    assertions = {a['id']: a for a in detail['assertions']}
    accepted = 'fixture_curated' if kind == 'illustrative' else 'human_attested'
    records = {}
    for r in detail['records']:
        ids = r['source_assertion_ids']
        if (r['status'] != accepted or not r['latest_review'] or r['identity_ambiguity'] or not ids
            or any(i not in assertions or assertions[i]['document_id'] not in docs for i in ids)
            or (r['type'] == 'study' and r['data'].get('potential_duplicate_ids'))):
            continue
        records[r['id']] = r
    nodes, edges = {}, []
    def node(identity, label, revision):
        nodes[identity] = {'id': identity, 'type': label, 'record_revision_id': revision}
    def edge(record, typ, source, target, relation=None):
        if source not in nodes or target not in nodes: return
        edges.append({'id': str(uuid5(UUID(record['id']), typ)), 'type': typ, 'source': source, 'target': target,
                      'record_id': record['id'], 'record_revision_id': record['revision_id'],
                      'source_assertion_ids': sorted(record['source_assertion_ids']), 'relation': relation})
    for r in records.values():
        if r['type'] == 'document_study' and r['data']['document_id'] in docs:
            study = records.get(r['data']['study_id'])
            if study and study['type'] == 'study':
                node(r['data']['document_id'], 'Document', None)
                node(study['id'], 'Study', study['revision_id'])
    for r in records.values():
        if r['type'] == 'analysis' and r['data']['study_id'] in nodes:
            node(r['id'], 'Analysis', r['revision_id'])
    for r in records.values():
        if r['type'] == 'cohort_use' and r['data']['analysis_id'] in nodes:
            cohort = records.get(r['data']['cohort_id'])
            if cohort and cohort['type'] == 'cohort':
                node(cohort['id'], 'Cohort', cohort['revision_id'])
                node(r['id'], 'CohortUse', r['revision_id'])
    for r in records.values():
        d = r['data']; typ = r['type']
        if typ == 'document_study': edge(r, 'REPORTS', d['document_id'], d['study_id'])
        elif typ == 'analysis': edge(r, 'HAS_ANALYSIS', d['study_id'], r['id'])
        elif typ == 'cohort_use':
            edge(r, 'USES', d['analysis_id'], r['id'])
            edge(r, 'FROM_RESOURCE', r['id'], d['cohort_id'])
        elif typ == 'overlap_assertion': edge(r, 'OVERLAP_ASSERTION', d['left_cohort_use_id'], d['right_cohort_use_id'], d['relation'])
        elif typ == 'meta_membership': edge(r, 'INCLUDES_ANALYSIS', d['parent_analysis_id'], d['member_analysis_id'])
    result = {'nodes': sorted(nodes.values(), key=lambda x: x['id']), 'edges': sorted(edges, key=lambda x: x['id'])}
    return result
