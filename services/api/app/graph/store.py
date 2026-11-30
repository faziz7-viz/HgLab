"""Durable graph sidecars, created alongside immutable registry snapshots."""
from uuid import uuid4
from datetime import timezone
from .manifest import digest

VERSION = 'm10-v1'


def enqueue_snapshot(c, workspace, snapshot):
    identity = uuid4()
    target = {'workspace_id': str(workspace), 'dataset_id': snapshot['dataset_id'],
              'snapshot_id': snapshot['id'], 'target_revision': snapshot['revision'], 'projection_version': VERSION}
    return c.execute('''INSERT INTO graph_events(id,workspace_id,dataset_id,snapshot_id,target_revision,projection_version,input_hash,status)
        VALUES(%s,%s,%s,%s,%s,%s,%s,'pending') ON CONFLICT(workspace_id,snapshot_id,projection_version)
        DO UPDATE SET snapshot_id=graph_events.snapshot_id RETURNING *''',
        (identity, workspace, snapshot['dataset_id'], snapshot['id'], snapshot['revision'], VERSION, digest(target))).fetchone()


def event_wire(row):
    if row is None: return None
    def stamp(value): return value.astimezone(timezone.utc).isoformat() if value else None
    return {'id': str(row['id']), 'dataset_id': str(row['dataset_id']), 'evidence_registry_snapshot_id': str(row['snapshot_id']),
            'target_revision': row['target_revision'], 'projection_version': row['projection_version'], 'status': row['status'],
            'attempt': row['attempt'], 'max_attempts': 3, 'next_attempt_at': stamp(row['next_attempt_at']),
            'last_error': row['last_error'], 'created_at': stamp(row['created_at']), 'started_at': stamp(row['started_at']),
            'finished_at': stamp(row['finished_at'])}
