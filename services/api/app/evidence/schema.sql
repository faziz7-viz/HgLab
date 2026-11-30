CREATE TABLE IF NOT EXISTS evidence_drafts (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 context_id UUID NOT NULL, request_hash TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed')),
 result JSONB NOT NULL, audit JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,request_hash), UNIQUE(id,workspace_id)
);
CREATE TABLE IF NOT EXISTS evidence_draft_revisions (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, draft_id UUID NOT NULL, revision INTEGER NOT NULL,
 payload JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(draft_id,revision), FOREIGN KEY(draft_id,workspace_id) REFERENCES evidence_drafts(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS evidence_reservations (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 draft_id UUID NOT NULL, reserved_usd NUMERIC NOT NULL CHECK(reserved_usd>=0), actual_usd NUMERIC,
 state TEXT NOT NULL CHECK(state IN ('reserved','uncertain','settled')), created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS evidence_call_reservations (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 draft_id UUID NOT NULL, stage TEXT NOT NULL, reserved_usd NUMERIC NOT NULL CHECK(reserved_usd>=0), actual_usd NUMERIC,
 state TEXT NOT NULL CHECK(state IN ('uncertain','settled')), created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_evidence_draft_revision') THEN
  CREATE TRIGGER immutable_evidence_draft_revision BEFORE UPDATE ON evidence_draft_revisions FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS evidence_stage_history (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, draft_id UUID NOT NULL, revision INTEGER NOT NULL,
 stage TEXT NOT NULL CHECK(stage IN ('draft_proposal','draft_verified','repair_proposal','repair_verified')),
 payload JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(draft_id,workspace_id) REFERENCES evidence_drafts(id,workspace_id) ON DELETE CASCADE
);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_evidence_stage_history') THEN
  CREATE TRIGGER immutable_evidence_stage_history BEFORE UPDATE ON evidence_stage_history FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;
-- Extend the existing M08 history constraint without discarding earlier rows.
ALTER TABLE evidence_stage_history DROP CONSTRAINT IF EXISTS evidence_stage_history_stage_check;
ALTER TABLE evidence_stage_history ADD CONSTRAINT evidence_stage_history_stage_check
 CHECK(stage IN ('extraction_proposal','extraction_checked','draft_proposal','draft_verified','repair_proposal','repair_verified'));

CREATE OR REPLACE FUNCTION m16_guard_evidence_payload() RETURNS trigger AS $$
DECLARE ctx uuid;
BEGIN
 IF TG_TABLE_NAME='evidence_drafts' THEN
  IF NEW.result='{}'::jsonb THEN RETURN NEW; END IF;
  ctx=NEW.context_id;
 ELSE
  SELECT context_id INTO ctx FROM evidence_drafts WHERE workspace_id=NEW.workspace_id AND id=NEW.draft_id;
 END IF;
 -- Some reservation/recovery fixtures intentionally have no scientific source.
 -- A known revoked source can never acquire new evidence bytes.
 IF EXISTS(SELECT 1 FROM contexts c WHERE c.workspace_id=NEW.workspace_id AND c.id=ctx) THEN
  PERFORM h.snapshot_id FROM contexts c JOIN hybrid_searches s ON (s.workspace_id,s.id)=(c.workspace_id,c.search_id)
  JOIN hybrid_snapshot_states h ON (h.workspace_id,h.snapshot_id)=(s.workspace_id,s.snapshot_id)
  WHERE c.workspace_id=NEW.workspace_id AND c.id=ctx AND h.status<>'revoked' FOR SHARE OF h;
  IF NOT FOUND THEN
   IF TG_TABLE_NAME='evidence_drafts' AND TG_OP='UPDATE' THEN
    -- Let an active draft release its reservation without restoring evidence.
    IF (NEW.status='failed' AND OLD.status IN ('queued','running')) OR
       (NEW.status='running' AND OLD.status='queued' AND NEW.workflow_run_id IS NULL) THEN
     NEW.result='{}'::jsonb;
     RETURN NEW;
    END IF;
   END IF;
   RAISE EXCEPTION 'Source unavailable';
  END IF;
 END IF;
 RETURN NEW;
END $$ LANGUAGE plpgsql;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_draft_write_guard') THEN
  CREATE TRIGGER m16_draft_write_guard BEFORE INSERT OR UPDATE OF result ON evidence_drafts FOR EACH ROW EXECUTE FUNCTION m16_guard_evidence_payload();
  CREATE TRIGGER m16_draft_revision_guard BEFORE INSERT ON evidence_draft_revisions FOR EACH ROW EXECUTE FUNCTION m16_guard_evidence_payload();
  CREATE TRIGGER m16_draft_stage_guard BEFORE INSERT ON evidence_stage_history FOR EACH ROW EXECUTE FUNCTION m16_guard_evidence_payload();
 END IF;
END $$;
