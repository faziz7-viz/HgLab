-- M06 is additive. The existing dense namespace and immutable source rows stay pinned.
CREATE TABLE IF NOT EXISTS hybrid_snapshots (
 id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 dense_snapshot_id UUID NOT NULL,
 configuration_hash TEXT NOT NULL CHECK(configuration_hash ~ '^[a-f0-9]{64}$'),
 frozen JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,configuration_hash), UNIQUE(id,workspace_id),
 FOREIGN KEY(dense_snapshot_id,workspace_id) REFERENCES dense_snapshots(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS hybrid_snapshot_states (
 snapshot_id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('indexing','ready','failed','revoked')),
 payload JSONB NOT NULL,
 FOREIGN KEY(snapshot_id,workspace_id) REFERENCES hybrid_snapshots(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS hybrid_lexical_rows (
 snapshot_id UUID NOT NULL,
 workspace_id UUID NOT NULL,
 chunk_id UUID NOT NULL,
 title TEXT NOT NULL,
 section TEXT NOT NULL,
 body TEXT NOT NULL,
 metadata JSONB NOT NULL,
 identifiers TEXT[] NOT NULL,
 projection_hash TEXT NOT NULL CHECK(projection_hash ~ '^[a-f0-9]{64}$'),
 english TSVECTOR GENERATED ALWAYS AS (
   setweight(to_tsvector('english'::regconfig,title),'A') ||
   setweight(to_tsvector('english'::regconfig,section),'B') ||
   setweight(to_tsvector('english'::regconfig,body),'D')
 ) STORED,
 simple TSVECTOR GENERATED ALWAYS AS (to_tsvector('simple'::regconfig,title || ' ' || section || ' ' || body)) STORED,
 PRIMARY KEY(snapshot_id,chunk_id),
 FOREIGN KEY(snapshot_id,workspace_id) REFERENCES hybrid_snapshots(id,workspace_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS hybrid_lexical_english ON hybrid_lexical_rows USING GIN(english);
CREATE INDEX IF NOT EXISTS hybrid_lexical_simple ON hybrid_lexical_rows USING GIN(simple);
CREATE INDEX IF NOT EXISTS hybrid_lexical_identifiers ON hybrid_lexical_rows USING GIN(identifiers);
CREATE INDEX IF NOT EXISTS hybrid_lexical_scope ON hybrid_lexical_rows(workspace_id,snapshot_id);
CREATE TABLE IF NOT EXISTS hybrid_searches (
 id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL,
 snapshot_id UUID NOT NULL,
 query_hash TEXT NOT NULL CHECK(query_hash ~ '^[a-f0-9]{64}$'),
 request_hash TEXT NOT NULL CHECK(request_hash ~ '^[a-f0-9]{64}$'),
 request JSONB NOT NULL,
 result JSONB,
 audit JSONB NOT NULL DEFAULT '{}',
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(id,workspace_id),
 FOREIGN KEY(snapshot_id,workspace_id) REFERENCES hybrid_snapshots(id,workspace_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS hybrid_search_cache ON hybrid_searches(workspace_id,request_hash);
CREATE INDEX IF NOT EXISTS hybrid_queue ON hybrid_snapshot_states(workspace_id,status);
ALTER TABLE dense_reservations ADD COLUMN IF NOT EXISTS hybrid_search_id UUID;
ALTER TABLE dense_reservations DROP CONSTRAINT IF EXISTS dense_reservation_owner;
ALTER TABLE dense_reservations ADD CONSTRAINT dense_reservation_owner CHECK (
 (snapshot_id IS NOT NULL)::integer + (search_id IS NOT NULL)::integer + (hybrid_search_id IS NOT NULL)::integer = 1
);
CREATE INDEX IF NOT EXISTS dense_reservations_hybrid_search ON dense_reservations(workspace_id,hybrid_search_id);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='dense_reservation_hybrid_search_scope') THEN
 ALTER TABLE dense_reservations ADD CONSTRAINT dense_reservation_hybrid_search_scope
 FOREIGN KEY(hybrid_search_id,workspace_id) REFERENCES hybrid_searches(id,workspace_id) ON DELETE CASCADE;
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_hybrid_snapshot') THEN
 CREATE TRIGGER immutable_hybrid_snapshot BEFORE UPDATE ON hybrid_snapshots FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_hybrid_lexical_row') THEN
 CREATE TRIGGER immutable_hybrid_lexical_row BEFORE UPDATE ON hybrid_lexical_rows FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;

CREATE OR REPLACE FUNCTION m16_guard_hybrid_parent() RETURNS trigger AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM dense_snapshot_states WHERE workspace_id=NEW.workspace_id AND snapshot_id=NEW.dense_snapshot_id
               AND status<>'revoked' FOR SHARE) THEN RAISE EXCEPTION 'Source unavailable'; END IF;
 RETURN NEW;
END $$ LANGUAGE plpgsql;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_hybrid_parent_guard') THEN
  CREATE TRIGGER m16_hybrid_parent_guard BEFORE INSERT ON hybrid_snapshots FOR EACH ROW EXECUTE FUNCTION m16_guard_hybrid_parent();
 END IF;
END $$;

-- Replace the development-era broad propagation trigger. Metadata revisions
-- are invalidated by the document-specific trigger below, within the same transaction.
DROP TRIGGER IF EXISTS m16_dense_child_invalidation ON dense_snapshot_states;
DROP FUNCTION IF EXISTS revoke_hybrid_children();

-- A superseded snapshot retains its historical content until an actual withdrawal.
ALTER TABLE hybrid_snapshot_states ADD COLUMN IF NOT EXISTS metadata_superseded boolean NOT NULL DEFAULT false;

CREATE OR REPLACE FUNCTION revoke_hybrid_changed_metadata() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 UPDATE hybrid_snapshot_states st SET status='revoked',metadata_superseded=true,payload=st.payload ||
  '{"status":"revoked","retryable":false,"error_code":"SNAPSHOT_REVOKED"}'::jsonb
 WHERE st.workspace_id=NEW.workspace_id AND st.status<>'revoked' AND st.snapshot_id IN
   (SELECT h.id FROM hybrid_snapshots h JOIN dense_members m
    ON (m.workspace_id,m.snapshot_id)=(h.workspace_id,h.dense_snapshot_id)
    WHERE m.workspace_id=NEW.workspace_id AND m.document_id=NEW.id
     AND m.metadata_revision_id IS DISTINCT FROM NEW.metadata_revision_id);
 RETURN NEW;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_metadata_snapshot_invalidation_child') THEN
  CREATE TRIGGER m16_metadata_snapshot_invalidation_child AFTER UPDATE OF metadata_revision_id ON documents
   FOR EACH ROW WHEN (OLD.metadata_revision_id IS DISTINCT FROM NEW.metadata_revision_id)
   EXECUTE FUNCTION revoke_hybrid_changed_metadata();
 END IF;
END $$;
