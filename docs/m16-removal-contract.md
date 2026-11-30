# M16 managed source removal

The PRD endpoint `DELETE /api/v1/documents/{document_id}` accepts the same confirmation, key and origin checks as the Library action. The Library sends `POST /api/v1/documents/{document_id}/remove` through the matching same-origin web proxy. Use `Content-Type: application/json` and a UUID `Idempotency-Key`. The closed body has two required keys, `confirm_document_id` (UUID) and `expected_version_id` (UUID or null). Null confirms a displayed source with no current version. The document in the body must match the URL. The first request checks the current version under the source lock. Replay returns the saved job; the same key with different inputs returns 409. A second key confirming the same removed document/version reuses its job.

Both initial admission and replay return 202 with the following closed object. The same object is returned with 200 by `GET /api/v1/removals/{job_id}` and 202 by `POST /api/v1/removals/{job_id}/retry`. Retry takes an empty body and schedules outstanding failed steps. The server chooses all storage targets. Worker execution is asynchronous.

```json
{
  "schema_version": "m16-removal-v1",
  "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  "document_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  "version_id": null,
  "withdrawn": true,
  "status": "pending",
  "attempt": 0,
  "retryable": false,
  "stores": {
    "database": "pending",
    "artifacts": "pending",
    "vectors": "pending",
    "graph": "pending"
  },
  "retention": "local_audit_and_external_copies"
}
```

Job status is `pending`, `running`, `failed`, `complete` or `retained_shared`. Store status is `pending`, `verified`, `failed` or `retained_shared`. Attempt is a nonnegative integer. The server sets `retryable` to true exactly when the job status is `failed`. The durable tombstone makes the source ineligible immediately, including while cleanup is pending or failed. A retained shared artifact has a surviving owner or an older possible owner whose storage root cannot be excluded. The job records failure when the original artifact root cannot be established or differs from the currently configured root. Restore the original, verified root before retrying that step. The private immutable snapshot and admitted run scope can retain bibliographic titles and configuration. Graph receipts retain opaque node, edge, revision and assertion identifiers plus recorded relationships. Budget accounting and the workflow’s ID-only checkpoints can persist. The worker withholds removed member titles in public snapshot reads. Downloaded files and external service retention are outside this operation. Show the actual cleanup status independently of source withdrawal.

Errors use the ingestion envelope with `code`, `message`, UUID `request_id` and boolean `retryable`. Missing or foreign IDs return 404 `NOT_FOUND`. Stale confirmation returns 409 `REMOVAL_CONFLICT`. Different inputs on a bound key return 409 `IDEMPOTENCY_CONFLICT`. Unavailable cleanup retry returns 409 `RETRY_NOT_ALLOWED`. Malformed inputs return 422 `INVALID_REQUEST`. Cross-origin mutations return 403 `INVALID_ORIGIN`.

## Implementation and verification

Capture removal targets transactionally before the existing source-state triggers invalidate dependent outputs. Forbid stale publication; withhold document, span and chunk reads. Keep the job and confirmation bindings in PostgreSQL. Use exact content digests, exact vector IDs in a pinned namespace, and workspace/dataset/snapshot graph scopes. Reconcile provider absence after deletion. Serialize cleanup with the corresponding writer. Test with fresh temporary workspaces and artifact roots, an in-memory vector index and a scoped graph double. Exercise stale, foreign and duplicate confirmation, an unpublished source, unavailable direct and derived reads, hash sharing, failed cleanup/retry and independent source survival. No claim of remote telemetry deletion follows from these checks.
