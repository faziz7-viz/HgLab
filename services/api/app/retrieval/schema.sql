-- Additive M05: M04 source and chunk payloads remain immutable.
CREATE UNIQUE INDEX IF NOT EXISTS metadata_revisions_scoped ON document_metadata_revisions(id,workspace_id,document_id);
CREATE UNIQUE INDEX IF NOT EXISTS chunks_scoped ON chunks(id,workspace_id,chunk_set_id);
CREATE TABLE IF NOT EXISTS dense_snapshots (
 id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 configuration_hash TEXT NOT NULL CHECK(configuration_hash ~ '^[a-f0-9]{64}$'),
 namespace TEXT NOT NULL,
 index_name TEXT,
 frozen JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,configuration_hash), UNIQUE(id,workspace_id)
);
CREATE TABLE IF NOT EXISTS dense_members (
 snapshot_id UUID NOT NULL,
 workspace_id UUID NOT NULL,
 document_id UUID NOT NULL,
 version_id UUID NOT NULL,
 metadata_revision_id UUID NOT NULL,
 chunk_set_id UUID NOT NULL,
 payload JSONB NOT NULL,
 PRIMARY KEY(snapshot_id,document_id),
 FOREIGN KEY(snapshot_id,workspace_id) REFERENCES dense_snapshots(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(chunk_set_id,workspace_id,document_id,version_id) REFERENCES chunk_sets(id,workspace_id,document_id,document_version_id) ON DELETE CASCADE,
 FOREIGN KEY(metadata_revision_id,workspace_id,document_id) REFERENCES document_metadata_revisions(id,workspace_id,document_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS dense_snapshot_states (
 snapshot_id UUID PRIMARY KEY REFERENCES dense_snapshots(id) ON DELETE CASCADE,
 workspace_id UUID NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('indexing','dense_ready','failed','revoked')),
 payload JSONB NOT NULL,
 FOREIGN KEY(snapshot_id,workspace_id) REFERENCES dense_snapshots(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS dense_idempotency (
 workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 operation TEXT NOT NULL,
 key UUID NOT NULL,
 request_hash TEXT NOT NULL,
 object_id UUID NOT NULL,
 PRIMARY KEY(workspace_id,operation,key)
);
CREATE TABLE IF NOT EXISTS dense_vectors (
 workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 input_hash TEXT NOT NULL,
 config_hash TEXT NOT NULL,
 vector JSONB NOT NULL,
 fingerprint TEXT NOT NULL,
 PRIMARY KEY(workspace_id,input_hash,config_hash)
);
CREATE TABLE IF NOT EXISTS dense_reservations (
 id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 operation_key TEXT NOT NULL,
 snapshot_id UUID,
 search_id UUID,
 reserved_usd DOUBLE PRECISION NOT NULL CHECK(reserved_usd >= 0),
 actual_usd DOUBLE PRECISION,
 input_tokens INTEGER,
 state TEXT NOT NULL CHECK(state IN ('uncertain','settled')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,operation_key)
);
CREATE TABLE IF NOT EXISTS dense_searches (
 id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL,
 snapshot_id UUID NOT NULL,
 query_hash TEXT NOT NULL,
 result JSONB,
 audit JSONB NOT NULL DEFAULT '{}',
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(snapshot_id,workspace_id) REFERENCES dense_snapshots(id,workspace_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS dense_queue ON dense_snapshot_states(workspace_id,status);
CREATE INDEX IF NOT EXISTS dense_search_cache ON dense_searches(workspace_id,snapshot_id,query_hash);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_dense_snapshot') THEN
 CREATE TRIGGER immutable_dense_snapshot BEFORE UPDATE ON dense_snapshots FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_dense_member') THEN
 CREATE TRIGGER immutable_dense_member BEFORE UPDATE ON dense_members FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;

ALTER TABLE dense_searches ADD COLUMN IF NOT EXISTS audit JSONB NOT NULL DEFAULT '{}';

ALTER TABLE dense_snapshots ADD COLUMN IF NOT EXISTS index_name TEXT;

-- Every charge belongs to a stable snapshot or search, independently of stages.
ALTER TABLE dense_reservations ADD COLUMN IF NOT EXISTS snapshot_id UUID;
ALTER TABLE dense_reservations ADD COLUMN IF NOT EXISTS search_id UUID;
CREATE UNIQUE INDEX IF NOT EXISTS dense_search_scoped_identity ON dense_searches(id,workspace_id);
CREATE INDEX IF NOT EXISTS dense_reservations_snapshot ON dense_reservations(workspace_id,snapshot_id);
CREATE INDEX IF NOT EXISTS dense_reservations_search ON dense_reservations(workspace_id,search_id);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='dense_reservation_owner') THEN
 ALTER TABLE dense_reservations ADD CONSTRAINT dense_reservation_owner CHECK ((snapshot_id IS NOT NULL)::integer + (search_id IS NOT NULL)::integer = 1);
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='dense_reservation_snapshot_scope') THEN
 ALTER TABLE dense_reservations ADD CONSTRAINT dense_reservation_snapshot_scope FOREIGN KEY(snapshot_id,workspace_id) REFERENCES dense_snapshots(id,workspace_id) ON DELETE CASCADE;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='dense_reservation_search_scope') THEN
 ALTER TABLE dense_reservations ADD CONSTRAINT dense_reservation_search_scope FOREIGN KEY(search_id,workspace_id) REFERENCES dense_searches(id,workspace_id) ON DELETE CASCADE;
 END IF;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_dense_member_guard') THEN
  CREATE TRIGGER m16_dense_member_guard BEFORE INSERT ON dense_members FOR EACH ROW EXECUTE FUNCTION reject_removed_source_publication();
 END IF;
END $$;

CREATE OR REPLACE FUNCTION revoke_changed_metadata_snapshots() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 UPDATE dense_snapshot_states st SET status='revoked',payload=st.payload ||
  '{"status":"revoked","retryable":false,"error_code":"SNAPSHOT_REVOKED"}'::jsonb
 WHERE st.workspace_id=NEW.workspace_id AND st.status<>'revoked' AND st.snapshot_id IN
   (SELECT m.snapshot_id FROM dense_members m WHERE m.workspace_id=NEW.workspace_id
    AND m.document_id=NEW.id AND m.metadata_revision_id IS DISTINCT FROM NEW.metadata_revision_id);
 RETURN NEW;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_metadata_snapshot_invalidation') THEN
  CREATE TRIGGER m16_metadata_snapshot_invalidation AFTER UPDATE OF metadata_revision_id ON documents
   FOR EACH ROW WHEN (OLD.metadata_revision_id IS DISTINCT FROM NEW.metadata_revision_id)
   EXECUTE FUNCTION revoke_changed_metadata_snapshots();
 END IF;
END $$;
