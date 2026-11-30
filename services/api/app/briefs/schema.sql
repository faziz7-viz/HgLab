CREATE TABLE IF NOT EXISTS briefs (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 run_id uuid NOT NULL, current_revision_id uuid, basis_hash text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT statement_timestamp(), source_revoked_at timestamptz,
 UNIQUE(id,workspace_id), FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_revisions (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, brief_id uuid NOT NULL, revision integer NOT NULL CHECK(revision BETWEEN 1 AND 100),
 parent_revision_id uuid, content_hash text NOT NULL, basis_hash text NOT NULL, provenance jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
 UNIQUE(id,workspace_id), UNIQUE(brief_id,revision),
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_revision_content (
 revision_id uuid PRIMARY KEY, workspace_id uuid NOT NULL, brief_id uuid NOT NULL, payload jsonb NOT NULL,
 FOREIGN KEY(revision_id,workspace_id) REFERENCES brief_revisions(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_source_dependencies (
 workspace_id uuid NOT NULL, brief_id uuid NOT NULL, document_id uuid NOT NULL,
 PRIMARY KEY(workspace_id,brief_id,document_id),
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS brief_source_removal ON brief_source_dependencies(workspace_id,document_id);
CREATE TABLE IF NOT EXISTS brief_verifications (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, brief_id uuid NOT NULL, revision_id uuid NOT NULL,
 payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
 UNIQUE(id,workspace_id), FOREIGN KEY(revision_id,workspace_id) REFERENCES brief_revisions(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_reviews (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, brief_id uuid NOT NULL, revision_id uuid NOT NULL,
 verification_id uuid NOT NULL, payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
 UNIQUE(id,workspace_id), FOREIGN KEY(revision_id,workspace_id) REFERENCES brief_revisions(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(verification_id,workspace_id) REFERENCES brief_verifications(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_review_content (
 review_id uuid PRIMARY KEY, workspace_id uuid NOT NULL, brief_id uuid NOT NULL, reason text NOT NULL,
 FOREIGN KEY(review_id,workspace_id) REFERENCES brief_reviews(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_exports (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, brief_id uuid NOT NULL, revision_id uuid NOT NULL,
 metadata jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
 UNIQUE(id,workspace_id), FOREIGN KEY(revision_id,workspace_id) REFERENCES brief_revisions(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_export_content (
 export_id uuid PRIMARY KEY, workspace_id uuid NOT NULL, brief_id uuid NOT NULL, content text NOT NULL,
 FOREIGN KEY(export_id,workspace_id) REFERENCES brief_exports(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS brief_operation_keys (
 workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE, key uuid NOT NULL,
 operation text NOT NULL, request_hash text NOT NULL, brief_id uuid NOT NULL, revision_id uuid NOT NULL,
 export_id uuid, PRIMARY KEY(workspace_id,key),
 FOREIGN KEY(brief_id,workspace_id) REFERENCES briefs(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(revision_id,workspace_id) REFERENCES brief_revisions(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(export_id,workspace_id) REFERENCES brief_exports(id,workspace_id) ON DELETE CASCADE
);
ALTER TABLE brief_operation_keys ADD COLUMN IF NOT EXISTS verification_id uuid;
ALTER TABLE brief_operation_keys ADD COLUMN IF NOT EXISTS review_id uuid;
DO $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conname='brief_operation_verification_fk' AND conrelid='brief_operation_keys'::regclass) THEN
  ALTER TABLE brief_operation_keys ADD CONSTRAINT brief_operation_verification_fk FOREIGN KEY(verification_id,workspace_id) REFERENCES brief_verifications(id,workspace_id) ON DELETE CASCADE;
 END IF;
 IF NOT EXISTS(SELECT 1 FROM pg_constraint WHERE conname='brief_operation_review_fk' AND conrelid='brief_operation_keys'::regclass) THEN
  ALTER TABLE brief_operation_keys ADD CONSTRAINT brief_operation_review_fk FOREIGN KEY(review_id,workspace_id) REFERENCES brief_reviews(id,workspace_id) ON DELETE CASCADE;
 END IF;
END $$;
DO $$ DECLARE name text; BEGIN
 FOREACH name IN ARRAY ARRAY['brief_revisions','brief_verifications','brief_reviews','brief_exports'] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_'||name AND tgrelid=name::regclass) THEN
   EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update()', 'immutable_'||name,name);
  END IF;
 END LOOP;
END $$;
CREATE OR REPLACE FUNCTION purge_m12_removed_document() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.state='removed' AND OLD.state IS DISTINCT FROM NEW.state THEN
  UPDATE briefs b SET source_revoked_at=COALESCE(b.source_revoked_at,statement_timestamp())
   WHERE b.workspace_id=NEW.workspace_id AND EXISTS(SELECT 1 FROM brief_source_dependencies d WHERE d.workspace_id=b.workspace_id AND d.brief_id=b.id AND d.document_id=NEW.id);
  DELETE FROM brief_revision_content x USING briefs b WHERE b.workspace_id=NEW.workspace_id AND x.workspace_id=b.workspace_id AND x.brief_id=b.id AND b.source_revoked_at IS NOT NULL;
  DELETE FROM brief_review_content x USING briefs b WHERE b.workspace_id=NEW.workspace_id AND x.workspace_id=b.workspace_id AND x.brief_id=b.id AND b.source_revoked_at IS NOT NULL;
  DELETE FROM brief_export_content x USING briefs b WHERE b.workspace_id=NEW.workspace_id AND x.workspace_id=b.workspace_id AND x.brief_id=b.id AND b.source_revoked_at IS NOT NULL;
 END IF;
 RETURN NEW;
END $$;
DO $$ BEGIN
 IF NOT EXISTS(SELECT 1 FROM pg_trigger WHERE tgname='m12_document_removal_purge' AND tgrelid='documents'::regclass) THEN
  CREATE TRIGGER m12_document_removal_purge AFTER UPDATE OF state ON documents FOR EACH ROW EXECUTE FUNCTION purge_m12_removed_document();
 END IF;
END $$;

ALTER TABLE brief_operation_keys ADD COLUMN IF NOT EXISTS body_sha256 text CHECK(body_sha256 ~ '^[a-f0-9]{64}$');
CREATE TABLE IF NOT EXISTS brief_retired_operation_keys (
 workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 key uuid NOT NULL, binding jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
 PRIMARY KEY(workspace_id,key)
);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_brief_retired_operation_keys' AND tgrelid='brief_retired_operation_keys'::regclass) THEN
  CREATE TRIGGER immutable_brief_retired_operation_keys BEFORE UPDATE ON brief_retired_operation_keys FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;

-- A snapshot can be revoked by canonical source revalidation without a document removal.
-- Content tables are separate from the locked revision/header rows used during revalidation.
CREATE OR REPLACE FUNCTION purge_external_brief_content() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.source_revoked_at IS NOT NULL AND OLD.source_revoked_at IS NULL AND NEW.profile->>'include_open_targets'='true' THEN
  DELETE FROM brief_revision_content x USING briefs b WHERE b.workspace_id=NEW.workspace_id AND b.run_id=NEW.id AND x.brief_id=b.id;
  DELETE FROM brief_review_content x USING briefs b WHERE b.workspace_id=NEW.workspace_id AND b.run_id=NEW.id AND x.brief_id=b.id;
  DELETE FROM brief_export_content x USING briefs b WHERE b.workspace_id=NEW.workspace_id AND b.run_id=NEW.id AND x.brief_id=b.id;
 END IF;
 RETURN NEW;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m15_brief_revocation') THEN
  CREATE TRIGGER m15_brief_revocation AFTER UPDATE OF source_revoked_at ON review_runs FOR EACH ROW EXECUTE FUNCTION purge_external_brief_content();
 END IF;
END $$;
