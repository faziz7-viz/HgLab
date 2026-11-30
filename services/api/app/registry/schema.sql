CREATE TABLE IF NOT EXISTS registry_datasets (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 kind TEXT NOT NULL CHECK(kind IN ('research','illustrative')), label TEXT NOT NULL, slug TEXT,
 revision INTEGER NOT NULL DEFAULT 0, UNIQUE(id,workspace_id), UNIQUE(workspace_id,kind,slug)
);
CREATE UNIQUE INDEX IF NOT EXISTS registry_one_research ON registry_datasets(workspace_id) WHERE kind='research';
CREATE TABLE IF NOT EXISTS registry_record_revisions (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, dataset_id UUID NOT NULL, record_id UUID NOT NULL,
 type TEXT NOT NULL, revision INTEGER NOT NULL, payload JSONB NOT NULL,
 UNIQUE(dataset_id,record_id,revision), FOREIGN KEY(dataset_id,workspace_id) REFERENCES registry_datasets(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS registry_snapshots (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, dataset_id UUID NOT NULL, revision INTEGER NOT NULL, payload JSONB NOT NULL,
 UNIQUE(dataset_id,revision), FOREIGN KEY(dataset_id,workspace_id) REFERENCES registry_datasets(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS registry_assertions (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, dataset_id UUID NOT NULL, payload JSONB NOT NULL,
 FOREIGN KEY(dataset_id,workspace_id) REFERENCES registry_datasets(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS registry_reviews (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, dataset_id UUID NOT NULL, payload JSONB NOT NULL,
 FOREIGN KEY(dataset_id,workspace_id) REFERENCES registry_datasets(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS registry_assessments (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL, dataset_id UUID NOT NULL, draft_id UUID, payload JSONB NOT NULL,
 FOREIGN KEY(dataset_id,workspace_id) REFERENCES registry_datasets(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS registry_draft_pins (
 draft_id UUID PRIMARY KEY, workspace_id UUID NOT NULL, snapshot_id UUID NOT NULL, assessment_id UUID NOT NULL,
 FOREIGN KEY(draft_id,workspace_id) REFERENCES evidence_drafts(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS registry_assessment_keys (
 workspace_id UUID NOT NULL, key UUID NOT NULL, draft_id UUID NOT NULL, assessment_id UUID NOT NULL,
 PRIMARY KEY(workspace_id,key)
);
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['registry_record_revisions','registry_snapshots','registry_assertions','registry_reviews','registry_assessments','registry_draft_pins','registry_assessment_keys'] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_' || t) THEN
   EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update()', 'immutable_' || t,t);
  END IF;
 END LOOP;
END $$;
ALTER TABLE evidence_drafts ADD COLUMN IF NOT EXISTS registry_required BOOLEAN NOT NULL DEFAULT FALSE;
CREATE OR REPLACE FUNCTION registry_reject_direct_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF pg_trigger_depth() > 1 THEN RETURN OLD; END IF;
 IF TG_TABLE_NAME IN ('registry_assertions','registry_record_revisions','registry_reviews') THEN
  IF EXISTS (SELECT 1 FROM source_removal_registry t JOIN source_removals r ON r.id=t.removal_id
       JOIN documents d ON (d.workspace_id,d.id)=(r.workspace_id,r.document_id)
       WHERE t.kind=TG_TABLE_NAME AND t.id=OLD.id AND r.workspace_id=OLD.workspace_id AND d.state='removed') THEN
   RETURN OLD;
  END IF;
 END IF;
 RAISE EXCEPTION 'registry history is immutable';
END $$;
DO $$ DECLARE t TEXT; BEGIN
 FOREACH t IN ARRAY ARRAY['registry_record_revisions','registry_snapshots','registry_assertions','registry_reviews','registry_assessments','registry_draft_pins','registry_assessment_keys'] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_' || t || '_delete') THEN
   EXECUTE format('CREATE TRIGGER %I BEFORE DELETE ON %I FOR EACH ROW EXECUTE FUNCTION registry_reject_direct_delete()', 'immutable_' || t || '_delete',t);
  END IF;
 END LOOP;
END $$;
ALTER TABLE registry_draft_pins ADD COLUMN IF NOT EXISTS assessment_hash TEXT;

CREATE OR REPLACE FUNCTION guard_registry_assertion_source() RETURNS trigger AS $$
BEGIN
 IF NEW.payload ? '_draft_id' THEN
  PERFORM id FROM registry_datasets WHERE workspace_id=NEW.workspace_id AND id=NEW.dataset_id FOR SHARE;
  PERFORM id FROM documents WHERE workspace_id=NEW.workspace_id AND id::text=NEW.payload->>'document_id' AND state<>'removed' FOR SHARE;
  IF NOT FOUND THEN RAISE EXCEPTION 'Source unavailable'; END IF;
  PERFORM h.snapshot_id FROM evidence_drafts d JOIN contexts c ON (c.workspace_id,c.id)=(d.workspace_id,d.context_id)
   JOIN hybrid_searches s ON (s.workspace_id,s.id)=(c.workspace_id,c.search_id)
   JOIN hybrid_snapshot_states h ON (h.workspace_id,h.snapshot_id)=(s.workspace_id,s.snapshot_id)
   WHERE d.workspace_id=NEW.workspace_id AND d.id::text=NEW.payload->>'_draft_id' AND h.status<>'revoked' FOR SHARE OF h;
  IF NOT FOUND THEN RAISE EXCEPTION 'Source unavailable'; END IF;
 END IF;
 RETURN NEW;
END $$ LANGUAGE plpgsql;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_registry_assertion_guard') THEN
  CREATE TRIGGER m16_registry_assertion_guard BEFORE INSERT ON registry_assertions FOR EACH ROW EXECUTE FUNCTION guard_registry_assertion_source();
 END IF;
END $$;
