# Local operations

This application currently runs in one trusted local workspace. Use the [setup instructions](m16-setup.md) and [README startup commands](../README.md#setup-on-macos). Keep the API and web server on loopback. Authentication, workspace authorization and the remaining deployment checks are required before external exposure; a successful local build does not authorize publication.

## Processes and saved work

PostgreSQL stores source identities, versions, jobs and research history. The configured artifact directory holds acquired files. Back up both together, preserving private permissions. Neo4j is the local relationship projection; the configured Pinecone index contains scoped vectors. Stop only this project's processes, and retain their data when stopping the local database helpers.

The API and web server serve saved sources, reviews and briefs. New imports, indexing and removal cleanup need the ingestion worker:

```sh
(cd services/api && uv run --frozen python -m app.jobs.worker)
```

To prepare dense and hybrid retrieval snapshots while leaving queued imports and removals untouched, run the snapshot-only worker:

```sh
(cd services/api && uv run --frozen python -m app.jobs.worker --snapshots-only)
```

This processes all queued snapshots in the configured workspace. Add `--once` for one polling cycle; omit it to keep processing newly queued snapshots.

New evidence reviews need the separate review worker:

```sh
(cd services/api && uv run --frozen python -m app.workflows.worker)
```

These workers can process other queued work in the configured workspace. Keep them stopped during database tests or a targeted acceptance check. The `--once` ingestion option runs one polling cycle across its queues; it does not select one particular removal job. Saved results can be inspected with both workers stopped.

## Search all parsed sources

Question defaults to **All parsed sources**. It lists each eligible current parsed version and explains excluded records. Click **Prepare all parsed sources** if the complete Library has not been indexed, then wait for **Ready across all … parsed sources**. Enter the question and click **Find an answer**. The snapshot-only and review workers above must be running for new preparation and reviews.

The app rechecks the Library before submitting a review or diagnostic passage search. Changes to versions, metadata or the parsed-source set require a new complete snapshot. Failed reads block the action; the app does not silently select a smaller set. Limits are 20 documents, 5,000 chunks and 500,000 prepared input tokens. Larger collections require an explicitly chosen custom scope. This is a point-in-time check; sources parsed after admission belong to a later review.

Retrieval searches all included sources, then selects relevant passages within the review's context limit. An answer need not cite every included paper. Filters can further restrict matches. **Choose a saved snapshot** preserves explicit historical or smaller scopes; it is also the mode used by the frozen one-paper evaluation walkthrough.

## Correct source metadata

In Library, inspect a source and open **Current source metadata → Correct current metadata**. Check the source record, leave unknown annotations blank, enter a reason and explicitly confirm the check. A checked publication status requires a date and note; resetting it to `not_checked` requires clearing both. Saving creates an append-only metadata revision; the selected immutable source version keeps its original citation metadata.

Prepare a new snapshot after a correction. Older snapshots and dependent outputs cannot pass current verification against changed metadata. Historical source observations, review pins, and exported revision records stay preserved; a metadata correction is distinct from source withdrawal. A subsequent import must not silently clear a recorded publication notice or reviewed annotations. If another edit wins first, reload current metadata and review the change before submitting again. An uncertain request retains its original body and identity while the Library page remains open, including drawer reopenings; explicitly retry it or reload the current revision to resolve the uncertainty before editing again.

The reviewed population, target, phenotype, ancestry, variant and study-type fields feed the same filters in both retrieval branches. They are operator-entered annotations, not inferred facts or a scientific approval. See the [metadata contract](m16-metadata-contract.md).

## Remove a source

1. In Library, choose **Inspect source** for the intended document, then **Remove source…** in its drawer. Read its displayed version and the effects on saved reviews and exports. **Cancel** leaves the source available.
2. Choose **Remove source permanently** to confirm. Once accepted, the source is withdrawn immediately. Dependent answers and exports become unavailable while background cleanup may still be pending.
3. Keep the ingestion worker running and inspect **Source removals**. **Managed cleanup verified** means the managed checks passed. **Potentially shared files retained** means another source uses a file or the app could not rule out use by an older source. A failed store is not a successful cleanup.
4. If cleanup failed, inspect the local service/configuration and use **Retry cleanup** for that saved job. The interface identifies the affected store, without disclosing raw diagnostic details. Do not change provider targets or issue a fresh import to conceal a failed removal.

The current tab's session storage preserves the request identity for an uncertain response. Use **Recover saved confirmation** before trying another removal. Clearing session storage or closing the tab can lose that browser recovery entry; it does not cancel the server's saved job. A stale source version requires a new confirmation. The [wire contract](m16-removal-contract.md) defines the fixed API, replay and retry behavior.

Removal cannot recall files already exported or copied outside managed storage, and does not promise deletion from third-party retention systems. Minimal identifiers and accounting remain for audit. Private acceptance reports and researcher review packets are operator-created copies; manage them separately. Historical cleanup limitations must remain visible rather than being represented as physical erasure.

## Budgets, failures and privacy

The review admission limits remain USD 0.25 per run and USD 5 estimated variable usage per workspace per UTC day. Estimates exclude unknown service prices and fixed infrastructure. An uncertain provider outcome retains its reservation. Cancellation stops later work; it cannot undo an already submitted call. Resume is offered only when the original deadline and saved call history make it safe. Changing a question or scope creates a separately admitted review.

Open Targets is optional. Its bounded stage can return partial coverage or unavailable context while paper evidence remains inspectable. A provider association is neither an independent study nor a probability. Inspect its retrieval time, source fields and completeness separately from the paper claims.

Validated Open Targets results can be reused for 24 hours by default when the same workspace's question, filters, sources and configuration match. Reuse preserves the original retrieval time and source hashes, and checks the new run's publication matches. Unavailable, interrupted, invalid or withdrawn results are ineligible. A valid page-limited sample remains partial. The provider may omit its release, so the recorded release can remain unknown; the cache cannot discover an unseen remote release change without a fresh lookup. Set `EXTERNAL_CONTEXT_CACHE_HOURS=0` in local configuration and restart the API/review worker when a new run specifically needs fresh acquisition. This does not alter saved reviews. The [cache policy](../services/api/app/external_context/README.md) explains its private audit linkage.

OpenAI receives permitted embedding and model inputs. Pinecone receives scoped vectors/metadata and rerank passages. Open Targets receives bounded entity/query parameters. LangSmith receives sanitized operational telemetry when enabled. Questions, passages, raw errors and credentials are excluded from the default cloud trace. PostgreSQL, Neo4j and source artifacts remain local in this setup.

Keep real configuration in the ignored local environment, never in browser variables or committed files. Provider account retention is not controlled by the local cleanup job. The PRD's proposed 30-day failed-job/trace retention is not an automated deletion schedule; inspect and manage retained local operational artifacts explicitly.

## Verification and handoff

The November 22 fresh live acceptance is blocked at public-source acquisition, before indexing or paid calls. Its original failure evidence is preserved. See the [recorded failure and guarded continuation](m16-walkthrough.md#recorded-acquisition-failure-and-continuation) for the prepared, unexecuted recovery path and [verification record](m16-verification.json) for exact completed and pending checks.

Use the [measured trade-offs](m16-tradeoffs.md), [human-review worksheet](m16-human-review.md) and [project overview](../README.md). Machine verification, human scientific review and release approval are different records. The user has kept scientific validation pending. Preserve the frozen evaluation and its failed or incomplete cases; do not repeat held-out questions to obtain a preferred result.
