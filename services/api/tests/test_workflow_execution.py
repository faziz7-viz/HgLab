"""Isolated PostgreSQL lifecycle checks; not the required live worker exercise."""
from uuid import uuid4

import pytest

from test_hybrid_service import hybrid, prepared


def admitted(hybrid):
    from app.workflows.execution import ExecutionService
    _, _, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    run_id = service.admit({'question':'Illustrative workflow lifecycle', 'corpus_snapshot_id':snapshot['id'],
                           'filters':{}, 'include_open_targets':False, 'profile_id':'papers-m11-v1'}, uuid4())['run_id']
    return service, run_id


def test_claim_is_exclusive_and_recovery_requires_explicit_resume(hybrid):
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        first = service.get(run_id)
        assert first['status'] == 'running'
        assert (first['deadline_at'] - first['execution_started_at']).total_seconds() == 120
        with pytest.raises(ReviewError, match='WORKER_OWNERSHIP_LOST'):
            with service.owned(run_id):
                pytest.fail('Second worker acquired active run')
        assert service.recover(run_id) is False
        lease.guard()
    assert service.recover(run_id) is True
    interrupted = service.get(run_id)
    assert interrupted['status'] == 'interrupted'
    with pytest.raises(ReviewError, match='RUN_NOT_RESUMABLE'):
        with service.owned(run_id):
            pytest.fail('Interrupted work was automatically dispatched')
    key = uuid4()
    service.resume(run_id, key)
    assert service.resume(run_id, key)['reused'] is True
    with service.owned(run_id) as lease:
        resumed = service.get(run_id)
        assert resumed['deadline_at'] == first['deadline_at']
        assert resumed['execution_started_at'] == first['execution_started_at']
        assert resumed['resume_count'] == 1


def test_cancel_prevents_next_stage_and_cannot_resurrect(hybrid):
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        service.cancel(run_id)
        with pytest.raises(ReviewError, match='CANCEL_REQUESTED'): lease.guard()
        service.finish(lease, 'cancelled')
    with pytest.raises(ReviewError, match='RUN_NOT_RESUMABLE'):
        service.resume(run_id, uuid4())
    assert service.get(run_id)['status'] == 'cancelled'


def test_deadline_expiry_never_resets_after_recovery(hybrid):
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id):
        with service.store.connect() as c:
            c.execute("UPDATE review_runs SET execution_started_at=now()-interval '121 seconds',deadline_at=now()-interval '1 second' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,run_id))
    assert service.recover(run_id)
    assert service.get(run_id)['status'] == 'failed'
    assert service.get(run_id)['error_code'] == 'RUN_DEADLINE_EXCEEDED'
    with pytest.raises(ReviewError, match='RUN_NOT_RESUMABLE'): service.resume(run_id, uuid4())


def test_budget_transfer_never_double_counts_and_uncertainty_is_retained(hybrid):
    from app.context.budget import total
    service, run_id = admitted(hybrid)
    with service.store.connect() as c: initial = total(c,hybrid.settings.workspace_id)
    with service.owned(run_id) as lease:
        service.reserve_call(lease, 'extract', 1, .039)
        service.reserve_call(lease, 'extract', 1, .039)
        with service.store.connect() as c:
            assert total(c,hybrid.settings.workspace_id) == pytest.approx(initial)
        service.settle_call(lease, 'extract', 1, .003)
        with service.store.connect() as c:
            assert total(c,hybrid.settings.workspace_id) == pytest.approx(initial)
        service.reserve_call(lease, 'draft', 1, .039)
        service.finish(lease, 'failed', 'PROVIDER_OUTCOME_UNKNOWN')
    with service.store.connect() as c:
        assert total(c,hybrid.settings.workspace_id) == pytest.approx(initial-.25+.003+.039)
        call = c.execute("SELECT * FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation='draft'",(hybrid.settings.workspace_id,run_id)).fetchone()
        assert call['actual_usd'] is None and float(call['reserved_usd']) == .039


def test_fencing_change_prevents_work_and_submitted_response_gap_blocks_resume(hybrid):
    from app.workflows.service import ReviewError
    from app.workflows.journal import CallJournal
    service, run_id = admitted(hybrid)
    journal = CallJournal(hybrid.settings);journal.initialize()
    with service.owned(run_id) as lease:
        with service.store.connect() as c:
            c.execute('UPDATE review_runs SET owner_token=%s WHERE workspace_id=%s AND id=%s',(uuid4(),hybrid.settings.workspace_id,run_id))
        with pytest.raises(ReviewError, match='WORKER_OWNERSHIP_LOST'): lease.guard()
        with service.store.connect() as c:
            c.execute("INSERT INTO review_call_journal(workspace_id,run_id,operation,revision,request_hash,state) VALUES(%s,%s,'extract',1,%s,'submitted')",(hybrid.settings.workspace_id,run_id,'a'*64))
    assert service.recover(run_id)
    assert service.get(run_id)['error_code'] == 'PROVIDER_OUTCOME_UNKNOWN'
    with pytest.raises(ReviewError, match='RUN_NOT_RESUMABLE'): service.resume(run_id,uuid4())


def test_guard_rejects_removed_source_before_any_egress(hybrid):
    from app.workflows.execution import ExecutionService
    from app.workflows.service import ReviewError
    document, _, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    run_id = service.admit({'question':'Illustrative guard', 'corpus_snapshot_id':snapshot['id'],
                            'filters':{}, 'include_open_targets':False, 'profile_id':'papers-m11-v1'}, uuid4())['run_id']
    with service.owned(run_id) as lease:
        lease.guard()
        with service.store.connect() as c:
            c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,document))
        with pytest.raises(ReviewError, match='SNAPSHOT_REVOKED'):
            lease.guard()


def test_guard_rejects_mutated_frozen_profile(hybrid):
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        with service.store.connect() as c:
            c.execute("UPDATE review_runs SET configuration_hash=%s WHERE workspace_id=%s AND id=%s",('0'*64,hybrid.settings.workspace_id,run_id))
        with pytest.raises(ReviewError, match='CONFIGURATION_MISMATCH'):
            lease.guard()


def test_paid_call_replays_received_bytes_and_reserves_once(hybrid):
    from app.context.budget import total
    service, run_id = admitted(hybrid)
    calls = []
    with service.store.connect() as c:
        initial = total(c, hybrid.settings.workspace_id)
    with service.owned(run_id) as lease:
        def provider(timeout):
            calls.append(timeout)
            return b'{"example":true}'
        assert service.invoke_raw_once(lease, 'extract', 1, 'a'*64, provider) == b'{"example":true}'
        assert service.invoke_raw_once(lease, 'extract', 1, 'a'*64, provider) == b'{"example":true}'
        assert len(calls) == 1 and 0 < calls[0] <= 20
        with service.store.connect() as c:
            assert total(c, hybrid.settings.workspace_id) == pytest.approx(initial)


def test_cancel_during_call_persists_response_and_prevents_next_egress(hybrid):
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        def provider(timeout):
            service.cancel(run_id)
            return b'{"example":true}'
        with pytest.raises(ReviewError, match='CANCEL_REQUESTED'):
            service.invoke_raw_once(lease, 'extract', 1, 'a'*64, provider)
        with service.store.connect() as c:
            row = c.execute("SELECT state FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND operation='extract'", (hybrid.settings.workspace_id,run_id)).fetchone()
            assert row['state'] == 'received'
        with pytest.raises(ReviewError, match='CANCEL_REQUESTED'):
            service.invoke_raw_once(lease, 'draft', 1, 'b'*64, lambda _: pytest.fail('unexpected egress'))


def test_failed_egress_is_unknown_and_cannot_resume(hybrid):
    from app.workflows.journal import OutcomeUnknown
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        with pytest.raises(RuntimeError):
            service.invoke_raw_once(lease, 'extract', 1, 'a'*64, lambda _: (_ for _ in ()).throw(RuntimeError()))
        with pytest.raises(OutcomeUnknown):
            service.invoke_raw_once(lease, 'extract', 1, 'a'*64, lambda _: pytest.fail('reissued'))
    assert service.recover(run_id)
    assert service.get(run_id)['error_code'] == 'PROVIDER_OUTCOME_UNKNOWN'
    with pytest.raises(ReviewError, match='RUN_NOT_RESUMABLE'):
        service.resume(run_id, uuid4())


def test_received_response_replays_near_deadline_without_new_egress(hybrid):
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        service.invoke_raw_once(lease, 'extract', 1, 'a'*64, lambda _: b'{}')
        with service.store.connect() as c:
            c.execute("UPDATE review_runs SET deadline_at=now()+interval '5 seconds' WHERE workspace_id=%s AND id=%s", (hybrid.settings.workspace_id,run_id))
        assert service.invoke_raw_once(lease, 'extract', 1, 'a'*64, lambda _: pytest.fail('reissued')) == b'{}'


def test_completed_stage_reuses_immutable_result_and_rejects_changed_input(hybrid):
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        saved = service.complete_stage(lease,'extract_evidence',1,'a'*64,{'records':[]})
        replay = service.complete_stage(lease,'extract_evidence',1,'a'*64,{'records':[]})
        assert saved == replay
        assert service.load_stage(lease,'extract_evidence',1,'a'*64) == saved
        with pytest.raises(ReviewError, match='CONFIGURATION_MISMATCH'):
            service.load_stage(lease,'extract_evidence',1,'b'*64)
        with pytest.raises(ReviewError, match='CONFIGURATION_MISMATCH'):
            service.complete_stage(lease,'extract_evidence',1,'a'*64,{'records':['changed']})


def test_source_withdrawal_during_call_purges_saved_private_response(hybrid):
    from app.workflows.execution import ExecutionService
    from app.workflows.service import ReviewError
    document, _, _, snapshot = prepared(hybrid)
    service = ExecutionService(hybrid.settings, hybrid=hybrid)
    service.initialize()
    run_id = service.admit({'question':'Illustrative guard', 'corpus_snapshot_id':snapshot['id'],
                            'filters':{}, 'include_open_targets':False, 'profile_id':'papers-m11-v1'}, uuid4())['run_id']
    with service.owned(run_id) as lease:
        service.complete_stage(lease,'extract_evidence',1,'b'*64,{'text':'SENSITIVE_SENTINEL'})
        def provider(_):
            with service.store.connect() as c:
                c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,document))
            return b'SENSITIVE_SENTINEL'
        with pytest.raises(ReviewError, match='SNAPSHOT_REVOKED'):
            service.invoke_raw_once(lease,'extract',1,'a'*64,provider)
        with service.store.connect() as c:
            rows=c.execute('SELECT response FROM review_call_journal WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchall()
            stages=c.execute('SELECT payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchall()
        import base64
        assert base64.b64encode(b'SENSITIVE_SENTINEL').decode() not in str(rows)
        assert not stages


def test_late_stage_cannot_restore_payload_after_source_purge(hybrid, monkeypatch):
    from app.workflows.service import ReviewError
    service, run_id = admitted(hybrid)
    with service.owned(run_id) as lease:
        service.purge_source_artifacts(lease.run_id)
        monkeypatch.setattr(lease, 'guard', lambda *args: 30)
        with pytest.raises(ReviewError, match='SNAPSHOT_REVOKED'):
            service.complete_stage(lease,'extract_evidence',1,'a'*64,{'text':'SENSITIVE_SENTINEL'})


def test_cancel_interrupted_releases_slot_without_erasing_uncertain_charge(hybrid):
    from app.context.budget import total
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        service.reserve_call(lease,'extract',1,.039)
    assert service.recover(run_id)
    assert service.get(run_id)['status']=='interrupted'
    assert service.cancel(run_id)['status']=='cancelled'
    assert service.cancel(run_id)['status']=='cancelled'
    with service.store.connect() as c:
        envelope=c.execute('SELECT remaining_usd FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()
        hold=c.execute('SELECT reserved_usd,actual_usd FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()
        assert envelope['remaining_usd']==0 and float(hold['reserved_usd'])==pytest.approx(.039) and hold['actual_usd'] is None
    body={'question':'Another question','corpus_snapshot_id':str(service.get(run_id)['corpus_snapshot_id']), 'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    assert service.admit(body,uuid4())['status']=='queued'


@pytest.mark.parametrize('path',['claim','recovery'])
def test_expired_resumed_queue_terminalizes_and_releases_slot(hybrid,path):
    from app.workflows.service import ReviewError
    service,run_id=admitted(hybrid)
    with service.owned(run_id): pass
    assert service.recover(run_id)
    service.resume(run_id,uuid4())
    with service.store.connect() as c:
        c.execute("UPDATE review_runs SET deadline_at=now()-interval '1 second' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,run_id))
    if path=='claim':
        with pytest.raises(ReviewError,match='RUN_DEADLINE_EXCEEDED'):
            with service.owned(run_id): pytest.fail('expired run claimed')
    else:
        assert service.recover(run_id)
        assert not service.recover(run_id)
    row=service.get(run_id)
    assert row['status']=='failed' and row['error_code']=='RUN_DEADLINE_EXCEEDED' and row['finished_at']
    with service.store.connect() as c:
        envelope=c.execute('SELECT remaining_usd FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()
        assert envelope['remaining_usd']==0
    body={'question':'Another question','corpus_snapshot_id':str(row['corpus_snapshot_id']),'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'}
    assert service.admit(body,uuid4())['status']=='queued'


def test_finish_cannot_complete_with_unknown_provider_outcome(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        with pytest.raises(RuntimeError):
            service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _: (_ for _ in ()).throw(RuntimeError()))
        service.finish(lease,'completed')
    row=service.get(run_id)
    assert row['status']=='failed' and row['error_code']=='PROVIDER_OUTCOME_UNKNOWN'


def test_finish_cannot_complete_after_deadline(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        with service.store.connect() as c:
            c.execute("UPDATE review_runs SET deadline_at=now()-interval '1 second' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,run_id))
        service.finish(lease,'completed')
    row=service.get(run_id)
    assert row['status']=='failed' and row['error_code']=='RUN_DEADLINE_EXCEEDED'


def test_finish_cancel_has_precedence_over_unknown(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        with pytest.raises(RuntimeError):
            service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _: (_ for _ in ()).throw(RuntimeError()))
        service.cancel(run_id)
        service.finish(lease,'completed')
    row=service.get(run_id)
    assert row['status']=='cancelled' and row['error_code']=='PROVIDER_OUTCOME_UNKNOWN'


def test_finish_revalidates_withdrawn_source_before_terminal_success(hybrid):
    from app.workflows.execution import ExecutionService
    document,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative guard','corpus_snapshot_id':snapshot['id'],'filters':{},
                          'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        with service.store.connect() as c:
            c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,document))
        service.finish(lease,'completed')
    row=service.get(run_id)
    assert row['status']=='failed' and row['error_code']=='SNAPSHOT_REVOKED'


def test_expired_interrupted_run_terminalizes_without_resume(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id): pass
    assert service.recover(run_id)
    with service.store.connect() as c:
        c.execute("UPDATE review_runs SET deadline_at=now()-interval '1 second' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,run_id))
    assert service.recover(run_id)
    assert not service.recover(run_id)
    row=service.get(run_id)
    assert row['status']=='failed' and row['error_code']=='RUN_DEADLINE_EXCEEDED'
    with service.store.connect() as c:
        assert c.execute('SELECT remaining_usd FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()['remaining_usd']==0


def test_finish_refuses_when_owner_session_is_lost(hybrid):
    from app.workflows.service import ReviewError
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        lease.connection.close()
        with pytest.raises(ReviewError,match='WORKER_OWNERSHIP_LOST'):
            service.finish(lease,'failed','INTERNAL_ERROR')
        assert service.get(run_id)['status']=='running'
    assert service.recover(run_id)
    assert service.get(run_id)['status']=='interrupted'


def test_guard_and_finish_refuse_dropped_advisory_lock(hybrid):
    from app.workflows.service import ReviewError
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        key=f'{hybrid.settings.workspace_id}:review:{run_id}'
        assert lease.connection.execute('SELECT pg_advisory_unlock(hashtext(%s)) AS released',(key,)).fetchone()['released']
        lease.connection.commit()
        with pytest.raises(ReviewError,match='WORKER_OWNERSHIP_LOST'): lease.guard()
        with pytest.raises(ReviewError,match='WORKER_OWNERSHIP_LOST'): service.finish(lease,'failed','INTERNAL_ERROR')


def test_unknown_embedding_blocks_same_request_from_another_run(hybrid):
    from app.workflows.journal import OutcomeUnknown
    service,first=admitted(hybrid)
    row=service.get(first)
    second=service.admit({'question':row['input']['normalized_question'],'corpus_snapshot_id':str(row['corpus_snapshot_id']),
                          'filters':row['input']['filters'],'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(first) as lease:
        with pytest.raises(RuntimeError):
            service.invoke_raw_once(lease,'embedding',1,'a'*64,lambda _: (_ for _ in ()).throw(RuntimeError()))
    with service.owned(second) as lease:
        with pytest.raises(OutcomeUnknown):
            service.invoke_raw_once(lease,'embedding',1,'a'*64,lambda _: pytest.fail('duplicate uncertain embedding'))


def test_insufficient_terminal_without_draft_has_insufficient_answer(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:service.finish(lease,'insufficient')
    assert service.get(run_id)['answer_status']=='insufficient'


def test_stage_and_terminal_events_are_monotonic_and_terminal_once(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        service.begin_stage(lease,'validate_scope',1)
        service.begin_stage(lease,'validate_scope',1)
        service.end_stage(lease,'validate_scope',1)
        service.end_stage(lease,'validate_scope',1)
        service.finish(lease,'insufficient')
    events=service.events(run_id,0)
    assert [e['seq'] for e in events]==list(range(1,len(events)+1))
    assert [e['type'] for e in events]==['stage_started','stage_completed','completed']
    assert service.events(run_id,1)==events[1:]


def test_execution_accounting_accumulates_active_intervals_only(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id):
        with service.store.connect() as c:
            c.execute("UPDATE review_runs SET owner_started_at=now()-interval '2 seconds' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,run_id))
    service.recover(run_id)
    first=service.get(run_id)
    assert 2000<=first['execution_ms']<10000 and first['owner_started_at'] is None
    service.resume(run_id,uuid4())
    with service.owned(run_id):
        with service.store.connect() as c:
            c.execute("UPDATE review_runs SET owner_started_at=now()-interval '1 second' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,run_id))
    service.recover(run_id)
    second=service.get(run_id)
    assert second['execution_ms']>=first['execution_ms']+1000


def test_status_is_safe_closed_and_tracks_durable_events(hybrid):
    service,run_id=admitted(hybrid)
    queued=service.view(run_id)
    import os, json
    if os.getenv('M11_STATUS_EXPORT'):
        from pathlib import Path
        Path(os.environ['M11_STATUS_EXPORT']).write_text(json.dumps(queued,ensure_ascii=False))
    assert queued['status']=='queued' and queued['answer_status']=='pending' and queued['progress']['stage_count']==17
    assert 'Illustrative workflow lifecycle' not in str(queued)
    with service.owned(run_id) as lease:
        service.begin_stage(lease,'validate_scope',1);service.end_stage(lease,'validate_scope',1)
        running=service.view(run_id)
        assert running['status']=='running' and running['progress']['completed_stages']==['validate_scope']
        assert running['progress']['last_event_seq']==2 and running['remaining_ms']<=120000
        service.finish(lease,'insufficient')
    done=service.view(run_id)
    assert done['status']=='insufficient' and done['answer_status']=='insufficient' and done['finished_at'] is not None
    assert done['progress']['last_event_seq']==3 and done['resume_allowed'] is False


def test_trace_id_is_persistent_from_admission(hybrid):
    service,run_id=admitted(hybrid)
    trace=service.view(run_id)['trace']['id']
    with service.owned(run_id):
        assert service.view(run_id)['trace']['id']==trace


def test_received_unparsed_hold_remains_resumable_without_uncertain_egress(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _:b'{}')
    assert service.recover(run_id)
    view=service.view(run_id)
    assert view['resume_allowed'] and not view['usage']['uncertain'] and view['usage']['uncertain_usd']==0
    assert view['usage']['reserved_usd']>=.039


def test_terminal_error_never_exposes_untrusted_exception_text(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:service.finish(lease,'failed','PRIVATE_SECRET_SENTINEL')
    view=service.view(run_id);events=service.events(run_id)
    assert view['error']['code']=='INTERNAL_ERROR'
    assert 'PRIVATE_SECRET_SENTINEL' not in str(view)+str(events)


def test_document_removal_purges_workflow_private_rows_without_a_running_worker(hybrid):
    import base64
    from app.workflows.execution import ExecutionService
    document,_,_,snapshot=prepared(hybrid);service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    run_id=service.admit({'question':'Illustrative guard','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())['run_id']
    with service.owned(run_id) as lease:
        service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _:b'SENSITIVE_SENTINEL')
        service.complete_stage(lease,'extract_evidence',1,'b'*64,{'text':'SENSITIVE_SENTINEL'})
    with service.store.connect() as c:
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,document))
    with service.store.connect() as c:
        run=c.execute('SELECT source_revoked_at FROM review_runs WHERE workspace_id=%s AND id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()
        rows=c.execute('SELECT response FROM review_call_journal WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchall()
        stages=c.execute('SELECT payload FROM review_stage_results WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchall()
    assert run['source_revoked_at'] is not None and not stages
    assert base64.b64encode(b'SENSITIVE_SENTINEL').decode() not in str(rows)


def test_removal_proactively_clears_dependent_search_result(hybrid):
    from test_hybrid_service import ask
    from app.workflows.execution import ExecutionService
    document,_,_,snapshot=prepared(hybrid);search=ask(hybrid,snapshot)
    service=ExecutionService(hybrid.settings,hybrid=hybrid);service.initialize()
    service.admit({'question':'Illustrative context','corpus_snapshot_id':snapshot['id'],'filters':{},'include_open_targets':False,'profile_id':'papers-m11-v1'},uuid4())
    with service.store.connect() as c:
        c.execute("UPDATE documents SET state='removed' WHERE workspace_id=%s AND id=%s",(hybrid.settings.workspace_id,document))
    with service.store.connect() as c:
        saved=c.execute('SELECT result FROM hybrid_searches WHERE workspace_id=%s AND id=%s',(hybrid.settings.workspace_id,search['id'])).fetchone()
    assert saved['result'] is None


def test_journal_records_real_submission_and_receipt_times(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _:b'{}')
        with service.store.connect() as c:
            first=c.execute("SELECT submitted_at,received_at FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND operation='extract'",(hybrid.settings.workspace_id,run_id)).fetchone()
        service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _:pytest.fail('reissued'))
        with service.store.connect() as c:
            second=c.execute("SELECT submitted_at,received_at FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND operation='extract'",(hybrid.settings.workspace_id,run_id)).fetchone()
    assert first==second and first['submitted_at']<=first['received_at']


def test_database_failure_after_provider_acceptance_retains_unknown_hold(hybrid,monkeypatch):
    from contextlib import contextmanager
    import psycopg
    service,run_id=admitted(hybrid)
    original=service.store.connect;calls=[]
    class Proxy:
        def __init__(self,connection):self.connection=connection
        def execute(self,query,*args,**kwargs):
            if isinstance(query,str) and "UPDATE review_call_journal SET state='received'" in query:
                raise psycopg.OperationalError('fixture database failure')
            return self.connection.execute(query,*args,**kwargs)
    @contextmanager
    def failing():
        with original() as connection:yield Proxy(connection)
    with service.owned(run_id) as lease:
        monkeypatch.setattr(service.store,'connect',failing)
        with pytest.raises(psycopg.OperationalError):
            service.invoke_raw_once(lease,'extract',1,'a'*64,lambda _:calls.append(1) or b'{}')
        monkeypatch.setattr(service.store,'connect',original)
    assert service.recover(run_id)
    assert service.get(run_id)['error_code']=='PROVIDER_OUTCOME_UNKNOWN' and calls==[1]
    with service.store.connect() as c:
        hold=c.execute("SELECT reserved_usd,actual_usd FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation='extract'",(hybrid.settings.workspace_id,run_id)).fetchone()
    assert float(hold['reserved_usd'])==pytest.approx(.039) and hold['actual_usd'] is None


def test_envelope_transfer_keeps_original_utc_admission_day(hybrid):
    service,run_id=admitted(hybrid)
    with service.store.connect() as c:
        original=c.execute("UPDATE review_budget_envelopes SET admission_day=(now() AT TIME ZONE 'UTC')::date-1 WHERE workspace_id=%s AND run_id=%s RETURNING admission_day",(hybrid.settings.workspace_id,run_id)).fetchone()['admission_day']
    with service.owned(run_id) as lease:
        service.reserve_call(lease,'extract',1,.039)
        with service.store.connect() as c:
            transferred=c.execute("SELECT admission_day FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation='extract'",(hybrid.settings.workspace_id,run_id)).fetchone()['admission_day']
            count=c.execute('SELECT count(*) AS n FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s',(hybrid.settings.workspace_id,run_id)).fetchone()['n']
    assert transferred==original and count==1


def test_repair_budget_skip_is_visible_as_warning_and_limitation(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        service.skip_stages(lease,['repair','recheck'],'REPAIR_BUDGET_UNAVAILABLE')
        view=service.view(run_id)
    assert 'REPAIR_BUDGET_UNAVAILABLE' in view['limitations']
    assert any(w['code']=='REPAIR_BUDGET_UNAVAILABLE' for w in view['warnings'])


def test_interruption_records_nonterminal_warning_and_resume_reuses_run(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id):pass
    assert service.recover(run_id)
    events=service.events(run_id)
    assert len(events)==1 and events[0]['type']=='warning' and events[0]['code']=='WORKER_INTERRUPTED'
    assert events[0]['status']=='interrupted'
    service.resume(run_id,uuid4())
    assert service.get(run_id)['status']=='queued'


def test_finalize_trace_stage_ends_at_terminal_transaction_boundary(hybrid):
    service,run_id=admitted(hybrid)
    with service.owned(run_id) as lease:
        service.begin_stage(lease,'finalize',1)
        service.finish(lease,'insufficient')
    with service.store.connect() as c:
        row=c.execute("SELECT r.finished_at,a.completed_at FROM review_runs r JOIN review_stage_attempts a ON a.workspace_id=r.workspace_id AND a.run_id=r.id WHERE r.workspace_id=%s AND r.id=%s AND a.stage='finalize'",(hybrid.settings.workspace_id,run_id)).fetchone()
    assert row['completed_at']==row['finished_at']
