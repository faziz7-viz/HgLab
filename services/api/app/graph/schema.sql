CREATE TABLE IF NOT EXISTS graph_events (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, dataset_id uuid NOT NULL, snapshot_id uuid NOT NULL,
 target_revision integer NOT NULL CHECK(target_revision >= 0), projection_version text NOT NULL,
 input_hash text NOT NULL, status text NOT NULL CHECK(status IN ('pending','processing','completed','failed')),
 attempt integer NOT NULL DEFAULT 0 CHECK(attempt BETWEEN 0 AND 3), next_attempt_at timestamptz,
 last_error text, created_at timestamptz NOT NULL DEFAULT now(), started_at timestamptz, finished_at timestamptz,
 UNIQUE(workspace_id,snapshot_id,projection_version)
);
CREATE TABLE IF NOT EXISTS graph_event_keys (
 workspace_id uuid NOT NULL, key uuid NOT NULL, assessment_id uuid NOT NULL, event_id uuid NOT NULL REFERENCES graph_events(id),
 PRIMARY KEY(workspace_id,key)
);
CREATE TABLE IF NOT EXISTS graph_receipts (
 event_id uuid PRIMARY KEY REFERENCES graph_events(id), manifest_hash text NOT NULL, manifest jsonb NOT NULL,
 target_revision integer NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS graph_results (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, assessment_id uuid NOT NULL, key uuid NOT NULL,
 request_hash text NOT NULL, response_hash text NOT NULL, payload jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace_id,key)
);
CREATE INDEX IF NOT EXISTS graph_results_history ON graph_results(workspace_id,assessment_id,created_at DESC);
CREATE OR REPLACE FUNCTION graph_event_immutable_target() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (NEW.id,NEW.workspace_id,NEW.dataset_id,NEW.snapshot_id,NEW.target_revision,NEW.projection_version,NEW.input_hash,NEW.created_at)
 IS DISTINCT FROM (OLD.id,OLD.workspace_id,OLD.dataset_id,OLD.snapshot_id,OLD.target_revision,OLD.projection_version,OLD.input_hash,OLD.created_at)
 THEN RAISE EXCEPTION 'immutable graph event target'; END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS immutable_graph_event_target ON graph_events;
CREATE TRIGGER immutable_graph_event_target BEFORE UPDATE ON graph_events FOR EACH ROW EXECUTE FUNCTION graph_event_immutable_target();
CREATE OR REPLACE FUNCTION graph_result_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='UPDATE' THEN
  IF (to_jsonb(NEW)-'payload')=(to_jsonb(OLD)-'payload') AND NEW.payload='{"source_unavailable":true}'::jsonb
   AND EXISTS(SELECT 1 FROM source_removals r JOIN documents d ON (d.workspace_id,d.id)=(r.workspace_id,r.document_id)
     WHERE r.workspace_id=OLD.workspace_id AND d.state='removed' AND (
      EXISTS(SELECT 1 FROM source_removal_targets t WHERE t.removal_id=r.id AND t.store='graph'
        AND t.scope=OLD.payload->>'dataset_id' AND t.target=OLD.payload->>'evidence_registry_snapshot_id')
      OR EXISTS(SELECT 1 FROM jsonb_array_elements(OLD.payload->'nodes') n
        WHERE n->>'type'='Document' AND n->>'id'=r.document_id::text))) THEN RETURN NEW; END IF;
 END IF;
 RAISE EXCEPTION 'immutable graph result';
END $$;
DROP TRIGGER IF EXISTS immutable_graph_results ON graph_results;
CREATE TRIGGER immutable_graph_results BEFORE UPDATE OR DELETE ON graph_results FOR EACH ROW EXECUTE FUNCTION graph_result_immutable();

CREATE OR REPLACE FUNCTION m16_guard_graph_result() RETURNS trigger AS $$
BEGIN
 PERFORM id FROM registry_datasets WHERE workspace_id=NEW.workspace_id AND id::text=NEW.payload->>'dataset_id' FOR SHARE;
 IF EXISTS(SELECT 1 FROM source_removal_targets t JOIN source_removals r ON r.id=t.removal_id WHERE r.workspace_id=NEW.workspace_id
           AND t.store='graph' AND t.scope=NEW.payload->>'dataset_id' AND t.target=NEW.payload->>'evidence_registry_snapshot_id')
    OR EXISTS(SELECT 1 FROM jsonb_array_elements(NEW.payload->'nodes') n JOIN source_removals r ON n->>'id'=r.document_id::text
           WHERE r.workspace_id=NEW.workspace_id AND n->>'type'='Document') THEN RAISE EXCEPTION 'Source unavailable'; END IF;
 RETURN NEW;
END $$ LANGUAGE plpgsql;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_graph_result_guard') THEN
  CREATE TRIGGER m16_graph_result_guard BEFORE INSERT ON graph_results FOR EACH ROW EXECUTE FUNCTION m16_guard_graph_result();
 END IF;
END $$;
