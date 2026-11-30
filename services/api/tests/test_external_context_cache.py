"""Offline receipt reuse and withdrawal against the normal M15 workflow."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from test_brief_service import paper
from test_context_service import context
from test_evidence_service import evidence
from test_hybrid_service import hybrid
from test_m15_workflow import make_run, offline_child, worker
from test_open_targets_service import SyntheticClient, responses, run, set_payload


def recorded_values(count=232, *, release_month='09', end_early=False):
    values = responses(count=count)
    for index in range(5, len(values)):
        def update(payload):
            if release_month is None:
                payload['data']['meta'] = None
            else:
                payload['data']['meta']['dataVersion']['month'] = release_month
            if end_early and 'target' in payload['data']:
                payload['data']['target']['evidences']['cursor'] = None
        set_payload(values, index, update)
    return values


def capture(values, when):
    client = SyntheticClient(values)
    run(client)
    for receipt in client.exchanges:
        receipt['received_at'] = when.isoformat()
    return client.exchanges


def seed(paper, values, *, age_hours=1, interrupted=None):
    from app.external_context.store import admit_attempt, publish, save_event
    reviews = paper['reviews']
    rid = make_run(paper)
    with reviews.owned(rid) as lease:
        identity, fresh = admit_attempt(lease)
        assert fresh
        save_event(reviews.store, rid, lease.token, 'started', {})
        for receipt in capture(values, datetime.now(timezone.utc) - timedelta(hours=age_hours)):
            submitted = {key:receipt[key] for key in ('index','request','request_sha256')}
            save_event(reviews.store, rid, lease.token, 'submitted', {**submitted, 'sent_at':receipt['received_at']})
            save_event(reviews.store, rid, lease.token, 'received', receipt)
        publish(lease, identity, interrupted)
        with reviews.store.connect() as db:
            reviews._terminal(db, lease.run_id, 'completed')
    return rid


@pytest.mark.parametrize('release_month', ['09', None])
def test_matching_run_replays_page_limited_origin_without_egress(paper, monkeypatch, release_month):
    reviews = paper['reviews']
    origin = seed(paper, recorded_values(release_month=release_month))
    original = reviews.view(origin)['external_context']
    offline_child(monkeypatch)  # A miss returns just one synthetic record.
    rid = make_run(paper)
    assert worker(paper).run_once(rid)
    saved = reviews.view(rid)['external_context']
    assert (saved['status'], saved['returned'], saved['reported_total']) == ('partial', 20, 232)
    assert saved['release'] == original['release']
    assert saved['retrieved_at'] == original['retrieved_at']
    assert saved['raw_sha256'] == original['raw_sha256']
    assert saved['payload_sha256'] != original['payload_sha256'] and saved['run_id'] == rid
    with reviews.store.connect() as db:
        assert not db.execute('SELECT 1 FROM external_attempt_events WHERE run_id=%s', (rid,)).fetchone()
        assert str(db.execute('SELECT origin_run_id FROM external_cache_reuse WHERE run_id=%s', (rid,)).fetchone()['origin_run_id']) == origin
        db.execute('UPDATE review_runs SET source_revoked_at=now() WHERE id=%s', (origin,))
    assert reviews.view(rid)['external_context'] is None


@pytest.mark.parametrize('reason', ['expired', 'disabled', 'interrupted', 'incomplete', 'error', 'release_changed', 'release_withdrawn', 'out_of_order_release_return'])
def test_nonreusable_receipts_fall_through_to_normal_acquisition(paper, monkeypatch, reason):
    reviews = paper['reviews']
    values = recorded_values(end_early=reason == 'incomplete')
    if reason == 'error':
        values[0] = 'HTTP_ERROR'
    origin = seed(paper, values, age_hours=25 if reason == 'expired' else 1,
                  interrupted='TIMEOUT' if reason == 'interrupted' else None)
    historical = reviews.view(origin)['external_context']
    if reason == 'disabled':
        reviews.settings.external_context_cache_hours = 0
    if reason in ('release_changed', 'release_withdrawn', 'out_of_order_release_return'):
        # A separate run under the same adapter observed a newer provider release.
        from app.workflows.service import ReviewService
        admit = ReviewService.admit
        with monkeypatch.context() as local:
            local.setattr(ReviewService, 'admit', lambda self, body, key: admit(
                self, {**body, 'question': 'Which sources were reviewed?'}, key))
            if reason == 'out_of_order_release_return':
                # Publish the newest R1 first, then a delayed unknown observation from between the two R1s.
                newest = seed(paper, recorded_values(release_month='09'), age_hours=0.25)
            month = None if reason == 'out_of_order_release_return' else '10'
            later = seed(paper, recorded_values(release_month=month), age_hours=0.5)
        if reason != 'release_changed':
            with reviews.store.connect() as db:
                db.execute('UPDATE review_runs SET source_revoked_at=now() WHERE id=%s', (later,))
                assert not db.execute('SELECT 1 FROM external_attempts WHERE run_id=%s', (later,)).fetchone()
                assert not db.execute('SELECT 1 FROM external_cache_origins WHERE run_id=%s', (later,)).fetchone()
                if reason == 'out_of_order_release_return':
                    from app.external_context.store import cache_origin
                    assert str(cache_origin(db, reviews.get(newest), 24)['id']) == newest
    offline_child(monkeypatch)
    rid = make_run(paper)
    assert worker(paper).run_once(rid)
    assert reviews.view(rid)['external_context']['returned'] == 1
    with reviews.store.connect() as db:
        assert db.execute("SELECT 1 FROM external_attempt_events WHERE run_id=%s AND kind='submitted'", (rid,)).fetchone()
    assert reviews.view(origin)['external_context'] == historical


def test_lookup_is_scoped_to_workspace_request_and_pinned_configuration(paper):
    from app.external_context import store
    reviews = paper['reviews']
    origin = seed(paper, recorded_values(count=1))
    row = reviews.get(origin)
    with reviews.store.connect() as db:
        assert reviews.settings.external_context_cache_hours == 24
        assert store.cache_origin(db, row, 2)['id'] == row['id']
        assert store.cache_origin(db, row, 1) is None
        for changed in ({'workspace_id': uuid4()}, {'request_hash': 'a'*64}, {'configuration_hash': 'b'*64},
                        {'registry_hash': 'c'*64}, {'scope': {**row['scope'], 'scope_hash': 'd'*64}}):
            assert store.cache_origin(db, {**row, **changed}, 24) is None
        assert store.cache_origin(db, row, 0) is None


def test_origin_revoked_during_replay_cannot_publish_cache_hit(paper, monkeypatch):
    from app.external_context import store
    reviews = paper['reviews']
    origin = seed(paper, recorded_values())
    rid = make_run(paper)
    replay = store.freeze_with_pagination

    def withdraw_after_replay(*args, **kwargs):
        projection = replay(*args, **kwargs)
        with reviews.store.connect() as db:
            db.execute('UPDATE review_runs SET source_revoked_at=now() WHERE id=%s', (origin,))
        return projection

    monkeypatch.setattr(store, 'freeze_with_pagination', withdraw_after_replay)
    with reviews.owned(rid) as lease:
        identity, fresh = store.admit_attempt(lease)
        assert fresh and store.publish(lease, identity, None, try_cache=True) is None
    with reviews.store.connect() as db:
        assert not db.execute('SELECT 1 FROM external_contexts WHERE run_id=%s', (rid,)).fetchone()
        assert not db.execute('SELECT 1 FROM external_attempt_events WHERE run_id=%s', (rid,)).fetchone()


@pytest.mark.parametrize('paper', ['m15_origin'], indirect=True)
def test_receipt_hit_reconciles_frozen_study_links_again(paper, monkeypatch):
    from app.briefs import service as briefs
    from app.external_context import store
    from app.registry.contracts import RecordInput, ReviewInput
    reviews, registry = paper['reviews'], paper['registry']
    with reviews.store.connect() as db:
        study = registry.store.current(db, registry.store.research_dataset(db)['id'])[0]
        assertion = db.execute('SELECT payload FROM registry_assertions WHERE workspace_id=%s',
                               (reviews.settings.workspace_id,)).fetchone()['payload']
    draft = assertion['_draft_id']

    def accept(record):
        registry.review(ReviewInput(draft_id=draft, record_id=record['id'], expected_revision_id=record['revision_id'],
                                    decision='accept', method='human_attestation', human_attestation=True,
                                    reason='Synthetic cache regression fixture.'))

    accept(study)
    accept(registry.save_record(RecordInput(draft_id=draft, record_id=None, expected_revision_id=None,
        type='document_study', data={'document_id':assertion['document_id'], 'study_id':study['id']},
        source_assertion_ids=[assertion['id']], identity_ambiguity=False)))
    values = recorded_values(count=1)
    set_payload(values, 6, lambda page: page['data']['target']['evidences']['rows'][0].update(literature=['17']))

    def timed_out(*_):
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(briefs, 'source_dependencies', timed_out)
        origin = seed(paper, values)
    first = reviews.view(origin)['external_context']['records'][0]['publications'][0]
    assert first['status'] == 'matched' and first['study_ids'] == []
    rid = make_run(paper)
    with reviews.owned(rid) as lease:
        identity, fresh = store.admit_attempt(lease)
        assert fresh and store.publish(lease, identity, None, try_cache=True) == identity
    saved = reviews.view(rid)['external_context']['records'][0]['publications'][0]
    assert saved == {**first, 'study_ids': [study['id']]}


def test_cache_requires_matching_submission_for_every_received_exchange():
    from app.external_context import store
    receipts = capture(recorded_values(count=1), datetime.now(timezone.utc))
    submissions = [dict(kind='submitted', payload={k:r[k] for k in ('index','request','request_sha256')})
                   for r in receipts]
    events = [dict(kind='started', payload={}), *[dict(kind='received', payload=r) for r in receipts]]
    assert store.closed_journal([*events, *submissions])
    assert not store.closed_journal([*events, *submissions[:-1]])
    assert not store.closed_journal([*events[:-1], *submissions])
    assert not store.closed_journal([*events, *submissions, dict(kind='failed', payload={'index':1})])
    submissions[0]['payload']['request_sha256'] = 'e' * 64
    assert not store.closed_journal([*events, *submissions])


def test_release_state_bootstraps_surviving_origins_once(paper):
    from app.external_context.store import cache_origin
    reviews = paper['reviews']
    old = seed(paper, recorded_values(release_month=None), age_hours=1)
    newer = seed(paper, recorded_values(release_month='10'), age_hours=0.5)
    workspace = reviews.settings.workspace_id
    with reviews.store.connect() as db:
        # Simulate an upgrade whose only release evidence is in surviving old cache entries.
        db.execute('DELETE FROM external_cache_release_state WHERE workspace_id=%s', (workspace,))
    reviews.initialize()
    with reviews.store.connect() as db:
        assert str(cache_origin(db, reviews.get(newer), 24)['id']) == newer
        db.execute('UPDATE review_runs SET source_revoked_at=now() WHERE id=%s', (newer,))
    reviews.initialize()
    with reviews.store.connect() as db:
        assert cache_origin(db, reviews.get(old), 24) is None
    assert reviews.view(old)['external_context']['returned'] == 20

def test_corrected_cached_origin_withholds_and_preserves_receipts_until_removal(paper, monkeypatch):
    from app.ingestion.store import IngestionStore
    from app.ingestion.contracts import CurrentMetadata, MetadataCorrection
    from app.external_context.store import cache_origin
    from test_brief_service import export
    reviews = paper['reviews']
    origin = seed(paper, recorded_values(count=1))
    offline_child(monkeypatch)
    consumer = make_run(paper)
    assert worker(paper).run_once(consumer)
    run = reviews.get(consumer)
    assert reviews.view(consumer)['external_context']['returned'] == 1
    brief = paper['service'].create(dict(run_id=consumer,claims=[],acknowledge_partial=True,notes=''),uuid4())['brief']
    saved = export(paper,brief,format='json',mode='draft')
    doc = run['scope']['parent']['members'][0]['document_id']
    store = IngestionStore(reviews.settings)
    current = store.detail(doc)['document']
    metadata = CurrentMetadata.model_validate(current['metadata']).model_dump(mode='json')
    store.correct_metadata(doc,MetadataCorrection(metadata={**metadata,'study_types':['Synthetic']},reason='Source check',
        expected_metadata_revision_id=current['metadata_revision_id']),uuid4())
    reviews.initialize()
    for rid in (origin,consumer):
        assert reviews.view(rid)['external_context'] is None
    assert reviews.evidence_view(consumer,paper['evidence'],paper['registry'])['availability'] == 'unavailable'
    assert paper['service'].get_export(saved['id'])['content'] is None
    with reviews.store.connect() as c:
        assert cache_origin(c,run,24) is None
        assert c.execute("SELECT 1 FROM external_attempt_events WHERE run_id=%s AND kind='received'",(origin,)).fetchone()
        assert c.execute("SELECT 1 FROM external_cache_reuse WHERE run_id=%s",(consumer,)).fetchone()
        assert c.execute("SELECT 1 FROM brief_export_content WHERE export_id=%s",(saved['id'],)).fetchone()
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(reviews.settings.workspace_id,doc))
        assert not c.execute("SELECT 1 FROM external_attempt_events WHERE run_id=%s",(origin,)).fetchone()
        assert not c.execute("SELECT 1 FROM external_cache_reuse WHERE run_id=%s",(consumer,)).fetchone()
        assert not c.execute("SELECT 1 FROM brief_export_content WHERE export_id=%s",(saved['id'],)).fetchone()
