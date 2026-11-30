# Final local engineering walkthrough

This walkthrough separates the implemented local workflow from scientific validation. Automated tests and clean installation/build passed on November 22. Final Library/metadata visual, validation, cancellation and keyboard checks passed in Safari on November 24 at desktop and 390 × 844. No metadata save was submitted in that browser check. The November 22 fresh live attempt stopped at a retryable EuropePMC acquisition failure, before indexing or paid calls; the unchanged acquisition preflight failed again on November 24. The fresh attempt did not exercise the subsequent review/export/withdrawal steps below. Human judgments and product release remain pending. Exact execution evidence is recorded in [M16 verification](m16-verification.json).

## Source inspection and metadata

1. Open Library and filter by publication year, source type or population status, including Unknown. Check the acquired coverage, current index readiness and last successfully indexed version, then inspect a permitted source. The drawer preserves each immutable source version, rights record and exact passage. Historical indexing alone does not mean the current source is ready.
2. Use the current metadata editor to correct only information checked against the source. Record the correction reason and explicitly confirm that check. Unknown annotations stay blank; recruitment geography is not genetic ancestry.
3. Saving creates a new metadata revision. It does not rewrite the metadata attached to an old source version. A stale edit requires refreshing and checking the new revision. Previously prepared snapshots must be refreshed before new retrieval; saved outputs cannot silently retain verified status against changed metadata.
4. On Question, prepare/select the exact source boundary. Population, target, phenotype, ancestry, variant and study-type restrictions use reviewed metadata. Unknown entries are excluded unless the explicit unknown option applies; full-text restrictions still require full text.

See the [metadata API contract](m16-metadata-contract.md) for concurrency, idempotency and indexing behavior.

## Compare the two modes

Use the same permitted source, question and filters for paper-only and enriched reviews. Inspect an exact citation in Evidence, the original document/study/participant count basis, and the usage record. Open Targets has its own confirmed entities, field provenance, retrieval time and partial/unavailable status. It does not add independent studies.

Create a Brief, verify its eligible claims and inspect the exact exported revision and checksum. A draft-only result stays draft-only. Model variability or missing support is not a reason to relabel it as verified or silently repeat a paid call.

## Source withdrawal

Use only a disposable source for an acceptance test. Library's removal confirmation starts with Cancel focused, traps keyboard focus, and Escape returns to the source's removal control. On confirmed removal, inspect the saved cleanup job. Direct source reads, new retrieval and dependent saved evidence/exports must become unavailable. Physical cleanup separately reports database, files, vectors and graph status. Potentially shared artifacts may be retained conservatively.

## Reproduce the clean acceptance

Start with a committed revision and the locked local toolchain. The clean build helper creates a private archive without copying configuration, source data or build output:

```sh
python3 scripts/m16_clean_setup.py HEAD
```

Use `--online` only if locked dependencies are absent from machine caches. The helper prints its attempt directory. Run the artifact audit against that directory:

```sh
python3 scripts/m16_artifact_audit.py .local/m16-clean/ATTEMPT
```

With the existing approved local databases and configured providers available, stop both background workers and database tests. The launcher reads private settings in memory, creates a fresh workspace and private artifact root, and runs the actual API contracts against archived application code. It imports P06 through its recorded permitted route, indexes it, runs both modes, verifies citation locations/counts/export hashes, and removes only that disposable source:

```sh
uv run --project services/api python scripts/m16_launch_acceptance.py .local/m16-clean/ATTEMPT/repo --execute
```

This makes bounded provider calls within existing admission limits. It reserves at most USD1.50 of known variable usage across indexing and two reviews, after checking existing project usage; unpriced service costs stay unknown. It writes an owner-only `.local/m16-clean-live.json` journal. Repeating the command inspects an existing attempt without sending another call. A failed or uncertain attempt needs inspection; do not remove its journal to force a retry. The API path uses in-process HTTP through FastAPI TestClient; native UI checks and an independent fresh user's experience are separate evidence.

### Recorded acquisition failure and continuation

The November 22 attempt used `.local/m16-clean/fcc1e59-gf8zsaqf/repo`. The import failed with retryable `FETCH_FAILED` on attempt 1, before publishing a version or invoking an indexing/model provider. The original launch, report and log are preserved. Independent network checks found successful TLS connections but intermittent missing response headers; no application transport change or relaxed timeout was made.

On November 24, one read-only preflight through the unchanged application acquisition path again returned `FETCH_FAILED`, without a downloaded body. It did not retry the saved import. The continuation remains unexecuted.

A narrowly bound continuation is prepared for this exact saved failure. **It has not been executed.** Once the unchanged application acquisition path works again, the operator can explicitly invoke:

```sh
uv run --project services/api python scripts/m16_launch_acceptance.py .local/m16-clean/fcc1e59-gf8zsaqf/repo --continue-failed-acquisition --execute
```

The helper checks the original private journal hashes, same checkout/workspace/document/job, empty downstream state and current project budget. A private exclusive claim, held file lock and one-use process handoff admit one retry of the original job; only a successful attempt 2 enters the remaining walkthrough. The new evidence uses `.local/m16-clean-live.continuation.*` siblings. An existing continuation log, report or claim makes later invocation inspection-only. An uncertain or later-stage attempt cannot use this path. The 18 helper tests and independent review pass; they are not evidence that the blocked live continuation ran.

## Human review remains separate

The private six-case [review packet](m16-human-review.md) retains saved questions, exact citations and the failed/incomplete cases. Its worksheet remains blank for human judgments. The frozen M13 completeness and latency shortfalls remain in the [evaluation report](evaluation-report.md); these engineering checks do not revise those results.
