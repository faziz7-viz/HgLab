-- Additive M04 schema. Composite relationships prevent cross-workspace links.
CREATE UNIQUE INDEX IF NOT EXISTS documents_scoped_identity ON documents(id,workspace_id);
CREATE UNIQUE INDEX IF NOT EXISTS document_versions_scoped_identity ON document_versions(id,document_id,workspace_id);
CREATE TABLE IF NOT EXISTS chunk_sets (
 id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 document_id UUID NOT NULL,
 document_version_id UUID NOT NULL,
 config_hash TEXT NOT NULL,
 payload JSONB NOT NULL,
 created_at TIMESTAMPTZ NOT NULL,
 UNIQUE(workspace_id,document_version_id,config_hash),
 UNIQUE(id,workspace_id,document_id,document_version_id),
 FOREIGN KEY(document_id,workspace_id) REFERENCES documents(id,workspace_id) ON DELETE CASCADE,
 FOREIGN KEY(document_version_id,document_id,workspace_id) REFERENCES document_versions(id,document_id,workspace_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS chunk_sets_document ON chunk_sets(workspace_id,document_id,document_version_id,created_at);
CREATE TABLE IF NOT EXISTS chunks (
 id UUID PRIMARY KEY,
 workspace_id UUID NOT NULL,
 document_id UUID NOT NULL,
 document_version_id UUID NOT NULL,
 chunk_set_id UUID NOT NULL,
 ordinal INTEGER NOT NULL CHECK(ordinal >= 0 AND ordinal < 5000),
 payload JSONB NOT NULL,
 UNIQUE(chunk_set_id,ordinal),
 FOREIGN KEY(chunk_set_id,workspace_id,document_id,document_version_id)
 REFERENCES chunk_sets(id,workspace_id,document_id,document_version_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS chunks_workspace_set ON chunks(workspace_id,chunk_set_id,ordinal);
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_chunk_set') THEN
  CREATE TRIGGER immutable_chunk_set BEFORE UPDATE ON chunk_sets FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_chunk') THEN
  CREATE TRIGGER immutable_chunk BEFORE UPDATE ON chunks FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update();
 END IF;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_chunk_source_guard') THEN
  CREATE TRIGGER m16_chunk_source_guard BEFORE INSERT ON chunk_sets FOR EACH ROW EXECUTE FUNCTION reject_removed_source_publication();
 END IF;
END $$;
