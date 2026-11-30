"""Private insert-once attempt journal and guarded public projection."""
from uuid import UUID

from psycopg.types.json import Jsonb

from app.integrations.open_targets.contracts import EVIDENCE_QUERY, LABEL_QUERY, digest
from app.registry.counting import count_members
from app.retrieval.providers import RetrievalError
from app.workflows.service import ReviewError,append_event
from .contracts import CONTRACT_SHA256, ENRICHED, ExternalContext
from .service import context_id, freeze_with_pagination


def owner(c, workspace, rid, token):
    row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(workspace,rid)).fetchone()
    if not row or row['profile']['id'] != ENRICHED or row['status'] != 'running' or row['owner_token'] != UUID(str(token)):
        raise ReviewError('WORKER_OWNERSHIP_LOST')
    # A child uses a different PostgreSQL connection. Require the worker's
    # advisory lock as well as its token before admitting further egress.
    key=f'{workspace}:review:{rid}'
    held=c.execute("""SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND granted AND objsubid=1
        AND database=(SELECT oid FROM pg_database WHERE datname=current_database())
        AND classid=(CASE WHEN hashtext(%s)<0 THEN 4294967295 ELSE 0 END)::oid
        AND objid=(hashtext(%s)::bigint & 4294967295)::oid) AS held""",(key,key)).fetchone()['held']
    if not held:
        raise ReviewError('WORKER_OWNERSHIP_LOST')
    if row['source_revoked_at'] or row.get('metadata_stale_at'):
        raise ReviewError('SNAPSHOT_REVOKED')
    if row['cancel_requested_at']:
        raise ReviewError('CANCEL_REQUESTED')
    return row


def record_stage(c,run,*,complete=False):
    args=(run['workspace_id'],run['id'])
    c.execute("INSERT INTO review_stage_attempts(workspace_id,run_id,stage,revision) VALUES(%s,%s,'query_open_targets',1) ON CONFLICT DO NOTHING",args)
    append_event(c,*args,'stage_started','running',stage='query_open_targets',stage_status='running')
    if complete:
        c.execute("UPDATE review_stage_attempts SET active=false,stage_status='succeeded',completed_at=COALESCE(completed_at,statement_timestamp()) "
                  "WHERE workspace_id=%s AND run_id=%s AND stage='query_open_targets' AND revision=1",args)
        append_event(c,*args,'stage_completed','running',stage='query_open_targets',stage_status='succeeded')


def admit_attempt(lease):
    workspace = lease.service.settings.workspace_id
    with lease.service.store.connect() as c:
        row = owner(c,workspace,lease.run_id,lease.token)
        record_stage(c,row)
        request = row['input']['external_scope']
        inserted = c.execute('INSERT INTO external_attempts(workspace_id,run_id,id,request,owner_token) '
            'VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id',
            (workspace,lease.run_id,context_id(lease.run_id),Jsonb(request),lease.token)).fetchone()
        if inserted:
            return str(inserted['id']),True
        attempt = c.execute('SELECT id,request FROM external_attempts WHERE workspace_id=%s AND run_id=%s',
                            (workspace,lease.run_id)).fetchone()
        if request != attempt['request']:
            raise ReviewError('CONFIGURATION_MISMATCH')
        return str(attempt['id']),False


def save_event(store, rid, token, kind, payload):
    with store.connect() as c:
        workspace = store._workspace
        owner(c,workspace,rid,token)
        attempt = c.execute('SELECT owner_token FROM external_attempts WHERE workspace_id=%s AND run_id=%s',
                            (workspace,rid)).fetchone()
        if not attempt or attempt['owner_token'] != UUID(str(token)):
            raise ReviewError('WORKER_OWNERSHIP_LOST')
        ordinal = payload.get('index',0)
        c.execute('INSERT INTO external_attempt_events(workspace_id,run_id,kind,ordinal,payload) VALUES(%s,%s,%s,%s,%s)',
                  (workspace,rid,kind,ordinal,Jsonb(payload)))


def _locked_sources(c,workspace,ids):
    rows = c.execute('SELECT id,state FROM documents WHERE workspace_id=%s AND id=ANY(%s) ORDER BY id FOR SHARE',
                     (workspace, list(ids))).fetchall()
    if len(rows) != len(ids) or any(row['state']=='removed' for row in rows):
        raise ReviewError('SNAPSHOT_REVOKED')


def read_context(c, run, service):
    if run['profile']['id'] != ENRICHED or run['source_revoked_at'] or run.get('metadata_stale_at'):
        return None
    args=(run['workspace_id'],run['id'])
    data=c.execute("SELECT x.* FROM external_contexts x JOIN review_runs r ON (r.workspace_id,r.id)=(x.workspace_id,x.run_id) "
                   "JOIN hybrid_snapshot_states s ON (s.workspace_id,s.snapshot_id)=(r.workspace_id,r.corpus_snapshot_id) "
                   "WHERE x.workspace_id=%s AND x.run_id=%s AND r.source_revoked_at IS NULL AND r.metadata_stale_at IS NULL AND s.status='ready'",args).fetchone()
    if not data:
        data=c.execute("SELECT f.* FROM external_fallbacks f JOIN review_stage_attempts a ON "
                       "(a.workspace_id,a.run_id)=(f.workspace_id,f.run_id) WHERE f.workspace_id=%s AND f.run_id=%s "
                       "AND a.stage='query_open_targets' AND a.completed_at IS NOT NULL",args).fetchone()
        if not data:
            return None
    deps=c.execute('SELECT document_id FROM external_dependencies WHERE workspace_id=%s AND run_id=%s',args).fetchall()
    try:
        _locked_sources(c,args[0],[d['document_id'] for d in deps])
    except ReviewError:
        return None
    try:
        service.validate_read_pins(run)
        if any(publication['study_ids'] for rec in data['payload']['records'] for publication in rec['publications']):
            from app.registry.service import RegistryService
            RegistryService(service.settings)._snapshot_detail(c,run['registry_snapshot_id'])
    except (ReviewError,RetrievalError):
        return None
    # A withdrawal may have completed while the source locks were being acquired.
    if not c.execute('SELECT id FROM review_runs WHERE workspace_id=%s AND id=%s AND source_revoked_at IS NULL AND metadata_stale_at IS NULL',args).fetchone():
        return None
    value=ExternalContext.model_validate(data['payload'])
    if (value.id,value.workspace_id,value.run_id,value.payload_sha256,value.request.model_dump()) != (
            str(data['id']),str(args[0]),str(args[1]),data['payload_sha256'],run['input']['external_scope']):
        raise ReviewError('CONFIGURATION_MISMATCH')
    return value.model_dump()


def closed_journal(events):
    """Only a fully paired live acquisition can supply receipts to another run."""
    kinds = [event['kind'] for event in events]
    if kinds.count('started') != 1 or 'failed' in kinds or 'rejected' in kinds:
        return False

    requests = {'submitted': [], 'received': []}
    for event in events:
        if event['kind'] in requests:
            payload = event['payload']
            requests[event['kind']].append((payload.get('index'), payload.get('request_sha256'), payload.get('request')))
    return bool(requests['submitted']) and requests['submitted'] == requests['received']


def cache_key(run):
    return digest({
        'release_policy': 'durable-observation-v1',
        'contract': CONTRACT_SHA256, 'templates': [LABEL_QUERY, EVIDENCE_QUERY],
        'request': run['request_hash'], 'configuration': run['configuration_hash'],
        'registry': run['registry_hash'], 'scope': run['scope'],
    })


def cache_origin(c, run, hours):
    if not hours:
        return None
    return c.execute("""
        SELECT r.* FROM external_cache_origins x
        JOIN review_runs r ON (r.workspace_id,r.id)=(x.workspace_id,x.run_id)
        JOIN external_cache_release_state h ON (h.workspace_id,h.contract_sha256)=(x.workspace_id,x.contract_sha256)
        WHERE x.workspace_id=%s AND x.cache_key=%s AND r.source_revoked_at IS NULL AND r.metadata_stale_at IS NULL
          AND r.status IN ('completed','degraded','insufficient')
          AND x.retrieved_at <= statement_timestamp()
          AND extract(epoch FROM statement_timestamp()-x.retrieved_at) < %s
          AND h.release_fingerprint=external_release_fingerprint(x.release)
          AND x.retrieved_at <= h.observed_at
          AND (h.last_differing_at IS NULL OR x.retrieved_at > h.last_differing_at)
        ORDER BY x.retrieved_at DESC, x.run_id LIMIT 1""",
        (run['workspace_id'],cache_key(run),hours*3600)).fetchone()


def publish(lease, identity, interruption, *, try_cache=False):
    from app.briefs.service import BriefError,source_dependencies
    from app.registry.service import RegistryService
    from app.graph.deadline import bounded_local_seconds,source_phase
    service=lease.service
    workspace=service.settings.workspace_id
    run=service.get(lease.run_id)
    with service.store.connect() as c, source_phase():
        args=(workspace,lease.run_id)
        hours=service.settings.external_context_cache_hours
        origin=cache_origin(c,run,hours) if try_cache else None
        if try_cache and origin is None:
            return None
        original=read_context(c,origin,service) if origin else None
        if origin and not original:
            return None
        existing=read_context(c,run,service)
        if existing:
            return existing['id']
        pinned=run['scope']['parent']['members']
        corpus_docs=sorted({UUID(m['document_id']) for m in pinned})
        deps,records,origins=corpus_docs,[],[]
        registry_snapshot=c.execute('SELECT payload FROM registry_snapshots WHERE workspace_id=%s AND id=%s',
                                    (workspace,run['registry_snapshot_id'])).fetchone()
        if registry_snapshot and registry_snapshot['payload']['document_study_link_revision_ids']:
            # Registry links are optional. A stale or oversized outside source
            # cannot block exact PMID reconciliation or the paper workflow.
            try:
                with c.transaction(), bounded_local_seconds(4):
                    candidates,source_snapshots=source_dependencies(c,workspace,run)
                    _locked_sources(c,workspace,candidates)
                    detail=RegistryService(service.settings)._snapshot_detail(c,run['registry_snapshot_id'])
                deps,records,origins=candidates,detail['records'],source_snapshots
            except (BriefError,ReviewError,RetrievalError,TimeoutError):
                pass
        _locked_sources(c,workspace,deps)
        service.validate_pins(run)
        run=owner(c,workspace,lease.run_id,lease.token)
        snapshot=c.execute('SELECT status FROM hybrid_snapshot_states WHERE workspace_id=%s AND snapshot_id=%s FOR SHARE',
                           (workspace,run['corpus_snapshot_id'])).fetchone()
        if not snapshot or snapshot['status']!='ready':
            raise ReviewError('SNAPSHOT_REVOKED')
        revisions=[UUID(x['metadata_revision_id']) for x in pinned]
        metadata=c.execute('SELECT id,document_id,metadata FROM document_metadata_revisions WHERE workspace_id=%s AND id=ANY(%s)',
                           (workspace,revisions)).fetchall()
        by_id={str(x['id']):x for x in metadata}
        members=[]
        for member in pinned:
            meta=by_id[member['metadata_revision_id']]
            doc=member['document_id']
            if str(meta['document_id'])!=doc:
                raise ReviewError('CONFIGURATION_MISMATCH')
            members.append(dict(document_id=doc,metadata_revision_id=str(meta['id']),pmid=meta['metadata'].get('pmid'),
                                study_ids=count_members(records,[doc])['identified_studies']['member_ids']))
        events=c.execute("SELECT kind,payload FROM external_attempt_events WHERE workspace_id=%s AND run_id=%s "
                         "ORDER BY ordinal",(workspace,origin['id'] if origin else lease.run_id)).fetchall()
        receipts=[e['payload'] for e in events if e['kind']=='received']
        rejection=next((e['payload'] for e in events if e['kind']=='rejected'),None)
        value,pagination=freeze_with_pagination(identity,str(workspace),str(lease.run_id),run['input']['external_scope'],run['input']['filters'],
                     receipts,members=members,interruption=interruption,rejection=rejection)
        has_links=any(p['study_ids'] for record in value['records'] for p in record['publications'])
        if not has_links:
            deps,origins=corpus_docs,[]
        if origins:
            states=c.execute('SELECT status FROM hybrid_snapshot_states WHERE workspace_id=%s AND snapshot_id=ANY(%s) '
                             'ORDER BY snapshot_id FOR SHARE',(workspace,origins)).fetchall()
            if len(states)!=len(origins) or any(s['status']!='ready' for s in states):
                raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
        reusable=(interruption is None and rejection is None and value['error_code'] is None
                  and pagination in ('COMPLETE','PAGE_LIMIT') and closed_journal(events))
        if reusable:
            # Order release observations and the final reuse decision across this workspace.
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{workspace}:open-targets:release',))
        if origin:
            if not reusable or any(value[k] != original[k] for k in (
                    'raw_sha256','retrieved_at','release','status','returned','reported_total')):
                return None
            # A withdrawal or newer release may have arrived during local replay.
            locked=c.execute('SELECT source_revoked_at,metadata_stale_at FROM review_runs WHERE workspace_id=%s AND id=%s FOR SHARE',
                             (workspace,origin['id'])).fetchone()
            current=cache_origin(c,run,hours)
            if not locked or locked['source_revoked_at'] or locked['metadata_stale_at'] or not current or current['id']!=origin['id']:
                return None
        c.execute('INSERT INTO external_contexts(workspace_id,run_id,id,payload,payload_sha256) VALUES(%s,%s,%s,%s,%s)',
                  (*args,identity,Jsonb(value),value['payload_sha256']))
        if origin:
            c.execute('INSERT INTO external_cache_reuse(workspace_id,run_id,origin_run_id) VALUES (%s,%s,%s)',
                      (*args,origin['id']))
        elif reusable:
            c.execute('INSERT INTO external_cache_origins(workspace_id,run_id,cache_key,contract_sha256,retrieved_at,release) '
                      'VALUES (%s,%s,%s,%s,%s,%s)', (*args,cache_key(run),CONTRACT_SHA256,value['retrieved_at'],
                                                        Jsonb(value['release']) if value['release'] is not None else None))
        c.execute('INSERT INTO external_dependencies SELECT %s,%s,unnest(%s::uuid[])',(*args,deps))
        c.execute('INSERT INTO external_snapshot_dependencies SELECT %s,%s,unnest(%s::uuid[])',(*args,origins))
        record_stage(c,run,complete=True)
        return identity
