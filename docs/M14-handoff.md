> Historical handoff saved before M14 completion. The resumed work and final outcome are recorded in [progress](progress.md), [verification](m14-verification.json), and the [walkthrough](m14-walkthrough.md). The unfinished instructions below are retained as history and must not trigger another live attempt.

# Resume M14 in a new chat

Saved November 4, 2026 after the user requested another chat. **M13 is complete. M14 is unfinished. Do not start M15.**

## Authorization and repository

The user authorized autonomous sequential work through M14, with tests and review at every milestone and no individual approval pauses. Preserve the agreed stack, source/citation/filter/count safeguards, private credentials and approved budgets. No deployment, publishing, new dependencies, fabricated live results or human approval. Stop after verified M14. Read `docs/PRD.md`, `docs/decisions.md`, `docs/progress.md`, the M14 design/plan and actual implementation before continuing.

Repository: `/Users/faizaaziz073/MAI/Week2 RAG project/human-genetics-evidence-lab`, branch `codex/through-m14`. Continue this checkout; do not recreate completed milestones or copy credentials into a worktree. Current uncommitted M14 work is intentional.

M13 completion commit: `ad9ce3e`. M14 design/plan plus recorded discovery contract commit: `9634437`. M13 release remains **withheld**: provisional one-paper labels, eleven incomplete answers, one safely failed workflow and outstanding human/native-UI/fresh-user checks. All 60 retrieval cases, 32 workflow observations and three real/four synthetic graph checks are preserved and replayed. See `docs/evaluation-report.md` and `docs/m13-verification.json`.

## M14 scope and existing work

Use the official HTTPS **data** MCP at `https://mcp.platform.opentargets.org/mcp`, not the documentation MCP. M14 is an operator CLI and Python adapter only. No API/UI/database/workflow changes; `include_open_targets` remains false. M15 answer enrichment is excluded. Local audit only; no new cloud-trace claim.

Read:

- `docs/superpowers/specs/2026-11-04-m14-design.md`
- `docs/superpowers/plans/2026-11-04-m14.md`
- `.superpowers/sdd/2026-11-04-m14/progress.md`
- `.superpowers/sdd/2026-11-04-m14/contract-audit.md`
- `.superpowers/sdd/2026-11-04-m14/review.md` if present

Implementation files: `services/api/app/integrations/open_targets/{contracts,client,service}.py`, `contract.v1.json`, package init files, `scripts/m14_smoke.py`. Tests: `test_open_targets_client.py`, `test_open_targets_service.py`, `test_m14_smoke.py`. The recorded fixture is `services/api/tests/fixtures/m14-recorded-discovery.json`. `docs/m14-walkthrough.md` and `docs/m14-verification.json` are **drafts**, not final acceptance evidence.

Limits: six tool calls, nine HTTP requests, two pages, ten records/page and twenty total, one MiB/response, four MiB aggregate, ninety-second aggregate admission/response/finalization budget. Fixed templates and schema hashes; no redirects, retries, arbitrary endpoints/queries, model calls or guessed monetary costs.

Root-owned discovery in `.local/m14-discovery/` performed four read-only tool calls, separately from handshake/list. Protocol `2025-06-18`; server software `2026.7.1`. Search/labels confirm HSD17B13 `ENSG00000170509` and explicitly selected phenotype `EFO_1001248`, source label **non-alcoholic fatty liver**. This narrower diagnostic scope is not silently equated with metabolic liver disease. Supplied data-release fields are `{year:"26", month:"09", iteration:null}`. First discovery evidence page returned ten of 232 provider records plus a cursor; these are not study/participant counts. **This discovery does not replace the pending final live test through the implemented adapter.**

## Exact unfinished fix

Independent review identified a replay gap: a complete successful response could be relabeled as an error when `parsed_response` was removed. The service author added metadata-aware wire validation and negative tests. Another gap involved timeout before egress: it needs a local rejection proof, not a fabricated HTTP exchange or incremented count. Current code has most of this proof support.

All three active subagents then hit the account usage limit and stopped. Do not assume their last proposed edits were applied. At the last root inspection:

- `MCPClient.__enter__` **still arms a global SIGALRM** for the entire context.
- `MCPClient` has `terminal_rejection`, `_reject`, and receipts with `declared_bytes` / `run_elapsed_ms`.
- `ReplayClient(exchanges, terminal_rejection=None)` handles a rejected next RPC with no network-counter increment.
- **Neither client nor replay has `finish()` yet**, and `run_diagnostic` does not call it.

Finish the agreed deterministic deadline correction:

1. Arm the signal only around request admission/network/decode using the remaining aggregate budget. Disarm before immutable received-receipt persistence and between RPCs. Preserve bounded timeout enforcement on actual network reads.
2. A timeout during/after submitted-audit persistence but before egress must not increment HTTP/tool counts. Record a separate local rejection; preserve the submitted audit intent honestly and make its replay handling explicit.
3. Add `client.finish()` before publishing the diagnostic. If the aggregate budget expired during bounded projection/persistence, preserve validated records as `partial` (or `unavailable` without records), set `complete=false`, and record a finalization rejection.
4. Finalization rejection fields: method/params/request hash `null`, notification false, redacted false, error `TIMEOUT`, elapsed >=90,000ms, exact prior state and HTTP/tool counters. It is not an HTTP response. The normal rejected-next-RPC proof keeps method/params and `digest({method,params,notification})`.
5. `ReplayClient.finish()` must consume the exact finalization proof after the same complete transcript prefix. Reject altered counters/state/code/hash, and never turn a failed/partial outcome into complete empty results.
6. Add real failing regressions first, fix, rerun affected tests. Cleanup/audit persistence may outlast admission deadline; do not claim a hard total process runtime or invent a successful elapsed time.

The CLI observer already handles `observer('rejected', proof)` separately, stores `audit.terminal_rejection`, and passes it into ReplayClient. Check its handling of an already persisted submitted intent that was never sent; currently replay expects received operations, so this boundary needs coordinated coverage.

## Verification already observed (not final)

- Initial CLI RED: 12 missing-implementation failures. Two later independent findings were reproduced RED and fixed: unvalidated audit status could echo raw text, and the new directory's parent needed fsync before egress.
- Root CLI 15 tests passed in `.local/m14-cli-integrated.log`: actual production client/service on mocked SSE wire, private persistence, twenty partial records and offline replay; rehashed altered score rejected. Page two is explicitly synthetic. A sixteenth local-rejection observer test was subsequently added.
- Transport originally 55 passed; later local-rejection/header-proof tests were added. Do not assume a final count.
- Service's latest reported checkpoint was 67 passing tests in `.local/m14-service-wire-green.log`, before unfinished finish-boundary work.
- Root `.local/m14-affected-root.log` is a **failed intermediate run**: 127 passed / four new RED cases while the author was implementing release-change and missing-label fixes. Those four were subsequently fixed, but that log must not be called a pass.
- Independent reviewer passed 69 transport/CLI tests at an earlier checkpoint and verified the pinned tool/SDL/template hashes. Final error/finalization correction and whole-M14 review remain pending.

Subagents became unavailable due to an explicit usage-limit error. If independent review still cannot run, perform a separate self-review against every acceptance criterion and record that limitation, as the user permits. Do not purchase credits or infer additional spending authorization.

## Remaining sequence

1. Inspect current files and finish the narrowly scoped timeout/replay correction. Run all M14 tests plus `services/api/tests/test_workflow_contracts.py`, fixing material issues. New modules are isolated; no database tests should run concurrently with live work. Existing web code is unchanged; M13's 287 web tests/typecheck/build are a dated baseline, not a fresh M14 run.
2. Complete code review (independent if available; otherwise separate recorded self-review). Do not run the final live adapter before required checks pass.
3. Root runs the implemented adapter once, preserving failures and observing exit:

   `uv run --project services/api python scripts/m14_smoke.py --live --output .local/m14-live-20261104 --target HSD17B13 --phenotype 'non-alcoholic fatty liver' --phenotype-id EFO_1001248`

   First check that this output directory does not already exist. Existing outputs are inspection/replay only; never automatically retry or overwrite them.
4. Replay with `--replay --output .local/m14-live-20261104`. Verify exact phenotype selection, page-cap warning and at least one returned field's JSON pointer/hash against its saved raw SSE response. Simulated truncation/error fixtures remain separately labeled. No provider failure may become “no association found.”
5. Save sanitized final M14 verification and walkthrough, update README/learning/decisions/progress/plan, record tests/review/limitations, inspect local app availability, commit locally and stop before M15. No deployment or publishing.

Existing local API/web were left running on 8000/3000 (old root sessions50330/76119); verify availability rather than assuming session continuity across chats. PostgreSQL55432 and Neo4j17687 were running. Continuous ingestion/review workers remain stopped; do not consume the unrelated pending index job.
