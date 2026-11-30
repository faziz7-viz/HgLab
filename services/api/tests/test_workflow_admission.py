from uuid import uuid4
import pytest

from test_hybrid_service import hybrid, prepared
from test_context_service import context
from app.workflows.service import ReviewService, ReviewError


def test_admission_idempotency_freezes_registry_and_profile(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    service = ReviewService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    body = {'question':'Illustrative question', 'corpus_snapshot_id':snapshot['id'], 'filters':{},
            'include_open_targets':False, 'profile_id':'papers-m11-v1'}
    key = uuid4()
    first = service.admit(body, key)
    with service.store.connect() as c:
        dataset = service.store.research_dataset(c)
        service.store.append_record(c, dataset['id'], None, None, 'study',
            {'label':'Illustrative', 'design':None, 'identity_basis':None, 'potential_duplicate_ids':[]}, [], False)
    second = service.admit(body, key)
    assert first['run_id'] == second['run_id']
    assert second['reused'] is True
    assert service.get(first['run_id'])['registry_revision'] == 0
    with pytest.raises(ReviewError, match='IDEMPOTENCY_CONFLICT'):
        service.admit({**body, 'question':'Changed question'}, key)


def test_legacy_budget_total_counts_workflow_envelope(hybrid):
    from app.context.budget import total
    _, _, _, snapshot = prepared(hybrid)
    service = ReviewService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    with service.store.connect() as c:
        before = total(c, hybrid.settings.workspace_id)
    service.admit({'question':'Illustrative question', 'corpus_snapshot_id':snapshot['id'], 'filters':{},
                   'include_open_targets':False, 'profile_id':'papers-m11-v1'}, uuid4())
    with service.store.connect() as c:
        after = total(c, hybrid.settings.workspace_id)
    assert after == pytest.approx(before + .25)


def test_two_nonterminal_slots_and_idempotent_retry(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    service = ReviewService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    body = {'question':'Illustrative question', 'corpus_snapshot_id':snapshot['id'], 'filters':{},
            'include_open_targets':False, 'profile_id':'papers-m11-v1'}
    key = uuid4()
    first = service.admit(body, key)
    service.admit(body, uuid4())
    assert service.admit(body, key)['run_id'] == first['run_id']
    with pytest.raises(ReviewError, match='RUN_CONCURRENCY_LIMIT'):
        service.admit(body, uuid4())


def test_queued_cancel_is_idempotent_and_releases_envelope(hybrid):
    from app.context.budget import total
    _, _, _, snapshot = prepared(hybrid)
    service = ReviewService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    body = {'question':'Illustrative question', 'corpus_snapshot_id':snapshot['id'], 'filters':{},
            'include_open_targets':False, 'profile_id':'papers-m11-v1'}
    with service.store.connect() as c:
        baseline = total(c, hybrid.settings.workspace_id)
    run_id = service.admit(body, uuid4())['run_id']
    assert service.cancel(run_id)['status'] == 'cancelled'
    assert service.cancel(run_id)['status'] == 'cancelled'
    with service.store.connect() as c:
        assert total(c, hybrid.settings.workspace_id) == pytest.approx(baseline)
        assert c.execute('SELECT state FROM review_jobs WHERE workspace_id=%s AND run_id=%s',
                         (hybrid.settings.workspace_id,run_id)).fetchone()['state'] == 'cancelled'


def test_admission_retry_reports_current_cancelled_status_without_new_envelope(hybrid):
    _, _, _, snapshot = prepared(hybrid)
    service = ReviewService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    body = {'question':'Illustrative question', 'corpus_snapshot_id':snapshot['id'], 'filters':{},
            'include_open_targets':False, 'profile_id':'papers-m11-v1'}
    key = uuid4()
    original = service.admit(body, key)
    service.cancel(original['run_id'])
    retried = service.admit(body, key)
    assert retried['status'] == 'cancelled'
    assert retried['run_id'] == original['run_id'] and retried['reused'] is True
    with service.store.connect() as c:
        assert c.execute('SELECT count(*) AS n FROM review_budget_envelopes WHERE workspace_id=%s',
                         (hybrid.settings.workspace_id,)).fetchone()['n'] == 1


def test_concurrent_workflow_admissions_share_legacy_daily_budget(context,hybrid):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from test_hybrid_service import ask
    from app.workflows.service import ReviewService,ReviewError
    _,_,_,snapshot=prepared(hybrid)
    source=context.create(ask(hybrid,snapshot)['id'],'Illustrative context',uuid4())
    service=ReviewService(hybrid.settings,hybrid=hybrid);service.initialize()
    with service.store.connect() as c:
        c.execute("INSERT INTO context_reservations(id,workspace_id,context_id,reserved_usd,state) VALUES(%s,%s,%s,4.7,'uncertain')",(uuid4(),hybrid.settings.workspace_id,source['id']))
    body={'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    barrier=Barrier(2)
    def admit(_):
        barrier.wait()
        try:return service.admit(body,uuid4())['status']
        except ReviewError as error:return str(error)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(admit,range(2)))
    assert sorted(results)==['DAILY_BUDGET_EXCEEDED','queued']
