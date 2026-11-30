"""Internal worker lifecycle and admission-envelope transfers.

This is not an HTTP worker entry point. Source validation and stage adapters
must additionally guard every egress boundary before this can execute reviews.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import math
import json
import base64
import re

from psycopg.types.json import Jsonb
from uuid import UUID, uuid4

from .journal import CallJournal, OutcomeUnknown
from .graph import ALL_STAGES, stages_for
from .service import PROFILES, ReviewError, ReviewService, fail_owned_drafts, append_event
from app.retrieval.filters import FilterSpec
from app.retrieval.providers import RetrievalError, input_hash, normalize_input
from app.retrieval.service import digest, now

TERMINAL = {'completed', 'insufficient', 'degraded', 'failed', 'cancelled'}
OPERATIONS = {'embedding':(1,.0008), 'dense_query':(1,0), 'rerank':(1,.002),
              'extract':(1,.039), 'draft':(1,.039), 'support':(1,.039),
              'repair':(2,.039), 'recheck':(2,.039)}


@dataclass
class RunLease:
    service: 'ExecutionService'
    run_id: UUID
    token: UUID
    connection: object
    deadline_at: datetime | None = None

    def assert_ownership(self):
        try:
            key = f'{self.service.settings.workspace_id}:review:{self.run_id}'
            held = self.connection.execute("""SELECT EXISTS(SELECT 1 FROM pg_locks WHERE pid=pg_backend_pid()
                AND locktype='advisory' AND granted AND objsubid=1
                AND classid=(CASE WHEN hashtext(%s)<0 THEN 4294967295 ELSE 0 END)::oid
                AND objid=(hashtext(%s)::bigint & 4294967295)::oid) AS held""", (key,key)).fetchone()['held']
            self.connection.commit()
            if not held:
                raise ReviewError('WORKER_OWNERSHIP_LOST')
        except TimeoutError:
            raise
        except Exception:
            raise ReviewError('WORKER_OWNERSHIP_LOST') from None

    def guard(self, required_seconds=0):
        if type(required_seconds) not in (int,float) or not math.isfinite(required_seconds) or required_seconds < 0:
            raise ReviewError('INVALID_REQUEST')
        self.assert_ownership()
        row = self.service.get(self.run_id)
        if row['owner_token'] != self.token or row['status'] != 'running':
            raise ReviewError('WORKER_OWNERSHIP_LOST')
        if row['cancel_requested_at']:
            raise ReviewError('CANCEL_REQUESTED')
        if row['source_revoked_at'] or row.get('metadata_stale_at'):
            raise ReviewError('SNAPSHOT_REVOKED')
        try:
            self.service.validate_pins(row)
        except ReviewError as error:
            if str(error) == 'SNAPSHOT_REVOKED':
                self.service.purge_source_artifacts(self.run_id)
            raise
        remaining = (row['deadline_at'] - datetime.now(timezone.utc)).total_seconds()
        if remaining <= required_seconds:
            raise ReviewError('RUN_DEADLINE_EXCEEDED')
        return remaining


class ExecutionService(ReviewService):
    def initialize(self):
        super().initialize()
        CallJournal(self.settings).initialize()
        with self.store.connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext('m11-execution-schema'))")
            for name, kind in [('execution_started_at','timestamptz'), ('deadline_at','timestamptz'),
                               ('owner_token','uuid'), ('error_code','text'), ('resume_count','integer NOT NULL DEFAULT 0'),
                               ('source_revoked_at','timestamptz'), ('answer_status',"text NOT NULL DEFAULT 'pending'"),
                               ('draft_id','uuid'), ('assessment_id','uuid'), ('owner_started_at','timestamptz'),
                               ('execution_ms','bigint NOT NULL DEFAULT 0'), ('trace_id','uuid'), ('trace_delivery_status',"text NOT NULL DEFAULT 'disabled'")]:
                # Identifiers are static literals in the list above, never user input.
                c.execute(f'ALTER TABLE review_runs ADD COLUMN IF NOT EXISTS {name} {kind}')
            c.execute("""DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='evidence_drafts_workflow_run_fk' AND conrelid='evidence_drafts'::regclass) THEN
                    ALTER TABLE evidence_drafts ADD CONSTRAINT evidence_drafts_workflow_run_fk
                    FOREIGN KEY(workspace_id,workflow_run_id) REFERENCES review_runs(workspace_id,id);
                END IF;
            END $$""")
            c.execute("""CREATE TABLE IF NOT EXISTS review_context_owners (
                workspace_id uuid NOT NULL, context_id uuid NOT NULL, run_id uuid NOT NULL,
                PRIMARY KEY(workspace_id,context_id), UNIQUE(workspace_id,run_id),
                FOREIGN KEY(context_id,workspace_id) REFERENCES contexts(id,workspace_id) ON DELETE CASCADE,
                FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )""")
            c.execute("""CREATE TABLE IF NOT EXISTS review_stage_attempts (
                workspace_id uuid NOT NULL, run_id uuid NOT NULL, stage text NOT NULL, revision integer NOT NULL,
                started_at timestamptz NOT NULL DEFAULT statement_timestamp(), completed_at timestamptz,
                PRIMARY KEY(workspace_id,run_id,stage,revision),
                FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )""")
            c.execute('ALTER TABLE review_stage_attempts ADD COLUMN IF NOT EXISTS active boolean NOT NULL DEFAULT true')
            c.execute("ALTER TABLE review_stage_attempts ADD COLUMN IF NOT EXISTS stage_status text NOT NULL DEFAULT 'running'")
            c.execute("""CREATE TABLE IF NOT EXISTS review_stage_results (
                workspace_id uuid NOT NULL, run_id uuid NOT NULL, stage text NOT NULL, revision integer NOT NULL,
                input_hash text NOT NULL, output_ref uuid NOT NULL, output_hash text NOT NULL, payload jsonb NOT NULL,
                completed_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY(workspace_id,run_id,stage,revision), UNIQUE(workspace_id,output_ref),
                FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )""")
            c.execute("""DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_review_stage_result' AND tgrelid='review_stage_results'::regclass) THEN
                    CREATE TRIGGER immutable_review_stage_result BEFORE UPDATE ON review_stage_results FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
                END IF;
            END $$""")
            c.execute('''CREATE TABLE IF NOT EXISTS review_resume_keys (
                workspace_id uuid NOT NULL, key uuid NOT NULL, run_id uuid NOT NULL,
                PRIMARY KEY(workspace_id,key),
                FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )''')
            c.execute('''CREATE TABLE IF NOT EXISTS review_call_budgets (
                workspace_id uuid NOT NULL, run_id uuid NOT NULL, operation text NOT NULL,
                revision integer NOT NULL CHECK(revision BETWEEN 1 AND 2), admission_day date NOT NULL,
                reserved_usd numeric NOT NULL CHECK(reserved_usd >= 0),
                actual_usd numeric CHECK(actual_usd >= 0 AND actual_usd <= reserved_usd),
                PRIMARY KEY(workspace_id,run_id,operation,revision),
                FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
            )''')
            c.execute('ALTER TABLE review_call_budgets ADD COLUMN IF NOT EXISTS input_tokens integer')
            c.execute('ALTER TABLE review_call_budgets ADD COLUMN IF NOT EXISTS output_tokens integer')
            c.execute("""CREATE OR REPLACE FUNCTION purge_m11_removed_document() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF NEW.state='removed' AND OLD.state IS DISTINCT FROM NEW.state THEN
                    UPDATE review_runs r SET source_revoked_at=COALESCE(source_revoked_at,statement_timestamp())
                    WHERE r.workspace_id=NEW.workspace_id AND EXISTS (
                        SELECT 1 FROM hybrid_snapshots h JOIN dense_members m ON m.workspace_id=h.workspace_id AND m.snapshot_id=h.dense_snapshot_id
                        WHERE h.workspace_id=r.workspace_id AND h.id=r.corpus_snapshot_id AND m.document_id=NEW.id);
                    UPDATE hybrid_snapshot_states st SET status='revoked',payload=st.payload || '{"status":"revoked","retryable":false,"error_code":"SNAPSHOT_REVOKED"}'::jsonb
                    WHERE st.workspace_id=NEW.workspace_id AND EXISTS (
                        SELECT 1 FROM review_runs r JOIN hybrid_snapshots h ON h.id=r.corpus_snapshot_id AND h.workspace_id=r.workspace_id
                        JOIN dense_members m ON m.workspace_id=h.workspace_id AND m.snapshot_id=h.dense_snapshot_id
                        WHERE r.workspace_id=st.workspace_id AND r.corpus_snapshot_id=st.snapshot_id AND m.document_id=NEW.id);
                    UPDATE hybrid_searches s SET result=NULL WHERE s.workspace_id=NEW.workspace_id AND EXISTS (
                        SELECT 1 FROM review_runs r JOIN hybrid_snapshots h ON h.id=r.corpus_snapshot_id AND h.workspace_id=r.workspace_id
                        JOIN dense_members m ON m.workspace_id=h.workspace_id AND m.snapshot_id=h.dense_snapshot_id
                        WHERE r.workspace_id=s.workspace_id AND r.corpus_snapshot_id=s.snapshot_id AND m.document_id=NEW.id);
                    DELETE FROM review_stage_results s USING review_runs r
                    WHERE s.workspace_id=r.workspace_id AND s.run_id=r.id AND r.workspace_id=NEW.workspace_id
                      AND r.source_revoked_at IS NOT NULL AND s.stage IN ('extract_evidence','draft_answer','verify_citations','repair','recheck');
                    UPDATE review_call_journal j SET response='{"purged":true}'::jsonb,usage='{}'::jsonb,
                        response_hash='6541fc0e9c767d13ec5c0bcacbf5731bb8a4cad10d69c339740022cac1d35d84'
                    FROM review_runs r WHERE j.workspace_id=r.workspace_id AND j.run_id=r.id AND r.workspace_id=NEW.workspace_id
                      AND r.source_revoked_at IS NOT NULL AND j.state='received';
                END IF;
                RETURN NEW;
            END $$""")
            c.execute("""DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m11_document_removal_purge' AND tgrelid='documents'::regclass) THEN
                    CREATE TRIGGER m11_document_removal_purge AFTER UPDATE OF state ON documents FOR EACH ROW EXECUTE FUNCTION purge_m11_removed_document();
                END IF;
            END $$""")

            from pathlib import Path
            c.execute(Path(__file__).parents[1].joinpath('external_context','schema.sql').read_text())

    @contextmanager
    def _lock(self, identity, *, required=True):
        identity = UUID(str(identity))
        with self.store.connect() as c:
            key = f'{self.settings.workspace_id}:review:{identity}'
            acquired = c.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS held',(key,)).fetchone()['held']
            c.commit()
            if not acquired and required:
                raise ReviewError('WORKER_OWNERSHIP_LOST')
            yield c if acquired else None

    @contextmanager
    def owned(self, identity):
        identity = UUID(str(identity))
        with self._lock(identity) as connection:
            token = uuid4()
            expired = False
            with self.store.connect() as c:
                c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
                row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                                (self.settings.workspace_id,identity)).fetchone()
                if not row:
                    raise ReviewError('NOT_FOUND')
                if row['status'] != 'queued':
                    raise ReviewError('RUN_NOT_RESUMABLE')
                if row['deadline_at'] and row['deadline_at'] <= datetime.now(timezone.utc):
                    self._terminal(c,identity,'failed','RUN_DEADLINE_EXCEEDED')
                    expired = True
                else:
                    deadline=c.execute("""UPDATE review_runs SET status='running',owner_token=%s,owner_started_at=statement_timestamp(),
                        execution_started_at=COALESCE(execution_started_at,statement_timestamp()),
                        deadline_at=COALESCE(deadline_at,statement_timestamp()+interval '120 seconds')
                        WHERE workspace_id=%s AND id=%s RETURNING deadline_at""",(token,self.settings.workspace_id,identity)).fetchone()
                    c.execute("UPDATE review_jobs SET state='running' WHERE workspace_id=%s AND run_id=%s",(self.settings.workspace_id,identity))
                    c.execute('UPDATE review_runs SET trace_id=COALESCE(trace_id,%s),trace_delivery_status=CASE WHEN trace_id IS NULL THEN %s ELSE trace_delivery_status END WHERE workspace_id=%s AND id=%s',(uuid4(),'pending' if self.settings.langsmith_enabled else 'disabled',self.settings.workspace_id,identity))
            if expired:
                raise ReviewError('RUN_DEADLINE_EXCEEDED')
            yield RunLease(self,identity,token,connection,deadline['deadline_at'])

    def validate_pins(self, run):
        """Recheck immutable configuration, original registry and current source scope."""
        self._validate_pins(run)

    def validate_read_pins(self, run):
        """Read completed artifacts against their saved profile, never execute it."""
        self._validate_pins(run, saved_profile=run.get('status') in {'completed','degraded','insufficient'})

    def _validate_pins(self, run, *, saved_profile=False):
        if run.get('metadata_stale_at'):
            raise ReviewError('SNAPSHOT_REVOKED')
        active = PROFILES.get(run['input'].get('profile_id'))
        profile = run.get('profile') if saved_profile else active
        if (active is None or not isinstance(profile,dict)
                or (not saved_profile and run['profile'] != active)
                or digest(profile) != run['configuration_hash']
                or profile.get('id') != run['input'].get('profile_id')
                or profile.get('include_open_targets') is not run['input'].get('include_open_targets')):
            raise ReviewError('CONFIGURATION_MISMATCH')
        try:
            value = run['input']
            normalized = normalize_input(value['question'])
            canonical = {key: value[key] for key in ('corpus_snapshot_id', 'filters', 'include_open_targets', 'profile_id')}
            if profile['include_open_targets']:
                canonical['external_scope'] = value['external_scope']
            from .contracts import RunInput
            RunInput.model_validate({**canonical,'question':value['question']})
            canonical['question'] = normalized
            if (value['normalized_question'] != normalized or value['query_hash'] != input_hash(normalized)
                    or value['filter_hash'] != digest(value['filters']) or run['request_hash'] != digest(canonical)
                    or value['corpus_snapshot_id'] != str(run['corpus_snapshot_id'])):
                raise ReviewError('CONFIGURATION_MISMATCH')
            spec = FilterSpec.model_validate(value['filters'])
            with self.store.connect() as c:
                snapshot = c.execute('SELECT payload,revision FROM registry_snapshots WHERE workspace_id=%s AND id=%s',
                                     (self.settings.workspace_id,run['registry_snapshot_id'])).fetchone()
            if not snapshot or snapshot['revision'] != run['registry_revision'] or digest(snapshot['payload']) != run['registry_hash']:
                raise ReviewError('REGISTRY_SOURCE_UNAVAILABLE')
            row = self.hybrid.store.snapshot(run['corpus_snapshot_id'])
            parent, _, identities = self.hybrid._resolved(row, spec)
            scope = run['scope']
            if (row['configuration_hash'] != scope['hybrid_configuration_hash'] or parent['frozen'] != scope['parent']
                    or identities != scope['eligible_chunk_ids'] or digest(identities) != scope['scope_hash']):
                raise ReviewError('FILTER_SCOPE_MISMATCH')
        except RetrievalError as exc:
            code = exc.code if exc.code in {'SNAPSHOT_REVOKED','SNAPSHOT_NOT_READY','FILTER_SCOPE_MISMATCH'} else 'SOURCE_UNAVAILABLE'
            raise ReviewError(code) from None
        except (KeyError, TypeError, ValueError):
            raise ReviewError('CONFIGURATION_MISMATCH') from None

    def purge_source_artifacts(self, identity):
        """Tombstone private call envelopes and remove derived stage payloads."""
        response = {'purged':True}
        payload = {'response':response,'usage':{}}
        with self.store.connect() as c:
            run = c.execute('SELECT metadata_stale_at,source_revoked_at FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                            (self.settings.workspace_id,identity)).fetchone()
            if run and run['metadata_stale_at'] and not run['source_revoked_at']:
                return
            c.execute('UPDATE review_runs SET source_revoked_at=COALESCE(source_revoked_at,now()) WHERE workspace_id=%s AND id=%s', (self.settings.workspace_id,identity))
            c.execute("DELETE FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage IN ('extract_evidence','draft_answer','verify_citations','repair','recheck')", (self.settings.workspace_id,identity))
            c.execute("UPDATE review_call_journal SET response=%s,usage=%s,response_hash=%s WHERE workspace_id=%s AND run_id=%s AND state='received'",
                      (Jsonb(response),Jsonb({}),CallJournal._hash(payload),self.settings.workspace_id,identity))

    def _unknown(self, c, identity):
        return bool(c.execute("SELECT 1 FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND state='submitted' LIMIT 1",(self.settings.workspace_id,identity)).fetchone())

    def _terminal(self, c, identity, status, error=None):
        from .views import ERRORS
        if error is not None and error not in ERRORS: error='INTERNAL_ERROR'
        if status=='failed' and error is None: error='INTERNAL_ERROR'
        if status in ('failed','cancelled'):
            fail_owned_drafts(c,self.settings.workspace_id,identity,uncertain=error=='PROVIDER_OUTCOME_UNKNOWN')
        terminal_row=c.execute("UPDATE review_runs SET status=%s,error_code=%s,answer_status=CASE WHEN %s='insufficient' THEN 'insufficient' ELSE answer_status END,execution_ms=LEAST(120000,execution_ms+COALESCE(GREATEST(0,(EXTRACT(epoch FROM (statement_timestamp()-owner_started_at))*1000)::bigint),0)),owner_started_at=NULL,finished_at=statement_timestamp(),owner_token=NULL WHERE workspace_id=%s AND id=%s RETURNING finished_at",
                  (status,error,status,self.settings.workspace_id,identity)).fetchone()
        c.execute('UPDATE review_jobs SET state=%s WHERE workspace_id=%s AND run_id=%s',(status,self.settings.workspace_id,identity))
        if status in ('completed','insufficient','degraded'):
            final=c.execute("UPDATE review_stage_attempts SET completed_at=COALESCE(completed_at,%s),active=false,stage_status='succeeded' WHERE workspace_id=%s AND run_id=%s AND stage='finalize' AND revision=1 RETURNING stage",(terminal_row['finished_at'],self.settings.workspace_id,identity)).fetchone()
            if final:
                append_event(c,self.settings.workspace_id,identity,'stage_completed','running',stage='finalize',stage_status='succeeded')
        append_event(c,self.settings.workspace_id,identity,'completed' if status in ('completed','insufficient','degraded') else status,status,code=error)
        # Unallocated envelope funds can be released. Reserved provider calls
        # remain in their ledger; neither cancellation nor failure erases them.
        c.execute('UPDATE review_budget_envelopes SET remaining_usd=0 WHERE workspace_id=%s AND run_id=%s',(self.settings.workspace_id,identity))

    def recover(self, identity):
        identity = UUID(str(identity))
        with self._lock(identity,required=False) as connection:
            if connection is None:
                return False
            with self.store.connect() as c:
                c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
                row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.settings.workspace_id,identity)).fetchone()
                if not row:
                    return False
                if row['status'] in ('queued','interrupted') and row['deadline_at'] and row['deadline_at'] <= datetime.now(timezone.utc):
                    self._terminal(c,identity,'failed','RUN_DEADLINE_EXCEEDED')
                    return True
                if row['status'] != 'running':
                    return False
                unknown = self._unknown(c,identity)
                if row['cancel_requested_at']:
                    self._terminal(c,identity,'cancelled','PROVIDER_OUTCOME_UNKNOWN' if unknown else None)
                elif unknown:
                    self._terminal(c,identity,'failed','PROVIDER_OUTCOME_UNKNOWN')
                elif row['deadline_at'] <= datetime.now(timezone.utc):
                    self._terminal(c,identity,'failed','RUN_DEADLINE_EXCEEDED')
                else:
                    c.execute("UPDATE review_runs SET status='interrupted',owner_token=NULL,execution_ms=LEAST(120000,execution_ms+COALESCE(GREATEST(0,(EXTRACT(epoch FROM (statement_timestamp()-owner_started_at))*1000)::bigint),0)),owner_started_at=NULL WHERE workspace_id=%s AND id=%s",(self.settings.workspace_id,identity))
                    c.execute("UPDATE review_jobs SET state='interrupted' WHERE workspace_id=%s AND run_id=%s",(self.settings.workspace_id,identity))
                    c.execute('UPDATE review_stage_attempts SET active=false WHERE workspace_id=%s AND run_id=%s AND completed_at IS NULL',(self.settings.workspace_id,identity))
                    append_event(c,self.settings.workspace_id,identity,'warning','interrupted',revision=row['resume_count']+1,code='WORKER_INTERRUPTED')
            return True

    def resume(self, identity, key):
        identity, key = UUID(str(identity)), UUID(str(key))
        denied = False
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
            previous = c.execute('SELECT run_id FROM review_resume_keys WHERE workspace_id=%s AND key=%s',(self.settings.workspace_id,key)).fetchone()
            if previous:
                if previous['run_id'] != identity:
                    raise ReviewError('IDEMPOTENCY_CONFLICT')
                return {'run_id':str(identity),'reused':True}
            row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.settings.workspace_id,identity)).fetchone()
            if not row:
                raise ReviewError('NOT_FOUND')
            if row['status'] != 'interrupted' or row['resume_count'] >= 2 or row['cancel_requested_at']:
                raise ReviewError('RUN_NOT_RESUMABLE')
            if self._unknown(c,identity):
                self._terminal(c,identity,'failed','PROVIDER_OUTCOME_UNKNOWN'); denied = True
            elif row['deadline_at'] <= datetime.now(timezone.utc):
                self._terminal(c,identity,'failed','RUN_DEADLINE_EXCEEDED'); denied = True
            else:
                c.execute("UPDATE review_runs SET status='queued',resume_count=resume_count+1 WHERE workspace_id=%s AND id=%s",(self.settings.workspace_id,identity))
                c.execute("UPDATE review_jobs SET state='queued' WHERE workspace_id=%s AND run_id=%s",(self.settings.workspace_id,identity))
                c.execute('INSERT INTO review_resume_keys VALUES(%s,%s,%s)',(self.settings.workspace_id,key,identity))
        if denied:
            raise ReviewError('RUN_NOT_RESUMABLE')
        return {'run_id':str(identity),'reused':False}

    def finish(self, lease, status, error=None):
        if status not in TERMINAL:
            raise ReviewError('INVALID_REQUEST')
        lease.assert_ownership()
        if status in {'completed','insufficient','degraded'}:
            try:
                lease.guard()
            except ReviewError as guard_error:
                code = str(guard_error)
                if code == 'WORKER_OWNERSHIP_LOST':
                    raise
                if code != 'CANCEL_REQUESTED':
                    status, error = 'failed', code
        with lease.connection.transaction():
            c = lease.connection
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
            row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.settings.workspace_id,lease.run_id)).fetchone()
            if not row or row['owner_token'] != lease.token or row['status'] != 'running':
                raise ReviewError('WORKER_OWNERSHIP_LOST')
            unknown = self._unknown(c,lease.run_id)
            if row['cancel_requested_at']:
                status, error = 'cancelled', 'PROVIDER_OUTCOME_UNKNOWN' if unknown else None
            elif unknown:
                status, error = 'failed', 'PROVIDER_OUTCOME_UNKNOWN'
            elif row['deadline_at'] <= datetime.now(timezone.utc):
                status, error = 'failed', 'RUN_DEADLINE_EXCEEDED'
            elif row['source_revoked_at']:
                status, error = 'failed', 'SNAPSHOT_REVOKED'
            self._terminal(c,lease.run_id,status,error)

    def reserve_call(self, lease, operation, revision, amount):
        lease.guard()
        if operation not in OPERATIONS or type(revision) is not int or revision != OPERATIONS[operation][0] or type(amount) not in (int,float) or not math.isfinite(amount) or amount != OPERATIONS[operation][1]:
            raise ReviewError('INVALID_REQUEST')
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
            row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.settings.workspace_id,lease.run_id)).fetchone()
            if row['owner_token'] != lease.token or row['status'] != 'running': raise ReviewError('WORKER_OWNERSHIP_LOST')
            if row['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
            if row['deadline_at'] <= datetime.now(timezone.utc): raise ReviewError('RUN_DEADLINE_EXCEEDED')
            saved = c.execute('SELECT * FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s',
                              (self.settings.workspace_id,lease.run_id,operation,revision)).fetchone()
            if saved:
                if saved['reserved_usd'] != Decimal(str(amount)): raise ReviewError('CONFIGURATION_MISMATCH')
                return
            envelope = c.execute('SELECT * FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s FOR UPDATE',(self.settings.workspace_id,lease.run_id)).fetchone()
            if not envelope or envelope['remaining_usd'] < Decimal(str(amount)):
                raise ReviewError('RUN_BUDGET_EXCEEDED')
            c.execute('UPDATE review_budget_envelopes SET remaining_usd=remaining_usd-%s WHERE workspace_id=%s AND run_id=%s',(Decimal(str(amount)),self.settings.workspace_id,lease.run_id))
            c.execute('INSERT INTO review_call_budgets(workspace_id,run_id,operation,revision,admission_day,reserved_usd) VALUES(%s,%s,%s,%s,%s,%s)',
                      (self.settings.workspace_id,lease.run_id,operation,revision,envelope['admission_day'],Decimal(str(amount))))

    def _stage_identity(self, stage, revision, input_hash):
        if stage not in ALL_STAGES or type(revision) is not int or revision not in (1,2) or not isinstance(input_hash,str) or not re.fullmatch('[0-9a-f]{64}',input_hash):
            raise ReviewError('INVALID_REQUEST')

    def begin_stage(self, lease, stage, revision):
        self._stage_identity(stage,revision,'0'*64)
        lease.guard()
        with self.store.connect() as c:
            owner=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                            (self.settings.workspace_id,lease.run_id)).fetchone()
            if not owner or owner['owner_token']!=lease.token or owner['status']!='running':
                raise ReviewError('WORKER_OWNERSHIP_LOST')
            if owner['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
            if owner['source_revoked_at']: raise ReviewError('SNAPSHOT_REVOKED')
            if owner['deadline_at']<=datetime.now(timezone.utc): raise ReviewError('RUN_DEADLINE_EXCEEDED')
            if stage=='normalize_query' and owner['profile']['include_open_targets']:
                # The checkpoint delivered this reference. Complete the stage's
                # accounting here even if its entire wall-clock allowance elapsed.
                from app.external_context.store import record_stage
                record_stage(c,owner,complete=True)
            if stage not in stages_for(owner['profile']['id']):
                raise ReviewError('INVALID_REQUEST')
            c.execute('INSERT INTO review_stage_attempts(workspace_id,run_id,stage,revision) VALUES(%s,%s,%s,%s) ON CONFLICT(workspace_id,run_id,stage,revision) DO UPDATE SET active=CASE WHEN review_stage_attempts.completed_at IS NULL THEN true ELSE false END',
                      (self.settings.workspace_id,lease.run_id,stage,revision))
            append_event(c,self.settings.workspace_id,lease.run_id,'stage_started','running',stage=stage,revision=revision,stage_status='running')

    def end_stage(self, lease, stage, revision):
        self._stage_identity(stage,revision,'0'*64)
        lease.assert_ownership()
        with self.store.connect() as c:
            owner=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.settings.workspace_id,lease.run_id)).fetchone()
            if not owner or owner['owner_token']!=lease.token or owner['status']!='running': raise ReviewError('WORKER_OWNERSHIP_LOST')
            if owner['cancel_requested_at']: raise ReviewError('CANCEL_REQUESTED')
            if owner['source_revoked_at']: raise ReviewError('SNAPSHOT_REVOKED')
            c.execute("UPDATE review_stage_attempts SET completed_at=COALESCE(completed_at,statement_timestamp()),active=false,stage_status='succeeded' WHERE workspace_id=%s AND run_id=%s AND stage=%s AND revision=%s",
                      (self.settings.workspace_id,lease.run_id,stage,revision))
            append_event(c,self.settings.workspace_id,lease.run_id,'stage_completed','running',stage=stage,revision=revision,stage_status='succeeded')

    def skip_stages(self, lease, stages, code):
        allowed={'EMPTY_SCOPE','NO_RETRIEVAL_RESULTS','NO_SELECTED_CONTEXT','NO_ACCEPTED_EVIDENCE','NO_SUPPORTED_CLAIMS','GRAPH_NOT_ASSESSABLE','REPAIR_NOT_NEEDED','REPAIR_BUDGET_UNAVAILABLE','CANCEL_REQUESTED'}
        if code not in allowed or any(stage not in ALL_STAGES for stage in stages): raise ReviewError('INVALID_REQUEST')
        lease.guard()
        with self.store.connect() as c:
            owner=c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.settings.workspace_id,lease.run_id)).fetchone()
            if not owner or owner['owner_token']!=lease.token or owner['status']!='running':raise ReviewError('WORKER_OWNERSHIP_LOST')
            if owner['cancel_requested_at']:raise ReviewError('CANCEL_REQUESTED')
            if owner['source_revoked_at']:raise ReviewError('SNAPSHOT_REVOKED')
            for stage in stages:
                revision=2 if stage in ('repair','recheck') else 1
                previous=c.execute("SELECT stage_status FROM review_events WHERE workspace_id=%s AND run_id=%s AND event_key=%s",(self.settings.workspace_id,lease.run_id,f'stage_completed:{stage}:{revision}')).fetchone()
                if previous:
                    if previous['stage_status']!='skipped':raise ReviewError('CONFIGURATION_MISMATCH')
                    continue
                c.execute("INSERT INTO review_stage_attempts(workspace_id,run_id,stage,revision,completed_at,active,stage_status) VALUES(%s,%s,%s,%s,statement_timestamp(),false,'skipped') ON CONFLICT(workspace_id,run_id,stage,revision) DO UPDATE SET completed_at=COALESCE(review_stage_attempts.completed_at,statement_timestamp()),active=false,stage_status='skipped'",
                          (self.settings.workspace_id,lease.run_id,stage,revision))
                append_event(c,self.settings.workspace_id,lease.run_id,'stage_completed','running',stage=stage,revision=revision,stage_status='skipped',code=code)

    def load_stage(self, lease, stage, revision, input_hash):
        self._stage_identity(stage,revision,input_hash)
        lease.guard()
        with self.store.connect() as c:
            row = c.execute('SELECT * FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage=%s AND revision=%s',
                            (self.settings.workspace_id,lease.run_id,stage,revision)).fetchone()
        if not row:
            return None
        if row['input_hash'] != input_hash or digest(row['payload']) != row['output_hash']:
            raise ReviewError('CONFIGURATION_MISMATCH')
        return {'output_ref':str(row['output_ref']),'output':row['payload']}

    def load_stage_ref(self, lease, stage, revision, identity):
        lease.guard()
        try:
            identity = UUID(str(identity))
        except (ValueError, TypeError, AttributeError):
            raise ReviewError('INVALID_REQUEST') from None
        with self.store.connect() as c:
            row = c.execute('SELECT * FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage=%s AND revision=%s AND output_ref=%s',
                            (self.settings.workspace_id,lease.run_id,stage,revision,identity)).fetchone()
        if not row or digest(row['payload']) != row['output_hash']:
            raise ReviewError('CONFIGURATION_MISMATCH')
        return {'output_ref':str(row['output_ref']),'output':row['payload']}

    def complete_stage(self, lease, stage, revision, input_hash, output):
        self._stage_identity(stage,revision,input_hash)
        try:
            encoded = json.dumps(output,allow_nan=False,ensure_ascii=False,separators=(',',':')).encode()
        except (TypeError, ValueError, UnicodeError, RecursionError):
            raise ReviewError('INVALID_REQUEST') from None
        if not isinstance(output,dict) or len(encoded)>2000000:
            raise ReviewError('INVALID_REQUEST')
        lease.guard()
        with self.store.connect() as c:
            owner = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                              (self.settings.workspace_id,lease.run_id)).fetchone()
            if not owner or owner['owner_token'] != lease.token or owner['status'] != 'running':
                raise ReviewError('WORKER_OWNERSHIP_LOST')
            if owner['source_revoked_at']:
                raise ReviewError('SNAPSHOT_REVOKED')
            if owner['cancel_requested_at']:
                raise ReviewError('CANCEL_REQUESTED')
            if owner['deadline_at'] <= datetime.now(timezone.utc):
                raise ReviewError('RUN_DEADLINE_EXCEEDED')
            row = c.execute('SELECT * FROM review_stage_results WHERE workspace_id=%s AND run_id=%s AND stage=%s AND revision=%s',
                            (self.settings.workspace_id,lease.run_id,stage,revision)).fetchone()
            if row:
                if row['input_hash'] != input_hash or row['output_hash'] != digest(output) or row['payload'] != output:
                    raise ReviewError('CONFIGURATION_MISMATCH')
                return {'output_ref':str(row['output_ref']),'output':row['payload']}
            identity = uuid4()
            c.execute('INSERT INTO review_stage_results(workspace_id,run_id,stage,revision,input_hash,output_ref,output_hash,payload) VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
                      (self.settings.workspace_id,lease.run_id,stage,revision,input_hash,identity,digest(output),Jsonb(output)))
            c.execute("UPDATE review_stage_attempts SET completed_at=COALESCE(completed_at,statement_timestamp()),active=false,stage_status='succeeded' WHERE workspace_id=%s AND run_id=%s AND stage=%s AND revision=%s",
                      (self.settings.workspace_id,lease.run_id,stage,revision))
            return {'output_ref':str(identity),'output':output}

    def invoke_raw_once(self, lease, operation, revision, request_hash, provider, *, timeout_cap=None):
        """Atomically reserve and journal egress, then save bounded bytes before parsing.

        A submitted record without saved bytes is deliberately non-repeatable.
        The transport must make a single request and honor its timeout argument.
        """
        if operation not in OPERATIONS or revision != OPERATIONS[operation][0] or type(revision) is not int:
            raise ReviewError('INVALID_REQUEST')
        if not isinstance(request_hash, str) or not re.fullmatch('[0-9a-f]{64}', request_hash):
            raise ReviewError('INVALID_REQUEST')
        cap = 15 if operation == 'rerank' else 20
        if timeout_cap is not None:
            if type(timeout_cap) not in (int,float) or not math.isfinite(timeout_cap) or not 0 < timeout_cap <= cap:
                raise ReviewError('RUN_DEADLINE_EXCEEDED')
            cap = timeout_cap
        lease.guard()
        amount = Decimal(str(OPERATIONS[operation][1]))
        replay = None
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'{self.settings.workspace_id}:dense:budget',))
            row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                            (self.settings.workspace_id, lease.run_id)).fetchone()
            if not row or row['owner_token'] != lease.token or row['status'] != 'running':
                raise ReviewError('WORKER_OWNERSHIP_LOST')
            if row['cancel_requested_at']:
                raise ReviewError('CANCEL_REQUESTED')
            if row['source_revoked_at']:
                raise ReviewError('SNAPSHOT_REVOKED')
            saved = c.execute('SELECT * FROM review_call_journal WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s FOR UPDATE',
                              (self.settings.workspace_id, lease.run_id, operation, revision)).fetchone()
            if saved:
                if saved['request_hash'] != request_hash:
                    raise ReviewError('CONFIGURATION_MISMATCH')
                if saved['state'] != 'received':
                    raise OutcomeUnknown('Provider outcome unknown')
                payload = {'response':saved['response'],'usage':saved['usage']}
                if CallJournal._hash(payload) != saved['response_hash']:
                    raise ReviewError('PROVIDER_RESPONSE_INVALID')
                try:
                    replay = base64.b64decode(saved['response']['raw_base64'], validate=True)
                except (KeyError, ValueError, TypeError):
                    raise ReviewError('PROVIDER_RESPONSE_INVALID') from None
                if len(replay) > 100000:
                    raise ReviewError('PROVIDER_RESPONSE_INVALID')
            else:
                if (row['deadline_at'] - datetime.now(timezone.utc)).total_seconds() <= cap:
                    raise ReviewError('RUN_DEADLINE_EXCEEDED')
                if operation == 'embedding' and c.execute("SELECT 1 FROM review_call_journal WHERE workspace_id=%s AND operation='embedding' AND request_hash=%s AND state='submitted' LIMIT 1", (self.settings.workspace_id,request_hash)).fetchone():
                    raise OutcomeUnknown('Provider outcome unknown')
                existing = c.execute('SELECT * FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s FOR UPDATE',
                                     (self.settings.workspace_id,lease.run_id,operation,revision)).fetchone()
                if existing:
                    if existing['reserved_usd'] != amount:
                        raise ReviewError('CONFIGURATION_MISMATCH')
                else:
                    envelope = c.execute('SELECT * FROM review_budget_envelopes WHERE workspace_id=%s AND run_id=%s FOR UPDATE',
                                         (self.settings.workspace_id,lease.run_id)).fetchone()
                    if not envelope or envelope['remaining_usd'] < amount:
                        raise ReviewError('RUN_BUDGET_EXCEEDED')
                    c.execute('UPDATE review_budget_envelopes SET remaining_usd=remaining_usd-%s WHERE workspace_id=%s AND run_id=%s',
                              (amount,self.settings.workspace_id,lease.run_id))
                    c.execute('INSERT INTO review_call_budgets(workspace_id,run_id,operation,revision,admission_day,reserved_usd) VALUES(%s,%s,%s,%s,%s,%s)',
                              (self.settings.workspace_id,lease.run_id,operation,revision,envelope['admission_day'],amount))
                c.execute("INSERT INTO review_call_journal(workspace_id,run_id,operation,revision,request_hash,state,submitted_at) VALUES(%s,%s,%s,%s,%s,'submitted',statement_timestamp())",
                          (self.settings.workspace_id,lease.run_id,operation,revision,request_hash))
        if replay is not None:
            return replay
        remaining = lease.guard(cap)
        raw = provider(min(cap, remaining))
        if type(raw) is not bytes or len(raw) > 100000:
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        response = {'raw_base64':base64.b64encode(raw).decode('ascii')}
        payload = {'response':response,'usage':{}}
        with self.store.connect() as c:
            owner = c.execute('SELECT source_revoked_at FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',
                              (self.settings.workspace_id,lease.run_id)).fetchone()
            if not owner:
                raise ReviewError('WORKER_OWNERSHIP_LOST')
            if owner['source_revoked_at']:
                response = {'purged':True}
                payload = {'response':response,'usage':{}}
            updated = c.execute("UPDATE review_call_journal SET state='received',response=%s,usage=%s,response_hash=%s,received_at=statement_timestamp() WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s AND state='submitted' RETURNING run_id",
                                (Jsonb(response),Jsonb({}),CallJournal._hash(payload),self.settings.workspace_id,lease.run_id,operation,revision)).fetchone()
            if not updated:
                raise ReviewError('WORKER_OWNERSHIP_LOST')
        lease.guard()
        return raw

    def settle_call(self, lease, operation, revision, amount, *, input_tokens=None, output_tokens=None):
        if type(amount) not in (int,float) or not math.isfinite(amount) or amount < 0:
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        if input_tokens is not None and (type(input_tokens) is not int or not 0<=input_tokens<=40000):
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        if output_tokens is not None and (type(output_tokens) is not int or not 0<=output_tokens<=2000):
            raise ReviewError('PROVIDER_RESPONSE_INVALID')
        with self.store.connect() as c:
            c.execute('SELECT pg_advisory_xact_lock(hashtext(%s))',(f'{self.settings.workspace_id}:dense:budget',))
            row = c.execute('SELECT * FROM review_runs WHERE workspace_id=%s AND id=%s FOR UPDATE',(self.settings.workspace_id,lease.run_id)).fetchone()
            if not row or row['owner_token'] != lease.token or row['status'] != 'running':
                raise ReviewError('WORKER_OWNERSHIP_LOST')
            call = c.execute('SELECT * FROM review_call_budgets WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s FOR UPDATE',
                             (self.settings.workspace_id,lease.run_id,operation,revision)).fetchone()
            actual = Decimal(str(amount))
            if not call or actual > call['reserved_usd']:
                raise ReviewError('PROVIDER_RESPONSE_INVALID')
            if call['actual_usd'] is not None:
                if call['actual_usd'] != actual or call['input_tokens'] != input_tokens or call['output_tokens'] != output_tokens: raise ReviewError('CONFIGURATION_MISMATCH')
                return
            c.execute('UPDATE review_call_budgets SET actual_usd=%s,input_tokens=%s,output_tokens=%s WHERE workspace_id=%s AND run_id=%s AND operation=%s AND revision=%s',
                      (actual,input_tokens,output_tokens,self.settings.workspace_id,lease.run_id,operation,revision))
            c.execute('UPDATE review_budget_envelopes SET remaining_usd=remaining_usd+%s WHERE workspace_id=%s AND run_id=%s',
                      (call['reserved_usd']-actual,self.settings.workspace_id,lease.run_id))

    def view(self, identity):
        from .views import run_view
        return run_view(self, identity)

    def evidence_view(self, identity, evidence, registry):
        from .views import evidence_view
        return evidence_view(self, identity, evidence, registry)

    def overlap_view(self, identity, evidence, registry, graph):
        from .views import overlap_view
        return overlap_view(self, identity, evidence, registry, graph)
