"""Explicit bounded graph projection worker; never calls external model providers."""
import argparse
import time
from datetime import datetime, timezone
from uuid import UUID
from psycopg.types.json import Jsonb
from app.config import Settings
from app.registry.service import RegistryService
from .manifest import build_manifest, digest
from .provider import GraphProvider
from .store import VERSION
from .deadline import bounded, check, source_phase


@bounded
def run_event(settings, identity, *, replay=False, provider=None):
    start = time.monotonic()
    registry = RegistryService(settings)
    provider = provider or GraphProvider(settings)
    try:
        with registry.store.connect() as c:
            c.execute("SET lock_timeout = '3s'")
            row=c.execute('SELECT * FROM graph_events WHERE id=%s AND workspace_id=%s',(identity,settings.workspace_id)).fetchone()
            if not row: raise ValueError('Unknown event')
            lockname=f'{settings.workspace_id}:graph:{row["snapshot_id"]}'
            locked=c.execute('SELECT pg_try_advisory_lock(hashtext(%s)) AS locked',(lockname,)).fetchone()['locked']
            if not locked: return False
            try:
                row=c.execute('SELECT * FROM graph_events WHERE id=%s AND workspace_id=%s FOR UPDATE',(identity,settings.workspace_id)).fetchone()
                # Once the session lock is ours, a processing row belongs to an interrupted worker.
                if c.execute("SELECT 1 FROM source_removal_targets t JOIN source_removals r ON r.id=t.removal_id "
                             "WHERE r.workspace_id=%s AND t.store='graph' AND t.scope=%s AND t.target=%s",
                             (settings.workspace_id,str(row['dataset_id']),str(row['snapshot_id']))).fetchone():
                    return False
                if row['attempt']>=3:
                    if row['status']=='processing':
                        c.execute("UPDATE graph_events SET status='failed',finished_at=now(),next_attempt_at=NULL,last_error='Projection attempt interrupted.' WHERE id=%s",(identity,))
                        c.commit()
                    return False
                if row['status']=='completed' and not replay: return False
                if not replay and row['next_attempt_at'] and row['next_attempt_at']>datetime.now(timezone.utc): return False
                c.execute("UPDATE graph_events SET status='processing',attempt=attempt+1,started_at=now(),finished_at=NULL,last_error=NULL WHERE id=%s",(identity,))
                c.commit()
                target={'workspace_id':str(settings.workspace_id),'dataset_id':str(row['dataset_id']),'snapshot_id':str(row['snapshot_id']),
                        'target_revision':row['target_revision'],'projection_version':VERSION}
                if row['projection_version']!=VERSION or row['input_hash']!=digest(target): raise RuntimeError('Invalid event target')
                with source_phase(): detail=registry._snapshot_detail(c,row['snapshot_id'])
                if detail['snapshot']['dataset_id']!=str(row['dataset_id']) or detail['snapshot']['revision']!=row['target_revision']: raise RuntimeError('Invalid snapshot target')
                dataset=c.execute('SELECT kind FROM registry_datasets WHERE id=%s AND workspace_id=%s',(row['dataset_id'],settings.workspace_id)).fetchone()
                docs={a['document_id'] for a in detail['assertions']}
                manifest=build_manifest(detail,docs,dataset['kind'])
                if time.monotonic()-start>=30: raise TimeoutError()
                check(15)
                provider.write(settings.workspace_id,row['dataset_id'],row['snapshot_id'],row['target_revision'],manifest)
                check(9)
                actual=provider.read(settings.workspace_id,row['dataset_id'],row['snapshot_id'],row['target_revision'])
                if actual != manifest: raise RuntimeError('Projection mismatch')
                with source_phase(): after=registry._snapshot_detail(c,row['snapshot_id'])
                if build_manifest(after,{a['document_id'] for a in after['assertions']},dataset['kind']) != manifest or time.monotonic()-start>=30: raise RuntimeError('Source unavailable')
                check(3)
                c.execute('''INSERT INTO graph_receipts(event_id,manifest_hash,manifest,target_revision) VALUES(%s,%s,%s,%s)
                    ON CONFLICT(event_id) DO UPDATE SET manifest_hash=EXCLUDED.manifest_hash,manifest=EXCLUDED.manifest,target_revision=EXCLUDED.target_revision,created_at=now()''',
                    (identity,digest(manifest),Jsonb(manifest),row['target_revision']))
                c.execute("UPDATE graph_events SET status='completed',finished_at=now(),next_attempt_at=NULL,last_error=NULL WHERE id=%s",(identity,))
                c.commit()
            except Exception:
                c.rollback()
                c.execute("UPDATE graph_events SET status='failed',finished_at=now(),next_attempt_at=CASE WHEN attempt<3 THEN now()+interval '5 seconds' ELSE NULL END,last_error='Projection attempt failed.' WHERE id=%s AND workspace_id=%s AND status='processing'",(identity,settings.workspace_id))
                c.commit()
                return False
            finally:
                c.execute('SELECT pg_advisory_unlock(hashtext(%s))',(lockname,))
        return True
    except Exception:
        return False
    finally:
        provider.close()


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--once',action='store_true')
    group.add_argument('--replay-event',type=UUID)
    args=parser.parse_args(); settings=Settings(); registry=RegistryService(settings)
    if args.replay_event: identity=args.replay_event
    else:
        with registry.store.connect() as c:
            row=c.execute("""SELECT e.id FROM graph_events e WHERE e.workspace_id=%s AND e.status IN ('pending','failed','processing')
               AND e.attempt<3 AND (e.next_attempt_at IS NULL OR e.next_attempt_at<=now()) AND NOT EXISTS (
                 SELECT 1 FROM source_removal_targets t JOIN source_removals r ON r.id=t.removal_id
                  WHERE r.workspace_id=e.workspace_id AND t.store='graph' AND t.scope=e.dataset_id::text AND t.target=e.snapshot_id::text)
               ORDER BY e.created_at,e.id LIMIT 1""",(settings.workspace_id,)).fetchone()
        if not row: return
        identity=row['id']
    if not run_event(settings,identity,replay=bool(args.replay_event)): raise SystemExit(1)

if __name__ == '__main__': main()
