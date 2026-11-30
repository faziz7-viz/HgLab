"""Private paper-review admission, immutable pins, budgets and progress events."""
from uuid import UUID, uuid4
from datetime import timezone

from psycopg.types.json import Jsonb
from pydantic import ValidationError

from app.context.budget import active_review_slots, total
from app.context.service import CONFIG as CONTEXT_CONFIG
from app.evidence.service import CONFIG as EVIDENCE_CONFIG
from app.registry.store import RegistryStore
from app.retrieval.hybrid_contracts import Parameters
from app.retrieval.hybrid_service import HybridService
from app.retrieval.providers import input_hash, normalize_input
from app.retrieval.service import digest, now
from app.external_context.contracts import PAPER, ENRICHED, CONTRACT_SHA256
from .contracts import RunInput

PROFILE = {'id':'papers-m11-v1', 'retrieval':Parameters().model_dump(),
           'embedding':{'model':'text-embedding-3-small','dimensions':1536},
           'context':CONTEXT_CONFIG, 'evidence':EVIDENCE_CONFIG, 'deadline_seconds':120,
           'run_reserve_usd':0.25, 'daily_budget_usd':5, 'max_active':2,
           'max_graph_queries':3, 'include_open_targets':False}
PROFILE_HASH = digest(PROFILE)
EXTERNAL_PROFILE = {**PROFILE, 'id': ENRICHED, 'include_open_targets': True,
                    'external': {'contract_sha256': CONTRACT_SHA256, 'allowance_seconds': 20, 'paper_reserve_seconds': 60}}
PROFILES = {PAPER: PROFILE, ENRICHED: EXTERNAL_PROFILE}


class ReviewError(Exception):
    pass


def append_event(c, workspace, run_id, event_type, status, *, stage=None, revision=1, code=None, stage_status=None):
    """Append a fixed-template event while the caller holds the run row lock."""
    from .graph import ALL_STAGES
    if event_type not in {'stage_started','stage_completed','warning','budget_update','completed','failed','cancelled'}:
        raise ReviewError('INTERNAL_ERROR')
    if stage is not None and stage not in ALL_STAGES:
        raise ReviewError('INTERNAL_ERROR')
    key=f'{event_type}:{stage or "terminal"}:{revision}'
    prior=c.execute('SELECT sequence FROM review_events WHERE workspace_id=%s AND run_id=%s AND event_key=%s', (workspace,run_id,key)).fetchone()
    if prior: return
    seq=c.execute('SELECT COALESCE(max(sequence),0)+1 AS next FROM review_events WHERE workspace_id=%s AND run_id=%s',(workspace,run_id)).fetchone()['next']
    if seq>500: raise ReviewError('INTERNAL_ERROR')
    summary={'stage_started':'Stage started.','stage_completed':'Stage completed.','warning':'Review requires attention.',
             'budget_update':'Budget updated.','completed':'Review completed.','failed':'Review failed.','cancelled':'Review cancelled.'}[event_type]
    if event_type=='stage_completed' and stage_status=='skipped': summary='Stage skipped.'
    c.execute('INSERT INTO review_events(workspace_id,run_id,sequence,event_key,type,status,stage,stage_status,code,summary) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
              (workspace,run_id,seq,key,event_type,status,stage,stage_status,code,summary))


def fail_owned_drafts(c, workspace, run_id, *, uncertain=False):
    rows=c.execute("SELECT id,result,audit FROM evidence_drafts WHERE workspace_id=%s AND workflow_run_id=%s AND status IN ('queued','running') FOR UPDATE",(workspace,run_id)).fetchall()
    for row in rows:
        result, audit = row['result'], row['audit']
        terminal = {'status':'failed', 'answer_status':'insufficient', 'finished_at':now()}
        usage = (result or audit).get('usage')
        if usage is not None:
            usage['uncertain'] = uncertain
            terminal['usage'] = usage
        if result:
            result.update(terminal)
            result.setdefault('warnings',[]).append('Draft generation did not complete.')
        audit.update(terminal)
        c.execute("UPDATE evidence_drafts SET status='failed',result=%s,audit=%s WHERE workspace_id=%s AND id=%s",(Jsonb(result),Jsonb(audit),workspace,row['id']))


class ReviewStore(RegistryStore):
    def initialize(self):
        super().initialize()
        with self.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m11-schema-initialize'))")
            c.execute('''CREATE TABLE IF NOT EXISTS review_runs (
                id uuid NOT NULL, workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
                request_hash text NOT NULL, input jsonb NOT NULL, profile jsonb NOT NULL,
                configuration_hash text NOT NULL, corpus_snapshot_id uuid NOT NULL,
                registry_snapshot_id uuid NOT NULL, registry_revision integer NOT NULL,
                registry_hash text NOT NULL, scope jsonb NOT NULL, status text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY(workspace_id,id),
                FOREIGN KEY(registry_snapshot_id) REFERENCES registry_snapshots(id)
            )''')
            c.execute('ALTER TABLE review_runs ADD COLUMN IF NOT EXISTS cancel_requested_at timestamptz')
            c.execute('ALTER TABLE review_runs ADD COLUMN IF NOT EXISTS finished_at timestamptz')
            c.execute('ALTER TABLE review_runs ADD COLUMN IF NOT EXISTS trace_id uuid')
            c.execute("ALTER TABLE review_runs ADD COLUMN IF NOT EXISTS trace_delivery_status text NOT NULL DEFAULT 'disabled'")
            c.execute("""CREATE TABLE IF NOT EXISTS review_events (
                workspace_id uuid NOT NULL, run_id uuid NOT NULL, sequence integer NOT NULL CHECK(sequence BETWEEN 1 AND 500),
                event_key text NOT NULL, type text NOT NULL, occurred_at timestamptz NOT NULL DEFAULT statement_timestamp(),
                status text NOT NULL, stage text, stage_status text, code text, summary text NOT NULL,
                PRIMARY KEY(workspace_id,run_id,sequence), UNIQUE(workspace_id,run_id,event_key),
                FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )""")
            c.execute('''CREATE TABLE IF NOT EXISTS review_run_keys (
                workspace_id uuid NOT NULL, key uuid NOT NULL, request_hash text NOT NULL, run_id uuid NOT NULL,
                PRIMARY KEY(workspace_id,key), FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS review_budget_envelopes (
                workspace_id uuid NOT NULL, run_id uuid NOT NULL, admission_day date NOT NULL,
                remaining_usd numeric NOT NULL CHECK(remaining_usd>=0),
                PRIMARY KEY(workspace_id,run_id), FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS review_jobs (
                workspace_id uuid NOT NULL, run_id uuid NOT NULL, state text NOT NULL,
                PRIMARY KEY(workspace_id,run_id), FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )''')

            c.execute('''CREATE TABLE IF NOT EXISTS external_fallbacks(
                workspace_id uuid NOT NULL,run_id uuid NOT NULL,id uuid NOT NULL,payload jsonb NOT NULL,payload_sha256 text NOT NULL,
                PRIMARY KEY(workspace_id,run_id),
                FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE)''')
            c.execute('''DO $$ BEGIN IF NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname='immutable_external_fallbacks') THEN
                CREATE TRIGGER immutable_external_fallbacks BEFORE UPDATE ON external_fallbacks FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
                END IF; END $$''')


class ReviewService:
    def __init__(self, settings, *, hybrid=None):
        self.settings = settings
        self.hybrid = hybrid or HybridService(settings)
        self.store = ReviewStore(settings)

    def initialize(self):
        self.store.initialize()

    def admit(self, body, key):
        try:
            data = RunInput.model_validate(body)
            key_string = str(key)
            key = UUID(key_string)
            if str(key) != key_string:
                raise ValueError()
        except (ValidationError, ValueError, TypeError, AttributeError):
            raise ReviewError('INVALID_REQUEST') from None
        canonical = data.model_dump(mode='json')
        if not data.include_open_targets:
            canonical.pop('external_scope', None)
        profile = PROFILES[data.profile_id]
        canonical['question'] = normalize_input(data.question)
        request_hash = digest(canonical)
        # Serialize the key and admission under the same workspace budget lock.
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'{self.settings.workspace_id}:dense:budget',))
            previous = c.execute('SELECT * FROM review_run_keys WHERE workspace_id=%s AND key=%s',
                                 (self.settings.workspace_id, key)).fetchone()
            if previous:
                if previous['request_hash'] != request_hash:
                    raise ReviewError('IDEMPOTENCY_CONFLICT')
                return self._accepted(previous['run_id'], True)
            row = self.hybrid.store.snapshot(data.corpus_snapshot_id)
            parent, items, ids = self.hybrid._resolved(row, data.filters)
            active = active_review_slots(c,self.settings.workspace_id)
            if active >= 2:
                raise ReviewError('RUN_CONCURRENCY_LIMIT')
            if total(c, self.settings.workspace_id) + .25 > 5:
                raise ReviewError('DAILY_BUDGET_EXCEEDED')
            dataset = self.store.research_dataset(c)
            snapshot = self.store.snapshot(c, dataset['id'])
            identity = uuid4()
            private_input = {**canonical, 'question':data.question, 'normalized_question':canonical['question'],
                             'query_hash':input_hash(data.question), 'filter_hash':digest(canonical['filters'])}
            scope = {'hybrid_configuration_hash':row['configuration_hash'], 'parent':parent['frozen'],
                     'eligible_chunk_ids':ids, 'scope_hash':digest(ids)}
            c.execute('''INSERT INTO review_runs(id,workspace_id,request_hash,input,profile,configuration_hash,
                corpus_snapshot_id,registry_snapshot_id,registry_revision,registry_hash,scope,status,trace_id,trace_delivery_status)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'queued',%s,%s)''',
                (identity,self.settings.workspace_id,request_hash,Jsonb(private_input),Jsonb(profile),digest(profile),
                 data.corpus_snapshot_id,snapshot['id'],snapshot['revision'],digest(snapshot),Jsonb(scope),uuid4(),'pending' if self.settings.langsmith_enabled else 'disabled'))
            if data.include_open_targets:
                from app.external_context.service import context_id,freeze
                fallback=freeze(context_id(identity),str(self.settings.workspace_id),str(identity),canonical['external_scope'],
                                canonical['filters'],[],interruption='PAPER_TIME_RESERVED')
                c.execute('INSERT INTO external_fallbacks VALUES(%s,%s,%s,%s,%s)',
                          (self.settings.workspace_id,identity,fallback['id'],Jsonb(fallback),fallback['payload_sha256']))
            c.execute('INSERT INTO review_run_keys VALUES(%s,%s,%s,%s)',(self.settings.workspace_id,key,request_hash,identity))
            c.execute("INSERT INTO review_budget_envelopes VALUES(%s,%s,(now() AT TIME ZONE 'UTC')::date,.25)", (self.settings.workspace_id,identity))
            c.execute("INSERT INTO review_jobs VALUES(%s,%s,'queued')",(self.settings.workspace_id,identity))
        return self._accepted(identity, False)

    def _accepted(self, identity, reused):
        row = self.get(identity)
        return {'run_id':str(identity), 'status':row['status'], 'reused':reused,
                **{f'{name}_url':f'/api/v1/runs/{identity}' + (f'/{name}' if name != 'status' else '')
                   for name in ('status','events','evidence','overlap')}}

    def get(self, identity):
        try:
            identity = UUID(str(identity))
        except (ValueError, TypeError, AttributeError):
            raise ReviewError('NOT_FOUND') from None
        with self.store.connect() as c:
            row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s',(self.settings.workspace_id,identity)).fetchone()
        if not row:
            raise ReviewError('NOT_FOUND')
        return row

    def cancel(self, identity):
        try:
            identity = UUID(str(identity))
        except (ValueError, TypeError, AttributeError):
            raise ReviewError('NOT_FOUND') from None
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'{self.settings.workspace_id}:dense:budget',))
            row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                            (self.settings.workspace_id,identity)).fetchone()
            if not row:
                raise ReviewError('NOT_FOUND')
            if row['status'] in ('completed','insufficient','degraded','failed','cancelled'):
                return row
            if row['status'] in ('queued','interrupted'):
                fail_owned_drafts(c,self.settings.workspace_id,identity)
                row = c.execute("UPDATE review_runs SET status='cancelled',cancel_requested_at=now(),finished_at=now() WHERE workspace_id=%s AND id=%s RETURNING *", (self.settings.workspace_id,identity)).fetchone()
                c.execute("UPDATE review_jobs SET state='cancelled' WHERE workspace_id=%s AND run_id=%s", (self.settings.workspace_id,identity))
                append_event(c,self.settings.workspace_id,identity,'cancelled','cancelled')
                c.execute('UPDATE review_budget_envelopes SET remaining_usd=0 WHERE workspace_id=%s AND run_id=%s', (self.settings.workspace_id,identity))
            else:
                row = c.execute('UPDATE review_runs SET cancel_requested_at=COALESCE(cancel_requested_at,now()) WHERE workspace_id=%s AND id=%s RETURNING *', (self.settings.workspace_id,identity)).fetchone()
            return row

    def events(self, identity, after=0):
        if type(after) is not int or not 0<=after<=9223372036854775807:
            raise ReviewError('EVENT_CURSOR_INVALID')
        self.get(identity)
        with self.store.connect() as c:
            maximum=c.execute('SELECT COALESCE(max(sequence),0) AS n FROM review_events WHERE workspace_id=%s AND run_id=%s',(self.settings.workspace_id,identity)).fetchone()['n']
            if after>maximum: raise ReviewError('EVENT_CURSOR_INVALID')
            rows=c.execute('SELECT * FROM review_events WHERE workspace_id=%s AND run_id=%s AND sequence>%s ORDER BY sequence',(self.settings.workspace_id,identity,after)).fetchall()
        return [{'run_id':str(row['run_id']),'seq':row['sequence'],'type':row['type'],'occurred_at':row['occurred_at'].astimezone(timezone.utc).isoformat(),
                 'status':row['status'],'stage':row['stage'],'stage_status':row['stage_status'],'code':row['code'],
                 'summary':row['summary'],'usage':None} for row in rows]
