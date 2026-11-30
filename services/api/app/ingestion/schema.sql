CREATE TABLE IF NOT EXISTS ingestion_workspaces (
 id UUID PRIMARY KEY, name TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), settings_revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS documents (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 metadata JSONB NOT NULL, identity_status TEXT NOT NULL, state TEXT NOT NULL,
 warnings JSONB NOT NULL DEFAULT '[]', created_at TIMESTAMPTZ NOT NULL DEFAULT now(), latest_version_id UUID, metadata_revision_id UUID
);
CREATE TABLE IF NOT EXISTS document_metadata_revisions (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE, revision INTEGER NOT NULL,
 metadata JSONB NOT NULL, provenance JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(document_id,revision)
);
CREATE TABLE IF NOT EXISTS document_versions (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
 metadata_revision_id UUID NOT NULL REFERENCES document_metadata_revisions(id) ON DELETE CASCADE,
 content_hash TEXT NOT NULL, parser_version TEXT NOT NULL, payload JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE(document_id,content_hash,parser_version)
);
CREATE INDEX IF NOT EXISTS document_versions_content ON document_versions(workspace_id,content_hash,parser_version);
-- A failed/reviewed parse is immutable history, not a successful parse cache.
-- A later permitted import may publish a useful parse of the same bytes.
ALTER TABLE document_versions DROP CONSTRAINT IF EXISTS document_versions_document_id_content_hash_parser_version_key;
CREATE UNIQUE INDEX IF NOT EXISTS document_versions_successful_content
 ON document_versions(document_id,content_hash,parser_version)
 WHERE payload->>'parse_status'='parsed';
CREATE TABLE IF NOT EXISTS source_spans (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 document_version_id UUID NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE, ordinal INTEGER NOT NULL,
 payload JSONB NOT NULL, UNIQUE(document_version_id,ordinal)
);
CREATE TABLE IF NOT EXISTS ingestion_jobs (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE, input_hash TEXT NOT NULL, payload JSONB NOT NULL,
 status TEXT NOT NULL DEFAULT 'received', stage TEXT NOT NULL DEFAULT 'received', attempt INTEGER NOT NULL DEFAULT 0,
 retryable BOOLEAN NOT NULL DEFAULT FALSE, error_code TEXT, trace_id UUID NOT NULL, trace_delivery_status TEXT NOT NULL,
 duplicate BOOLEAN NOT NULL DEFAULT FALSE, version_id UUID REFERENCES document_versions(id) ON DELETE CASCADE,
 checkpoint JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT now(), completed_at TIMESTAMPTZ,
 UNIQUE(workspace_id,input_hash)
);
CREATE TABLE IF NOT EXISTS ingestion_request_keys (
 workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE, key TEXT NOT NULL,
 input_hash TEXT NOT NULL, job_id UUID NOT NULL REFERENCES ingestion_jobs(id) ON DELETE CASCADE, PRIMARY KEY(workspace_id,key)
);
CREATE TABLE IF NOT EXISTS ingestion_events (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 job_id UUID NOT NULL REFERENCES ingestion_jobs(id) ON DELETE CASCADE, stage TEXT NOT NULL, status TEXT NOT NULL,
 started_at TIMESTAMPTZ NOT NULL DEFAULT now(), ended_at TIMESTAMPTZ, elapsed_ms INTEGER, error_code TEXT
);
CREATE OR REPLACE FUNCTION reject_source_revision_update() RETURNS trigger AS $$
BEGIN RAISE EXCEPTION 'Published source records are immutable'; END; $$ LANGUAGE plpgsql;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_document_version') THEN
  CREATE TRIGGER immutable_document_version BEFORE UPDATE ON document_versions FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
  CREATE TRIGGER immutable_metadata_revision BEFORE UPDATE ON document_metadata_revisions FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
  CREATE TRIGGER immutable_source_span BEFORE UPDATE ON source_spans FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;

CREATE TABLE IF NOT EXISTS source_lookups (
 id UUID PRIMARY KEY, workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 expires_at TIMESTAMPTZ NOT NULL, payload JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS source_lookups_workspace_expiry ON source_lookups(workspace_id,expires_at);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_source_lookup') THEN
  CREATE TRIGGER immutable_source_lookup BEFORE UPDATE ON source_lookups FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;

CREATE TABLE IF NOT EXISTS source_removals (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 document_id uuid NOT NULL, version_id uuid, status text NOT NULL DEFAULT 'pending',
 attempt integer NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(workspace_id,document_id), UNIQUE(workspace_id,id)
);
CREATE TABLE IF NOT EXISTS source_removal_keys (
 workspace_id uuid NOT NULL, key uuid NOT NULL, removal_id uuid NOT NULL, PRIMARY KEY(workspace_id,key),
 FOREIGN KEY(workspace_id,removal_id) REFERENCES source_removals(workspace_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS source_removal_targets (
 removal_id uuid NOT NULL REFERENCES source_removals(id) ON DELETE CASCADE,
 store text NOT NULL, scope text NOT NULL, target text NOT NULL, status text NOT NULL DEFAULT 'pending',
 PRIMARY KEY(removal_id,store,scope,target)
);
CREATE INDEX IF NOT EXISTS source_removals_pending ON source_removals(workspace_id,status,created_at);

CREATE OR REPLACE FUNCTION reject_removed_source_publication() RETURNS trigger AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM documents WHERE workspace_id=NEW.workspace_id AND id=NEW.document_id AND state<>'removed' FOR SHARE) THEN
  RAISE EXCEPTION 'Source unavailable';
 END IF;
 RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TABLE IF NOT EXISTS source_removal_registry (
 removal_id uuid NOT NULL REFERENCES source_removals(id) ON DELETE CASCADE,
 kind text NOT NULL, id uuid NOT NULL, dataset_id uuid NOT NULL,
 record_id uuid, revision integer,
 PRIMARY KEY(removal_id,kind,id)
);
CREATE INDEX IF NOT EXISTS source_removal_registry_id ON source_removal_registry(kind,id);
CREATE INDEX IF NOT EXISTS source_removal_registry_revision ON source_removal_registry(dataset_id,record_id,revision);
CREATE TABLE IF NOT EXISTS source_artifact_roots (
 workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 root_hash text NOT NULL, PRIMARY KEY(workspace_id,root_hash)
);
ALTER TABLE source_removals ADD COLUMN IF NOT EXISTS artifact_root_hash text;
-- Bound at admission/publication while the actual content store is in use.
-- Null on old rows means the original root has not been established.
ALTER TABLE ingestion_jobs ADD COLUMN IF NOT EXISTS artifact_root_hash text;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS artifact_root_hash text;

-- An explicit correction binds its retry key and request digest to the immutable revision.
ALTER TABLE document_metadata_revisions ADD COLUMN IF NOT EXISTS correction_key uuid;
ALTER TABLE document_metadata_revisions ADD COLUMN IF NOT EXISTS correction_hash text;
CREATE UNIQUE INDEX IF NOT EXISTS metadata_correction_key
 ON document_metadata_revisions(workspace_id,correction_key) WHERE correction_key IS NOT NULL;
