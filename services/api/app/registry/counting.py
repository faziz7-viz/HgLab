"""Deterministic counts over already resolved, pinned registry revisions.

Callers must revalidate source eligibility before using these results.
"""


def count_members(records, document_ids, *, illustrative=False):
    documents = sorted(set(document_ids))
    by_id = {r['id']: r for r in records}
    eligible_status = 'fixture_curated' if illustrative else 'human_attested'

    def eligible(record):
        return (record is not None and record['status'] == eligible_status and not record['identity_ambiguity']
                and not (record['type'] == 'study' and record['data'].get('potential_duplicate_ids')))

    unresolved = set()
    studies = set()
    linked_docs = set()
    for link in records:
        if link['type'] != 'document_study' or link['data']['document_id'] not in documents:
            continue
        study = by_id.get(link['data']['study_id'])
        if eligible(link) and eligible(study) and study['type'] == 'study':
            studies.add(study['id'])
            linked_docs.add(link['data']['document_id'])
        else:
            unresolved.add(link['id'])
            if study:
                unresolved.add(study['id'])
    unresolved.update(set(documents) - linked_docs)
    analyses = set()
    for record in records:
        if record['type'] == 'analysis' and record['data']['study_id'] in studies:
            if eligible(record):
                analyses.add(record['id'])
            else:
                unresolved.add(record['id'])
    cohorts = set()
    for record in records:
        if record['type'] == 'cohort_use' and record['data']['analysis_id'] in analyses:
            cohort = by_id.get(record['data']['cohort_id'])
            if eligible(record) and eligible(cohort) and cohort['type'] == 'cohort':
                cohorts.add(cohort['id'])
            else:
                unresolved.add(record['id'])
                if cohort:
                    unresolved.add(cohort['id'])
    def counted(ids):
        ids = sorted(ids)
        return {'member_ids': ids, 'value': len(ids), 'unresolved_record_ids': sorted(unresolved)}
    return {
        'documents': counted(documents),
        'identified_studies': counted(studies),
        'analysis_records': counted(analyses),
        'cohort_records': counted(cohorts),
        'unique_participants': {'member_ids': [], 'value': None, 'unresolved_record_ids': sorted(unresolved)},
        'independent_studies': {'member_ids': [], 'value': None, 'unresolved_record_ids': sorted(unresolved)},
    }


def validate_count(assessment, text, count_summary_ids):
    summaries = assessment['summaries']
    expected = [s['statement'] for s in summaries if s.get('statement') and s['value'] is not None]
    matches = [s for s in summaries if s['id'] in count_summary_ids]
    valid = (len(count_summary_ids) == 1 and len(matches) == 1 and
             matches[0]['value'] is not None and
             matches[0]['value'] == len(set(matches[0]['member_ids'])) == len(matches[0]['member_ids']) and
             text == matches[0]['statement'])
    return {'valid': valid, 'checks': ['exact_bound_statement'] if valid else ['invalid_count_statement'],
            'expected_statements': expected}
