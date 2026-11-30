CREATE TABLE IF NOT EXISTS external_attempts (
 workspace_id uuid NOT NULL, run_id uuid NOT NULL, id uuid NOT NULL,
 request jsonb NOT NULL, owner_token uuid NOT NULL, admitted_at timestamptz NOT NULL DEFAULT statement_timestamp(),
 PRIMARY KEY(workspace_id,run_id), UNIQUE(workspace_id,run_id,id),
 FOREIGN KEY(workspace_id,run_id) REFERENCES review_runs(workspace_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS external_attempt_events (
 workspace_id uuid NOT NULL, run_id uuid NOT NULL, kind text NOT NULL CHECK(kind IN ('started','submitted','received','rejected','failed')),
 ordinal integer NOT NULL CHECK(ordinal BETWEEN 0 AND 9), payload jsonb NOT NULL,
 PRIMARY KEY(workspace_id,run_id,kind,ordinal),
 FOREIGN KEY(workspace_id,run_id) REFERENCES external_attempts(workspace_id,run_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS external_contexts (
 workspace_id uuid NOT NULL, run_id uuid NOT NULL, id uuid NOT NULL, payload jsonb NOT NULL, payload_sha256 text NOT NULL,
 PRIMARY KEY(workspace_id,run_id),
 FOREIGN KEY(workspace_id,run_id,id) REFERENCES external_attempts(workspace_id,run_id,id) ON DELETE CASCADE
);
-- The journal of an original acquisition is the only copy of the provider bytes.
CREATE TABLE IF NOT EXISTS external_cache_origins (
 workspace_id uuid NOT NULL, run_id uuid NOT NULL, cache_key text NOT NULL, contract_sha256 text NOT NULL,
 retrieved_at timestamptz NOT NULL, release jsonb, PRIMARY KEY(workspace_id,run_id),
 FOREIGN KEY(workspace_id,run_id) REFERENCES external_contexts(workspace_id,run_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS m15_cache_query ON external_cache_origins(workspace_id,cache_key,retrieved_at DESC);
-- One source-independent release observation per workspace/adapter. The last differing
-- observation also bounds reuse when a provider returns to a previously seen version.
CREATE TABLE IF NOT EXISTS external_cache_release_state (
 workspace_id uuid NOT NULL REFERENCES ingestion_workspaces(id) ON DELETE CASCADE,
 contract_sha256 text NOT NULL, release_fingerprint bytea NOT NULL,
 observed_at timestamptz NOT NULL, last_differing_at timestamptz CHECK(last_differing_at <= observed_at),
 PRIMARY KEY(workspace_id,contract_sha256)
);
CREATE OR REPLACE FUNCTION external_release_fingerprint(jsonb) RETURNS bytea LANGUAGE sql STABLE AS $$
 SELECT sha256(convert_to(COALESCE($1::text,'null'),'UTF8'));
$$;
CREATE OR REPLACE FUNCTION observe_external_release() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 INSERT INTO external_cache_release_state AS h(workspace_id,contract_sha256,release_fingerprint,observed_at)
 VALUES(NEW.workspace_id,NEW.contract_sha256,external_release_fingerprint(NEW.release),NEW.retrieved_at)
 ON CONFLICT(workspace_id,contract_sha256) DO UPDATE SET
  last_differing_at=CASE WHEN h.release_fingerprint=EXCLUDED.release_fingerprint THEN h.last_differing_at
   ELSE GREATEST(h.last_differing_at,LEAST(h.observed_at,EXCLUDED.observed_at)) END,
  release_fingerprint=CASE WHEN EXCLUDED.observed_at>=h.observed_at THEN EXCLUDED.release_fingerprint
   ELSE h.release_fingerprint END,
  observed_at=GREATEST(h.observed_at,EXCLUDED.observed_at);
 RETURN NEW;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m15_observe_external_release' AND tgrelid='external_cache_origins'::regclass) THEN
  CREATE TRIGGER m15_observe_external_release AFTER INSERT ON external_cache_origins
  FOR EACH ROW EXECUTE FUNCTION observe_external_release();
 END IF;
END $$;
-- Bootstrap previously observed releases, and preserve a watermark once its receipts are gone.
WITH releases AS (
 SELECT x.workspace_id,x.contract_sha256,external_release_fingerprint(x.release) AS fingerprint,
        max(x.retrieved_at) AS observed_at
 FROM external_cache_origins x WHERE NOT EXISTS (SELECT 1 FROM external_cache_release_state h
    WHERE (h.workspace_id,h.contract_sha256)=(x.workspace_id,x.contract_sha256))
 GROUP BY x.workspace_id,x.contract_sha256,fingerprint
), ranked AS (
 SELECT *,row_number() OVER recent AS position,lead(observed_at) OVER recent AS last_differing_at
 FROM releases WINDOW recent AS (PARTITION BY workspace_id,contract_sha256 ORDER BY observed_at DESC,fingerprint)
)
INSERT INTO external_cache_release_state(workspace_id,contract_sha256,release_fingerprint,observed_at,last_differing_at)
SELECT workspace_id,contract_sha256,fingerprint,observed_at,last_differing_at FROM ranked WHERE position=1
ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS external_cache_reuse (
 workspace_id uuid NOT NULL, run_id uuid NOT NULL, origin_run_id uuid NOT NULL CHECK(origin_run_id<>run_id),
 PRIMARY KEY(workspace_id,run_id),
 FOREIGN KEY(workspace_id,run_id) REFERENCES external_contexts(workspace_id,run_id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,origin_run_id) REFERENCES external_cache_origins(workspace_id,run_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS m15_cache_consumers ON external_cache_reuse(workspace_id,origin_run_id);
CREATE TABLE IF NOT EXISTS external_dependencies (
 workspace_id uuid NOT NULL, run_id uuid NOT NULL, document_id uuid NOT NULL,
 PRIMARY KEY(workspace_id,run_id,document_id),
 FOREIGN KEY(workspace_id,run_id) REFERENCES external_contexts(workspace_id,run_id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS external_snapshot_dependencies (
 workspace_id uuid NOT NULL,run_id uuid NOT NULL,snapshot_id uuid NOT NULL,
 PRIMARY KEY(workspace_id,run_id,snapshot_id),
 FOREIGN KEY(workspace_id,run_id) REFERENCES external_contexts(workspace_id,run_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS m15_origin_snapshot ON external_snapshot_dependencies(workspace_id,snapshot_id);
DO $$ DECLARE name text; BEGIN
 FOREACH name IN ARRAY ARRAY['external_attempts','external_attempt_events','external_contexts','external_cache_origins','external_cache_reuse','external_dependencies','external_snapshot_dependencies'] LOOP
  IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='immutable_'||name AND tgrelid=name::regclass) THEN
   EXECUTE format('CREATE TRIGGER %I BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION reject_source_revision_update()', 'immutable_'||name,name);
  END IF;
 END LOOP;
END $$;
CREATE OR REPLACE FUNCTION purge_external_run() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.source_revoked_at IS NOT NULL THEN
  UPDATE review_runs r SET source_revoked_at=NEW.source_revoked_at
   FROM external_cache_reuse h WHERE h.workspace_id=NEW.workspace_id AND h.origin_run_id=NEW.id
   AND (r.workspace_id,r.id)=(h.workspace_id,h.run_id) AND r.source_revoked_at IS NULL;
  DELETE FROM external_attempts WHERE workspace_id=NEW.workspace_id AND run_id=NEW.id;
  DELETE FROM external_fallbacks WHERE workspace_id=NEW.workspace_id AND run_id=NEW.id;
 END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION purge_external_dependency() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.state='removed' AND OLD.state IS DISTINCT FROM NEW.state THEN
  UPDATE review_runs r SET source_revoked_at=COALESCE(source_revoked_at,statement_timestamp())
   WHERE r.workspace_id=NEW.workspace_id AND EXISTS (SELECT 1 FROM external_dependencies d
    WHERE d.workspace_id=r.workspace_id AND d.run_id=r.id AND d.document_id=NEW.id);
 END IF;
 RETURN NEW;
END $$;
ALTER TABLE review_runs ADD COLUMN IF NOT EXISTS metadata_stale_at timestamptz;

CREATE OR REPLACE FUNCTION mark_metadata_stale_consumers() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 UPDATE review_runs r SET metadata_stale_at=NEW.metadata_stale_at
 FROM external_cache_reuse h WHERE h.workspace_id=NEW.workspace_id AND h.origin_run_id=NEW.id
 AND (r.workspace_id,r.id)=(h.workspace_id,h.run_id) AND r.metadata_stale_at IS NULL;
 RETURN NEW;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m16_mark_metadata_stale_consumers') THEN
  CREATE TRIGGER m16_mark_metadata_stale_consumers AFTER UPDATE OF metadata_stale_at ON review_runs
   FOR EACH ROW WHEN (NEW.metadata_stale_at IS NOT NULL AND OLD.metadata_stale_at IS NULL)
   EXECUTE FUNCTION mark_metadata_stale_consumers();
 END IF;
END $$;

CREATE OR REPLACE FUNCTION purge_external_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.status='revoked' AND OLD.status IS DISTINCT FROM NEW.status THEN
  IF NEW.metadata_superseded THEN
   UPDATE review_runs r SET metadata_stale_at=statement_timestamp()
    WHERE r.workspace_id=NEW.workspace_id AND r.metadata_stale_at IS NULL
     AND (r.corpus_snapshot_id=NEW.snapshot_id OR EXISTS(SELECT 1 FROM external_snapshot_dependencies d
       WHERE d.workspace_id=r.workspace_id AND d.run_id=r.id AND d.snapshot_id=NEW.snapshot_id));
   RETURN NEW;
  END IF;
  UPDATE review_runs r SET source_revoked_at=COALESCE(source_revoked_at,statement_timestamp())
   WHERE r.workspace_id=NEW.workspace_id AND r.profile->>'include_open_targets'='true'
     AND (r.corpus_snapshot_id=NEW.snapshot_id OR EXISTS(SELECT 1 FROM external_snapshot_dependencies d
       WHERE d.workspace_id=r.workspace_id AND d.run_id=r.id AND d.snapshot_id=NEW.snapshot_id));
 END IF;
 RETURN NEW;
END $$;
DO $$ BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m15_run_revocation') THEN
  CREATE TRIGGER m15_run_revocation AFTER UPDATE OF source_revoked_at ON review_runs FOR EACH ROW EXECUTE FUNCTION purge_external_run();
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m15_external_dependency') THEN
  CREATE TRIGGER m15_external_dependency AFTER UPDATE OF state ON documents FOR EACH ROW EXECUTE FUNCTION purge_external_dependency();
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='m15_snapshot_revocation') THEN
  CREATE TRIGGER m15_snapshot_revocation AFTER UPDATE OF status ON hybrid_snapshot_states FOR EACH ROW EXECUTE FUNCTION purge_external_snapshot();
 END IF;
END $$;

-- Upgrade any existing enriched result by following only its original pinned revisions.
INSERT INTO external_snapshot_dependencies(workspace_id,run_id,snapshot_id)
SELECT DISTINCT x.workspace_id,x.run_id,sr.snapshot_id FROM external_contexts x
JOIN review_runs r ON (r.workspace_id,r.id)=(x.workspace_id,x.run_id)
JOIN registry_snapshots rs ON (rs.workspace_id,rs.id)=(r.workspace_id,r.registry_snapshot_id)
CROSS JOIN LATERAL jsonb_array_elements_text(rs.payload->'record_revision_ids') revision(id)
JOIN registry_record_revisions rr ON rr.workspace_id=x.workspace_id AND rr.dataset_id=rs.dataset_id AND rr.id=revision.id::uuid
CROSS JOIN LATERAL jsonb_array_elements_text(rr.payload->'source_assertion_ids') assertion(id)
JOIN registry_assertions a ON a.workspace_id=x.workspace_id AND a.dataset_id=rs.dataset_id AND a.id=assertion.id::uuid
JOIN evidence_drafts ed ON ed.workspace_id=x.workspace_id AND ed.id=(a.payload->>'_draft_id')::uuid
JOIN contexts cx ON (cx.workspace_id,cx.id)=(ed.workspace_id,ed.context_id)
JOIN hybrid_searches sr ON (sr.workspace_id,sr.id)=(cx.workspace_id,cx.search_id)
WHERE jsonb_path_exists(x.payload,'$.records[*].publications[*].study_ids[0]')
ON CONFLICT DO NOTHING;
UPDATE review_runs r SET source_revoked_at=statement_timestamp()
WHERE r.source_revoked_at IS NULL AND EXISTS (
 SELECT 1 FROM external_snapshot_dependencies d JOIN hybrid_snapshot_states s
 ON (s.workspace_id,s.snapshot_id)=(d.workspace_id,d.snapshot_id)
 WHERE d.workspace_id=r.workspace_id AND d.run_id=r.id AND s.status='revoked' AND NOT s.metadata_superseded);

-- Metadata obsolescence can predate the workflow schema or the dependency backfill.
-- Restarting the service must withhold those runs while preserving the frozen content.
UPDATE review_runs r SET metadata_stale_at=statement_timestamp()
WHERE r.metadata_stale_at IS NULL AND EXISTS (
 SELECT 1 FROM hybrid_snapshot_states s WHERE s.workspace_id=r.workspace_id AND s.metadata_superseded
 AND (s.snapshot_id=r.corpus_snapshot_id OR EXISTS (SELECT 1 FROM external_snapshot_dependencies d
  WHERE d.workspace_id=r.workspace_id AND d.run_id=r.id AND d.snapshot_id=s.snapshot_id)));
