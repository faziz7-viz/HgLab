# All parsed sources implementation plan

> **For agentic workers:** Use the execution workflow for the assigned task; use test-first changes and an independent final review.

**Goal:** A new Question searches the complete eligible parsed Library by default, with visible exclusions and no silent one-paper fallback.

**Architecture:** A frontend corpus controller enumerates the entire Library and binds each parsed document's current version and metadata revision. Existing chunk, dense and hybrid APIs prepare an immutable full-source snapshot. The question controller adopts this exact snapshot; admission and diagnostic search recheck the Library manifest. An explicit custom mode preserves saved-snapshot workflows.

**Tech Stack:** Existing Next.js/React/TypeScript, FastAPI endpoints, PostgreSQL, OpenAI embeddings and Pinecone. No new dependencies or schemas.

**Spec:** User instruction: “it should look through all the parsed sources.” Existing PRD source eligibility, immutable snapshots, citation and cost safeguards remain applicable.

## Global constraints

- Default chunks: 500-token maximum, 75-token overlap target; one current version per document.
- Preserve 20-document, 5,000-chunk and 500,000-token preparation limits; report limits instead of truncating.
- Enumerate all Library pages. Capped options/history lists cannot establish corpus completeness.
- Exclude non-parsed or known-ineligible sources visibly. Failed reads/builds block preparation rather than silently shrinking scope.
- Preserve original scope for ambiguous request retries and all historical saved runs.
- No scientific approval, deployment or benchmark rewrite is part of this change.

## Review focus

- A parsed document added after initial load invalidates automatic all-source admission.
- A newer version or metadata revision invalidates an old ready corpus.
- Preparation errors and partial responses never enable a subset review.
- Switching modes or navigating away fences late preparation/search responses.
- Directly fetched prepared snapshots remain usable even outside the latest-20 history list.

## Task 1: Library corpus controller

Files: new `apps/web/src/lib/library-corpus.ts` and `apps/web/tests/library-corpus.test.ts`.

Interface: `createLibraryCorpus({request,onChange})` exposes `load`, `prepare`, `refresh`, `revalidate`, `dispose`; state includes loading/preparing flags, included source identities, visible exclusions, dense/hybrid snapshots, error and notice. `revalidate` returns a fully bound ready hybrid snapshot or null.

- [x] Write and run failing tests for complete pagination, current identities, two-document preparation, omissions/errors, changed scope, cancellation and caps.
- [x] Implement inventory and deterministic matching, then existing-API preparation and bounded polling.
- [x] Run the focused suite and record results.

## Task 2: Default Question scope

Files: `apps/web/src/lib/hybrid.ts`, `apps/web/src/components/hybrid-search.tsx`, new `apps/web/src/components/library-corpus-scope.tsx`, `apps/web/src/components/run-admission.tsx`, Question page, related web tests.

- [x] Write and run failing tests for adopting an exact directly prepared corpus and rejecting partial/changed identities.
- [x] Add default all-parsed mode and visible included/excluded lists; keep explicit custom snapshot mode.
- [x] Revalidate the complete manifest before review/search; preserve immutable uncertain-request retries.
- [x] Run all web tests, typecheck and production build.

## Task 3: Current workspace and delivery

- [x] Independently review the change and fix material findings.
- [x] Prepare standard chunks and a combined snapshot for the two currently parsed sources using bounded existing APIs and targeted workers.
- [x] Integrate reviewed files into the clean configured checkout and restart the web app.
- [x] Verify the combined source membership, default selection and published app routes. Re-run the user's question against the combined snapshot, preserving its prior one-source result.
- [x] Update progress with actual results and remaining limits.

## Execution notes

Work occurs in `.local/all-parsed-worktree` on `codex/all-parsed-sources`; the user's saved workspace stays authoritative for runtime data. The current Library has two parsed sources and two received records. The second parsed source has no saved chunk set. The user authorized the all-parsed scope change directly; routine preparation and integration proceed within that scope.


## Verified delivery

- Integrated the reviewed changes into the configured checkout. Question defaults to All parsed sources and displays two current eligible papers, two received exclusions and 128 prepared passages. Full membership is verified before admission; this is a point-in-time check, not an atomic lock against later Library edits.
- Dense snapshot `fa6fde91-4232-560a-b4a3-13e1fbbf095b`; hybrid snapshot `ebbbed5e-4483-55b6-b7ee-7c513dad330b`. The second paper contributed 82 newly prepared passages; the first contributed 46. Original snapshots, runs and frozen evaluations remain preserved.
- Safari confirmed the default, question preservation across custom/all mode changes, restored readiness and visible exclusion reasons. Run `3268fb03-8b7f-4050-bdc2-884a994a238e` was submitted from the real Question form and completed in 38.155 seconds. Search scope was two documents / 128 chunks; the top 40 retrieved passages were all from the Paternostro paper. Corpus inclusion does not guarantee citation or context inclusion.
- Live checking exposed an existing display failure: workflow search/context timestamps retained the database offset while the web contract requires UTC. Closed backend contracts now normalize aware timestamps without changing the instant; future producers persist normalized values. Existing rows are normalized on read without mutation. Naive timestamps remain rejected. Independent review also corrected event sorting to use datetime objects.
- Search, context, draft and evidence endpoints returned HTTP 200 after the fix. Safari displayed the same saved partial answer (four of five claims machine-supported), and its exact citation opened with a highlighted canonical passage. No replacement generation was needed. New known estimated review cost was USD 0.01930475; no remaining reservation or uncertain outcome. Unpriced services remain excluded from this estimate.
- Verification: 370 web tests; typecheck and production build; four snapshot-worker tests; 240 targeted backend tests including eight new timestamp regressions. One database-dependent test was excluded from the targeted run; the full database suite was not rerun. The initial worktree build could not resolve dependencies through an external symlink; the standard build passed in the configured checkout. Independent reviews found no remaining high/medium issues.
- API, web, review worker and snapshot-only worker are running locally. The snapshot-only flag avoids processing queued imports/removals. Operations and the existing recording guide were updated. Scientific validation and the earlier fresh-import acceptance blocker remain separate.
