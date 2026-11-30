CREATE TABLE IF NOT EXISTS contexts (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, search_id UUID NOT NULL,
 request_hash TEXT NOT NULL, result JSONB, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(id,workspace_id), UNIQUE(workspace_id,request_hash),
 FOREIGN KEY(search_id,workspace_id) REFERENCES hybrid_searches(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS context_reservations (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, context_id UUID NOT NULL,
 reserved_usd NUMERIC NOT NULL, actual_usd NUMERIC, state TEXT NOT NULL CHECK(state IN ('uncertain','settled')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(context_id,workspace_id) REFERENCES contexts(id,workspace_id) ON DELETE CASCADE
);
ALTER TABLE contexts ADD COLUMN IF NOT EXISTS audit JSONB NOT NULL DEFAULT '{}';
-- Serializes late standalone/worker payload publication with source withdrawal.
CREATE OR REPLACE FUNCTION m16_guard_context_payload() RETURNS trigger AS $$
BEGIN
 IF NEW.result IS NOT NULL AND EXISTS(
   SELECT 1 FROM hybrid_searches s JOIN hybrid_snapshot_states h ON (h.workspace_id,h.snapshot_id)=(s.workspace_id,s.snapshot_id)
   WHERE s.workspace_id=NEW.workspace_id AND s.id=NEW.search_id AND h.status='revoked'
 ) THEN RAISE EXCEPTION 'Source unavailable'; END IF;
 IF NEW.result IS NOT NULL THEN
   PERFORM h.snapshot_id FROM hybrid_searches s JOIN hybrid_snapshot_states h ON (h.workspace_id,h.snapshot_id)=(s.workspace_id,s.snapshot_id)
   WHERE s.workspace_id=NEW.workspace_id AND s.id=NEW.search_id AND h.status<>'revoked' FOR SHARE OF h;
   IF NOT FOUND THEN RAISE EXCEPTION 'Source unavailable'; END IF;
 END IF;
 RETURN NEW;
END $$ LANGUAGE plpgsql;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_context_write_guard') THEN
  CREATE TRIGGER m16_context_write_guard BEFORE INSERT OR UPDATE OF result ON contexts FOR EACH ROW EXECUTE FUNCTION m16_guard_context_payload();
 END IF;
END $$;
