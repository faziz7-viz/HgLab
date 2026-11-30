# Milestone progress

Updated: November 29, 2026 (Australia/Melbourne). Current state: M00–M15 agent-verified; M16 implementation complete with final live acceptance blocked at EuropePMC acquisition. All 2,250 backend tests and 349 web tests passed on November 22, along with type checking, build, clean installation and independent code review. Final Library/metadata visual and keyboard checks passed in Safari on November 24. Product release remains withheld. The user's “complete it” instruction authorized the engineering work, and the earlier “Keep scientific validation pending” choice remains in force. Human scientific review, fresh-user acceptance and final acceptance remain separate.

## All-parsed search and answer display follow-up

The user's instruction “it should look through all the parsed sources” is implemented. Question defaults to the complete eligible parsed Library, visibly excludes unparsed/ineligible records, and rechecks current versions and metadata before review or diagnostic search. The local Library now has a combined two-paper, 128-passage ready snapshot. The two received records were not imported by this work. Custom saved snapshots remain explicit.

A real Safari submission of the fatty-liver question completed as run `3268fb03-8b7f-4050-bdc2-884a994a238e` in 38.155 seconds. Both papers were eligible for search; the selected passages came from Paternostro. The displayed answer is partial, with four of five claims machine-supported. Its exact citation opens and revalidates the highlighted source passage. A pre-existing offset-timestamp readback bug was fixed to restore saved answers without rewriting their stored content or repeating generation.

Verification: 370 web tests, typecheck/build, four snapshot-worker tests, and 240 targeted backend tests including eight new timestamp regressions passed. One database-dependent test was explicitly excluded from that targeted selection; this is not a new full-backend-suite result. Independent reviews and native Safari checks passed. The [implementation and live verification record](superpowers/plans/2026-11-29-all-parsed-sources.md) records exact scope, limitations and identifiers. Scientific validation, the frozen evaluation and the earlier fresh-import acceptance blocker are unchanged.

Earlier milestone sections preserve their handoff history. Later explicit approval entries supersede earlier pending-approval statements.

| Milestone | Status | Evidence and authorization |
| --- | --- | --- |
| M00 — Project contract and evaluation seed | `agent-verified` | Original documents retained; actual two-case pinned-model smoke passed, 16 focused / 573 full backend tests and independent review passed |
| M01 — Smallest traced application slice | `approved` | Required checks pass; user accepted the check and explicitly directed the next milestone after the explanation |
| M02 — Four-screen shell | `approved` | Required checks passed; learner explicitly confirmed understanding and approved M03 |
| M03 — Import one public paper | `approved` | M03-r3:138 backend/48 web tests, build and live/browser autofill/import checks pass; user directed M04 after explanation and questions |
| M04 — Inspect structure-aware chunks | `approved` | 209 backend / 70 web tests, typecheck/build, live source/fixture smoke and Safari desktop/narrow/keyboard checks pass |
| M05 — Dense passage search | `approved` | 388 backend / 91 web tests, typecheck/build, live 46-chunk/two-question retrieval, source/cache/trace checks and Safari desktop/narrow/keyboard checks passed; learner reported it works and explicitly approved M06 |
| M06 — Word and meaning search with shared filters | `agent-verified` | Fresh 557 backend / 120 web tests, typecheck/build, required live replay, source UI check and independent audit passed; temporary batch authorization replaces learner gate |
| M07 — Bounded reranking and context | `agent-verified` | 605 backend /134 web tests, typecheck/build,3 actual reranks and cached replay, source/cache/cloud traces, native desktop/narrow checks and independent review passed |
| M08 — Evidence and verified citations | `agent-verified` | 698 backend /158 web tests, typecheck/build, actual supported draft and abstention,11 cloud records, native citation/keyboard/narrow checks and independent reviews passed; failed attempts preserved |
| M09 — Identity registry and deterministic counts | `agent-verified` | 757 backend /184 web, later24 checker and1 capacity, typecheck/build, five actual local scenarios and real agent-only reassessment passed; independent reviews; native UI unavailable and explicitly untested |
| M10 — Source-backed cohort relationship projection | `agent-verified` | 838 backend /210 web, typecheck/build, actual Neo4j templates/replay/truncation/stale/outage/restart/tamper and source regression passed; independent scoped and whole-integration reviews; native UI unavailable and explicitly untested |
| M11 — Recoverable paper review | `agent-verified` | Saved workflow, citation/source/count checks, recovery and independent review; native UI limitations recorded in m11-verification.json |
| M12 — Versioned briefs and exports | `agent-verified` | 1,723 backend / 287 web tests, typecheck/build, 13 actual operations and six exports; independent review; native UI untested |
| M13 — Frozen evaluation | `agent-verified` | 60 retrieval cases, 32 workflow observations (one safely failed), 3 real / 4 synthetic graph checks and deterministic replay; 1,857 full baseline / 611 final affected / 287 web checks; independent review; release withheld |
| M14 — Official Open Targets MCP contract | `agent-verified` | Bounded live adapter, 20/232 partial records, private artifacts and offline replay verified; no enrichment |
| M15 — Separate external context and approved UI | `agent-verified` | Real off/on/fault comparison, exact shared PMID without count inflation, 148 source fields and raw pagination, hashes/exports and independent review; [evidence](m15-verification.json), [walkthrough](m15-walkthrough.md) |
| M16 — Final hardening and handoff | `acceptance-blocked` | Implementation and independent review complete; 2,250 backend / 349 web tests and clean install/build passed November 22. Final native Library/metadata checks passed November 24. Fresh live import and the November 24 acquisition preflight failed with `FETCH_FAILED` before paid calls. [Evidence](m16-verification.json) |

**Historical through-M10 batch completed before M11 began.** The later through-M14 authorization below supersedes that stop. The original M00 gap is closed by the actual live evidence recorded below.

## Temporary autonomous authorization — through M10

On November 1, 2026 (America/New_York; exact message time unavailable), the user instructed: **“Continue building Human Genetics Evidence Lab autonomously through M10.”** They explicitly replace individual milestone explanation/understanding/approval gates for this batch: **“Do not pause for my explanation, understanding, or approval between milestones. Stop after completing and verifying M10; do not begin M11.”**

This supersedes earlier per-milestone authorization statements in this file and decisions for this batch only. Work proceeds sequentially, with required tests, live integration checks, manual/UI checks where tools allow, independent review, material fixes and durable evidence at every milestone. Passing work is recorded as **agent-verified**, never human-approved. No failing required check may be bypassed, no mocked replacement for live acceptance, no deployment/publication, stack changes or deferred features. Use only configured credentials and existing approved budget limits. Ask only for genuine credential/permission/scope/budget blockers.

Initial inspection: clean `codex/m06` at `ebc9420`; existing implementation extends through M06. The first incomplete requirement is M00’s selected-model smoke, followed by fresh M06 verification and M07 implementation. Work stays in the existing local checkout on `codex/through-m10`, preserving private configuration, artifacts and the established milestone-branch workflow (D14). No completed feature is being rebuilt.

## Actual learner approval

- User message: **“confirmed undertsanding - move to M01”**.
- Understanding of the M00 explanation: confirmed by that message.
- M01 authorization: explicit in that message, received after the user was told the M00 model smoke test was unrun.
- Recorded October 30, 2026 at **22:48:04 America/New_York**. This is observation time from the session clock; exact message-send time was not supplied.
- Interpretation recorded by the builder: the later direct instruction authorizes M01 progression despite the disclosed M00 gap. It does not supply a model-test result or waive model validation before research generation. See decisions D08.
- M01 acceptance / M02 approval message: **“the check passd- move to next milestone”**, after the M01 explanation and corrected browser walkthrough. The user confirms the check passed and directly authorizes progression. This is recorded as acceptance of that walkthrough; no separate verbatim statement of conceptual understanding is fabricated.
- Recorded October 30, 2026 at **23:50:05 America/New_York** (observation time; exact message-send time unavailable).
- User message: **“i understand M02 - continue to M03”**. Understanding confirmed and M03 explicitly approved. Recorded October 31, 2026 at **00:25:23 America/New_York** (observation time; exact send time unavailable).
- User message: **“okay- move to M04”** after the M03 explanations, questions and working paper-link demonstration. Recorded October 31, 2026 at 12:10:41 America/New_York (observation time; exact message-send time unavailable). This is treated as acceptance and explicit progression authorization; no separate verbatim statement of conceptual understanding is fabricated.
- User message: **“done - lets move to the next milestone”**, after the M04 verification walkthrough. Recorded October 31, 2026 (exact send time unavailable). Treated as acceptance of the walkthrough and explicit M05 progression authorization; no separate verbatim understanding statement is fabricated.

## M00 record retained

The six documentation deliverables are README, decisions, source manifest, evaluation plan, learning log, and this progress file. At the M00 handoff, document review passed, five real candidates and ten questions were present, 22 local links resolved, and independent review found no blocking document defects. Unknown scientific counts and judgments remained unknown. No app tests or traces were claimed for M00.

The original PRD remains unchanged; SHA-256: `38c39b524201720e7fedfc2286589fad6789f02e015d6d04acefacb802a51b10`.

The user confirmed API access and availability of `gpt-5.4-mini`. Its two-case test in [evaluation plan](evaluation-plan.md) has not run. M05 later established OpenAI embedding access, but this does not run or validate the selected generation model. The M00 grounded-answer smoke test remains unrun.

## M01 deliverables

- `apps/web/`: one diagnostic page; fixed Next.js server routes; safe proxy and proxy tests.
- `services/api/`: pinned Python environment; config/contracts; PostgreSQL persistence; health/readiness/diagnostic routes; safe trace adapter and tests.
- `scripts/local_db.py`: project-local PostgreSQL lifecycle with private generated local credentials.
- `scripts/smoke.py`: real local requests/read-back and optional required cloud-trace verification.
- Root npm workspace and lockfile, uv lockfile, runtime pins, `.gitignore`, `.env.example`.
- Updated [README](../README.md), [decisions](decisions.md), [learning log](learning-log.md), [plan](superpowers/plans/2026-10-30-m01.md), and [verification evidence](m01-verification.json).

Local Git was initialized on `codex/m01`; no pre-existing repository or branch existed to isolate. No remote, merge, push, publication, or paid-service setup occurred. PostgreSQL binaries were installed through Homebrew; only this project's loopback database was started, not a login/system service.

## M01 checks and observed results

| Check | Expected | Actual |
| --- | --- | --- |
| Backend behavior | Safe success/failure, config validation, read-back, outages, masking | **18 tests passed** |
| Web proxy behavior | Fixed loopback destination, safe fields/errors, bounded inputs, exact local browser origins, no raw provider errors | **11 tests passed** |
| TypeScript and production build | Compile and build without errors | **Passed** |
| Production page response | HTTP 200 with expected controls, no secrets in HTML | **Passed via HTTP and native Chrome inspection** |
| Real request success | HTTP 201; UUID request/trace IDs; saved row reads back identically | **Passed through Next.js → FastAPI → PostgreSQL** |
| Controlled failure | HTTP 500; safe fixed error; failed record persists and reads back | **Passed** |
| Restart durability | Both records remain after API and PostgreSQL restart | **Passed; unchanged records** |
| Real database outage | Health stays 200; readiness and new diagnostic return safe 503 | **Passed; database restarted afterward** |
| Redaction before trace egress | Nested fake secret absent from outgoing serialized payload | **Passed with real LangSmith SDK and captured fake HTTP transport**, no cloud calls |
| Cloud outage | Local record retained; error safely labeled | **Passed with deterministic test doubles** |
| Delivery succeeds / DB status write fails | Never falsely report tracing disabled; retain safe audit evidence | **Regression test passed; durable state is pending** |
| Live cloud success and failure traces | Actual root traces read back with matching IDs and no fake marker | **Passed:** both root runs completed, request IDs matched stored records, inputs/outputs empty, configured key and fake marker absent |
| Required live smoke gate | Must not pass without cloud evidence | **Exit 0:** browser-style Origin headers, local checks, and live read-back passed at 23:37:44 America/New_York on October 30, 2026 |
| Interactive browser walkthrough | Click both actions; inspect rendered IDs and saved-record message | **Passed through native Chrome controls:** succeeded / expected failure, distinct IDs, saved and read back, submitted traces. Browser-generated cloud runs also verified. Learner access confirmation remains pending |
| Secret and loopback checks | Local secrets ignored/private; no values in tracked files/bundles/logs; local listeners only | **Passed.** Actual local credentials absent from version-controlled content, browser artifacts and runtime logs; fake marker absent from browser artifacts/logs; .env mode 0600 and ignored; all three listeners bound to 127.0.0.1 |

Test commands and manual steps are in the README. Machine-readable sanitized IDs, actual cloud links, and the latest smoke timestamp are in [verification evidence](m01-verification.json). Earlier trace IDs recorded with `disabled` remain local IDs, not proof of LangSmith runs. The user configured the existing LangSmith credential locally; its value was not shared in chat. Configuration does not constitute M01 understanding or M02 approval.

## Defects found and fixed

- Proxy coerced a JSON array into an allowed mode string. Added a failing type-confusion test; now only a string is accepted.
- PostgreSQL's local-offset timestamp serialized differently from the UTC creation response. Added failing UTC/naive-time tests; contracts now require timezone-aware timestamps and normalize them to UTC.
- Independent review reproduced an inaccurate disabled trace state after cloud success followed by a database write failure. Added a snapshotting store regression test; initialized enabled delivery as pending and moved safe outcome audit before the status write.
- Review also found missing correlation fields in proxy-generated errors. Fixed to preserve the planned request-ID/retryability contract; safe local error IDs are logged.
- The first authenticated cloud check returned HTTP 400 because root runs with a trace ID also require `dotted_order`. Added a failing regression, then supplied the SDK's UTC timestamp-plus-run-ID ordering value on both create and completion. All 18 backend tests and the live success/failure read-back now pass. The credential did not need changing.
- After the learner reported “cant open page”, the services and HTTP response were healthy. Native Chrome opened the page but revealed that a legitimate button click was rejected with `INVALID_ORIGIN`: NextRequest normalized `127.0.0.1` to `localhost`, while the browser kept the original Origin. Two regressions using actual NextRequest failed before the fix. The handler now requires an allowed local Host and an exactly matching HTTP Origin, ignoring forwarded headers. All 11 proxy tests, typecheck/build, browser clicks, and the updated Origin-bearing live smoke pass. No cause for the learner's original navigation difficulty was established; the page was opened in Chrome for them.

All regression tests pass with the full suite. One independent implementation review was completed; both actionable findings were addressed. There are 13 third-party LangSmith Python deprecation warnings concerning a future Python 3.16 removal; they did not fail the pinned Python 3.14 checks.

## M01 handoff resolved

The user subsequently confirmed the check passed and instructed the next milestone; the actual message is recorded above. The M01 lesson distinguished logs, traces, spans, and saved application records. The page-opening issue was answered by opening Chrome, correcting the origin check, and verifying the two buttons and matching traces.

## M02 deliverables and current evidence

- Four routes: `/library`, `/question`, `/evidence`, `/brief`. Root redirects to Library. `/diagnostics` retains M01 as a utility, not a fifth primary destination.
- Typed synthetic documents/evidence, local state reducer, selected IDs and editable question/gene/disease, scope invalidation, include/exclude controls, and an editable draft with no export path.
- Persistent illustrative labels, source-version drawer, learning disclosures, and explicit empty/loading/error previews.
- [Design reference](design-reference.md), [implementation plan](superpowers/plans/2026-10-30-m02.md), and [verification evidence](m02-verification.json).

| Check | Actual result |
| --- | --- |
| State rules and existing proxy tests | **19 passed**: 8 new state tests and 11 existing proxy tests |
| TypeScript / production build | **Passed** |
| Four routes and diagnostic utility | **HTTP 200**; illustrative label and main navigation present on each research route |
| API health/readiness | **HTTP 200**; no backend changes |
| Contrast calculation | Primary 7.63:1, body 14.43:1, secondary 5.85:1, fixture label 7.68:1, focus 6.47:1 against their specified backgrounds |
| Independent implementation review | 19 tests independently passed; long-token wrapping finding fixed and visually checked at 390 px. Separate review of the final focus handler found no actionable issues |
| Desktop 1440 px flow | **Passed in Chrome:** Library → Question → Evidence → Brief; PNPLA3/liver fibrosis edits carried through, three documents selected, two evidence items included; edited draft remained illustrative with export disabled |
| Narrow 390 px flow | **Passed in Safari:** full four-screen journey, selectable cards, two selected documents and one included item preserved, editable draft, reachable source controls. A 108-character unbroken question wrapped in Question, Evidence, and Brief without observed horizontal clipping |
| Keyboard and source drawer | **Passed:** selection, scope fields, preview/create/edit actions, state controls and reset are reachable. Final Safari drawer check: Tab moves Close → Return → Close, Shift+Tab reverses, Escape closes and restores the exact Inspect opener; visible focus and lower drawer action inspected |
| Empty selection and stale results | **Passed in browser:** clearing all sources blocks review with an explanation; changing the question clears both earlier evidence and draft. Source-selection invalidation also passes the reducer test |
| Empty/loading/error states | **Passed in Evidence Workspace:** empty → Show example content, loading → Cancel preview, error → Try the example again. States explicitly say they are simulations; reset restores all three sources |
| Fixture network/export boundary | No research fetch, export/download handler, or browser storage path in the shell; examples remain local and drafts remain illustrative |

Browser checks completed October 31, 2026 around 00:21 America/New_York. Native Chrome supplied the desktop flow; Safari supplied the narrow flow after Chrome automation began returning stale observations. Fixed-size, script-free local QA iframes provided 1440×1000 and 390×844 CSS-pixel viewports. These were native browser interactions and visual inspections, not a physical-phone test or programmatic overflow measurement. Screenshots were inspected in the session, not saved as repository artifacts.

The browser check found Tab could leave the original native dialog. Boundary wrapping fixed Chrome, but Safari's default Tab preference could skip buttons. The final handler explicitly cycles the drawer's two buttons; the rebuilt Safari regression passed. Chrome's earlier boundary-only revision passed its focus checks; no final Chrome retest is claimed after its control connection stalled. All 19 web tests and the TypeScript-containing production build passed again after the final handler change.

M02's required implementation checks pass. Scientific retrieval, generation, verification, and export remain unimplemented. Its fixture-only actions do not contact the backend or LangSmith. The learner subsequently confirmed understanding and explicitly authorized M03; see the actual message above.

## Remaining work and teaching gate

1. Review the completed M03 deliverable and Week 2 explanation; answer learner questions.
2. Wait for explicit understanding confirmation and approval of **M04**. M04 is not authorized or started.
3. Retain the M00 generation-model test as unrun; resolve it before any research generation is treated as validated.

## M03 deliverables and observed checks

M03-r2 adds source acquisition/parsing/artifacts/contracts, immutable PostgreSQL document/version/metadata/span records, durable jobs and one worker, typed API routes and fixed web proxy, and the real Library/source drawer. New setup and smoke commands are in [README](../README.md). [Source notes](m03-source-notes.md), [decisions D11](decisions.md), [learning log](learning-log.md), and [verification evidence](m03-verification.json) record the implementation and its limits. The work is on `codex/m03`; no external deployment, provider signup, or generation call occurred.

| Check | Observed result |
| --- | --- |
| Backend suite | **95 passed**, including exact-byte duplicate safety, immutable-version identity, both identifier/full-text import orders, conflict/rights provenance, unreadable files, SSRF/size limits, parser isolation, interrupted jobs, bounded retry and exhausted recovery. 13 third-party LangSmith Python deprecation warnings |
| Web suite | **33 passed**, including fixed proxy routes/origins, bounded requests/responses, rights provenance, request reuse, durable job lookup, and all previous shell/proxy cases |
| TypeScript / production build | **Passed** |
| Real public paper through running Next.js → API → worker | **Passed** for P06: one document, 85 exact spans, 23 authors, CC BY 4.0 evidence, matching immutable XML hash |
| Repeated request / repeated content | **Passed**: same request returns same job; different input with identical source bytes reuses document/version, without another content record |
| Abstract-only derivative | **Passed**: separately inspectable version of the same paper; full text remains the current usable coverage |
| Exact passage reconstruction | **Passed for all 85 spans**: raw artifact slices match passages, normalized-text hashes match |
| Import trace | **Passed live read-back**: completed root plus validate/acquire/parse/publish children; matching job ID, empty inputs/outputs, configured key and fake marker absent |
| Failed-job retry | **Passed through isolated FastAPI HTTP routes and real PostgreSQL**: an injected fetch failure on attempt 1, explicit retry, real HTTPS acquisition succeeds on attempt 2 with the same document/job. A first smoke attempt encountered an additional real download failure; a subsequent complete check passed. Raw failure details were suppressed; no exact network cause is claimed |
| Unsupported / blank PDF | **Passed in isolated HTTP walkthrough**: unsupported bytes return 415; blank PDF is quarantined with zero usable spans. Synthetic fixtures explicitly labeled and removed with their disposable test workspace |
| Identifier-only intake | **Passed**: metadata-only, unverified identity, review-required; no full-text claim |
| Independent review | Reported provenance stripping, table/footnote loss, premature identity verification, inaccessible older retries, and exhausted-interruption state. Regressions reproduced the issues; fixes pass. Final narrow review found no blocking defects |
| Native M03 browser, keyboard, desktop/narrow acceptance | **Passed in Safari**, using1440×1000 and390×844 CSS-pixel previews: button repeat/reuse, citation/rights/version inspection, abstract coverage, job lookup, empty search/recovery, passages/load-more and keyboard navigation. Pointer-open focus regression fixed and verified for both openers. Chrome observations stayed stale; no M03 Chrome pass claimed |

The real document ID is `2c6dc7b6-6730-45f1-aa73-c37d6bb931b3`; full-text version `261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b`; import job `c522bc4e-8e84-4933-a734-4bce438e8242`. Source acquisition was October 31, 2026 at 14:09:23 UTC. The source inspector records the original XML route and section/paragraph locators; [original HSD17B13 subsection](https://pmc.ncbi.nlm.nih.gov/articles/PMC8382644/#Sec11) is confirmed in XML, though the external PMC web page presents a browser challenge. No challenge was bypassed.

M03 teaches loaders versus parsers, document identity versus exact file identity, immutable versions/spans, and why ingestion errors can corrupt later answers (W2-F/W2-G). It implements no chunks, embeddings, retrieval, research generation or exports. Three complex tables remain explicitly excluded from quantitative extraction; one linked supplement is not acquired. The source is inspectable, not indexed.

M03 is `awaiting_review`: required implementation and acceptance checks pass. The learner's M03 understanding confirmation and explicit M04 approval have **not** been received. No M04 work is authorized.

### M03 browser completion and focus correction

The user replied **“Browser is open and Mac unlocked”**. This supplied access for browser checks; it is not M03 understanding confirmation or M04 approval. Safari completed the checks recorded at **October 31, 2026,10:48:58 America/New_York** (observation time). Chrome remained stale. The temporary script-free preview server was stopped, and the direct Library was left open.

A pointer-opened drawer initially returned focus to the page in Safari because clicking a button does not always focus it. Both Inspect handlers now focus their own button before opening. The failure was reproduced twice; after rebuilding, Escape returned to the exact row opener and the job-panel opener. Tab/Shift+Tab containment, keyboard version selection and loading further passages were observed. The 33 web tests, TypeScript and production build passed after this two-handler change; backend behavior did not change.

Full-text and abstract-only versions remained distinct, source/rights details and long identifiers wrapped in the narrow view, and a no-match search recovered after clearing. Existing HTTP checks remain the evidence for unsupported/scanned fixtures and controlled failure/retry; no native browser fixture upload or retry is claimed. Screenshots were inspected in the session, not committed.

### M03 automatic paper-link intake (r3)

The learner chose **“paper link”**, then clarified: **“when i paste the link - other fields should fill out by extracting the lisence etc - right now when i paste link - it deosnt do anything”**. This authorizes the M03 usability refinement; it is not approval of M04.

Pasting a supported paper link now automatically fills citation details and available article-specific license evidence. The form shows lookup status, clears old results when the link changes, and preserves review before import. Editable citation fields remain distinguishable from source metadata. The backend binds imports to immutable workspace-scoped lookup snapshots. Manual intake remains available.

Checks: **138 backend tests**, **48 web tests**, TypeScript, production build and final independent review pass. The backend suite retains 13 existing LangSmith deprecation warnings. New regressions cover automatic scheduling/stale results, bounded supported-link resolution, missing text/rights, immutable preview scope/expiry, changed metadata, and citation-only evidence.

Native Safari: pasted PubMed `34076851` without clicking a lookup button; observed title, 23 authors, 2021, DOI/PMID/PMCID, CC BY 4.0 license URL, evidence URL and permission statement. Both confirmations initially unchecked; full-text import succeeded and reused existing version `261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b`, leaving **one paper and two versions**. Job `8ea39a6e-1f35-4a7d-8c70-2346281cb3b4` reports submitted trace `c1b12538-4cba-4ac7-b2a5-7903f9f8a0ef`; this new trace was not independently read back from LangSmith. The earlier M03 read-back evidence is unchanged.

Changing to an unsupported link immediately removed old fields and showed recovery guidance. At 390 CSS pixels, DOI paste also autofilled, the top form layout was visually inspected, and Option+Tab/Return activated the example lookup. Narrow acceptance is a browser iframe preview, not a physical-device check. Full import was checked on the desktop page. Root read-back at `2026-10-31T15:57:30.993087Z` confirmed successful duplicate reuse and preserved source counts.

See the [implementation plan](superpowers/plans/2026-10-31-m03-paper-link.md) and [verification record](m03-verification.json). M03 remains **awaiting learner understanding review**. M04 has not been approved or started.

## M04 authorization and implementation

The learner explicitly directed M04. Its approved PRD specifies 500/75 token-measured chunks, preserved source mappings, safe table handling, immutable configurations and visual comparison. The design and implementation plan record builder choices. Earlier statements that M04 was pending describe the earlier handoff, not current authorization. No M05 work is authorized.


## M04-r1 delivery and review gate

M04 implementation and required checks pass. The learner has not yet reviewed this deliverable, confirmed M04 understanding, or approved M05. **M05 is not authorized.**

Deliverables: token-measured recursive splitter; immutable scoped chunk sets and source mappings; conservative table row groups/review exclusions; Library chunk/source comparison; labeled boundary fixture; [walkthrough](m04-walkthrough.md), [comparison](m04-boundary-evaluation.md), and [verification record](m04-verification.json). HSD17B13 remains the first case; gene/disease remain configurable.

Observed checks on October 31, 2026:

- Backend: **209 passed**, 13 existing LangSmith deprecation warnings. Web: **70 passed**. Typecheck, production build and diff checks passed.
- Live Next.js → API → PostgreSQL/artifact check: P06 set `93adb8bc-5309-5853-9aed-9cd1b48d4aa3`, **46 chunks**, maximum 499 actual tokens, all overlap ≤75. All **27,783 included source code points** map exactly; three complex tables (4,388 code points) are explicitly excluded. Rerun reused the full saved set and the original source document remained unchanged.
- Fixture 500/75, 300/50, 800/100: **13/19/10 chunks** with full included-span coverage. New configuration IDs coexist; all prior sets and details remain unchanged. Safe row groups preserve headers/units, uncertain table stays excluded, and the disposable workspace is deleted.
- Native Safari: long Discussion first/middle/final, short Genotyping, table caption restrictions, version reset, reuse message, 1440 px side-by-side and 390 px stacked comparisons, invalid-setting feedback, focus wrapping and Escape/opener return passed. Fixed-size iframe previews are not physical-device tests.
- Independent review found source-coverage guard gaps, nested-table safety, and proxy request/provenance mismatches. Each was corrected with regression checks and independently rechecked. PRD fingerprint remains unchanged.

Known boundary limitation: an illustrative claim and its qualification, separated by 1,991 tokens, never share one chunk under the three tested settings. This is not a retrieval benchmark; M05 retrieval and later verification are unbuilt. No model/embedding call or paid setup occurred. Tokenizer vocabulary was downloaded from its public source and cached locally.

The local API/web/database remain available, the ingestion worker has been restarted, and the temporary preview server is stopped. The M00 model smoke remains the previously recorded unrun gap. Next action is learner walkthrough/questions and explicit understanding/progression approval, not automatic M05 work.

## M05 authorization and observed checks

The learner accepted the M04 walkthrough and explicitly requested the next milestone with **“done - lets move to the next milestone”**. This authorizes M05 only. The builder explained its outcome, files and checks before edits. Baseline: 209 backend tests and 70 web tests passed. Work is on `codex/m05` from `d1c2189`. Generation and M06 remain unavailable.

### Local account setup and explicit paid-project exception

The learner configured credentials locally and confirmed that the existing Pinecone project uses a paid plan. Read-only discovery found the existing `human-genetics-m05` index using integrated `llama-text-embed-v2`/1024; it correctly failed the OpenAI 1536 compatibility gate. No compatible existing index was available.

After receiving the proposed name/configuration, bounded 46-chunk/two-question test and usage/storage-charge disclosure, the learner answered **“Approve this existing-plan setup and test”**. This narrow exception covers a separate compatible index in the existing paid project and this bounded acceptance exercise. It does not authorize a plan upgrade, new subscription, arbitrary corpus re-embedding or M06.

The builder updated only `PINECONE_INDEX_NAME` in the private local `.env` and created `human-genetics-m05-dense`. The original index and subscription settings were preserved. Live describe confirmed managed AWS/us-east-1, cosine, 1536 dimensions and readiness. The provider validator now accepts the automatically supplied reserved `_sparse_values` schema field on a classic index, while still sending dense vectors only and rejecting integrated/document indexes.

### M05 verification record

| Check | Observed result |
| --- | --- |
| Final backend regression suite | **388 passed**, 13 existing upstream LangSmith deprecation warnings, 22.07 seconds; worker stopped during database tests |
| Web suite / TypeScript | **91 passed** / **passed** |
| Final production build | **Passed:** `npm run build`, exit 0; final API/web/worker restarted |
| Live selected snapshot | **Passed:** one full-text P06 source, saved 500/75 chunk set, **46 chunks**, fixed OpenAI 1536-dimensional configuration, reconciled `dense_ready` |
| Exact-topic and paraphrase search | **Passed:** 40 candidates each, all matched the selected immutable membership and canonical local chunk text; finite scores and unique ranks/IDs; no rejected candidates |
| Repeated selection/query | **Passed:** snapshot and query reuse; final smoke replay was cached, with unchanged original-operation accounting and no repeat embedding work |
| Actual embedding usage | **4 calls / 10,093 input tokens**, including 10,049 document tokens over two calls and 22 tokens for each of two questions; **USD 0.00020186 embedding-only estimate** at the recorded rate. Pinecone/storage and other service costs are excluded; total remains partial |
| Live trace read-back | **Passed on the complete rerun:** indexing plus both search root traces, each with five completed children; empty inputs/outputs and safe metadata checked. The first live verification stopped at the trace check; its exact earlier failure cause is unproven |
| Manual top-three passage inspection | **Completed:** both wordings returned a useful direct HSD17B13 Results passage at rank 3, with Discussion/background, genotyping and other-gene material also ranking above it. This is a small relevance observation, not a benchmark or scientific support assessment |
| Native Safari desktop / keyboard / source inspection | **Passed:** cached search, keyboard interaction and exact source inspection |
| Final narrow-browser acceptance | **Passed in Safari:** 390×844 CSS-pixel iframe; saved snapshot selection, wrapped IDs/configuration, stacked form, keyboard paraphrase search, cached results and exact source inspection. Visual check, not physical-device testing |
| Independent review | Original component findings and final status-refresh P2 corrected and scoped re-reviewed; no outstanding code-review finding. Ready status/list reads now return revocation after index, source-state or metadata changes without provider calls |

The sanitized local execution report is `.local/m05-smoke.json`; it is not a tracked scientific artifact. Its automated `human_relevance_assessment` field still says pending because the script does not perform the separate manual review recorded above. [Tracked verification evidence](m05-verification.json) combines that execution report with the separate manual, browser and regression checks.

For the exact-topic question, rank 1 was HSD17B13 Discussion mixed with PNPLA3 material, rank 2 was Methods/Genotyping, and rank 3 was the direct HSD17B13 Results subsection. For the paraphrase, rank 1 was the same Discussion passage, rank 2 was PNPLA3-heavy Discussion, and rank 3 was the same Results passage. Dense similarity found related text but did not consistently put the most direct result first. No claim about a genetic effect, causality, clinical use or comprehensive retrieval follows from this exercise.

Remaining gate: learner walkthrough, questions, understanding confirmation and explicit M06 approval. The M00 generation-model smoke gap remains open. Neither passing automation nor the paid-project setup exception authorizes M06.

Final root checks completed October 31, 2026 around 23:30 America/New_York. Safari desktop keyboard input and Space activation executed the approved exact question; at 390 pixels the approved paraphrase also returned cached scoped results. Editing the question removed results and source inspection; changing selection removed readiness and disabled search. Cache audit labels distinguished the original usage from the present reuse. Screenshots were inspected in-session, not committed; Chrome supplied no final M05 pass. API/web/database/worker are running, and the temporary preview server is stopped. A final read of the real reservation ledger confirmed four calls, 10,093 tokens and no uncertain charges.

## M06 authorization and start

The learner reported **“works- move to next milestone”** after trying the M05 searches. This records acceptance and explicit M06 authorization; no separate verbatim conceptual explanation is invented. Earlier M05 pending-approval statements describe the previous handoff. The builder explained outcome, files and checks before changes. M06 adds PostgreSQL lexical retrieval, shared filters and RRF only. HSD17B13 remains the first test and topic hints stay configurable. No M07, reranking or answer generation is authorized. The M00 generation-model smoke gap remains. Design/plan are in `docs/superpowers`; branch `codex/m06` starts at `1a406b2`.


## M06 delivery and review gate

M06 adds local PostgreSQL word/identifier retrieval, one shared eligible scope for both stores, exact equal-weight RRF, configurable limits/k, branch comparisons and source inspection. Both representations reconcile before a separate hybrid snapshot becomes `ready`. The four primary screens remain; M05 dense diagnostics are secondary. Gene/disease remain configurable. No M07 work has started.

Deliverables: [walkthrough and actual ranking comparison](m06-walkthrough.md), [verification record](m06-verification.json), retrieval modules under `services/api/app/retrieval`, hybrid Question UI/proxy/contracts under `apps/web/src`, and `scripts/m06_smoke.py`. No new dependency, service, index or subscription was added.

| Check | Actual result |
| --- | --- |
| Final backend suite | **555 passed**, 13 existing LangSmith warnings, 50.45 seconds |
| Later trace-helper focused tests | **2 passed** after the rate-limit read-back correction; no claim of a single 557-test full run |
| Web / TypeScript / production build | **120 passed / passed / passed** |
| Independent review | Component reviews, integrated broad review and scoped corrections clean; final checklist found no missing automated M06 acceptance item |
| Reconciled hybrid readiness | **46 chunks**, new snapshot `7672a950-1098-56b0-99e7-0e959b838510`, attempt 1; dense parent `75d37704-3ea5-5cb2-a054-18408c21abc1` unchanged |
| Exact-ID / paraphrase | **45 / 44** fused passages; each branch returned 40; canonical text/scope and independently computed fusion verified |
| Year/full-text / zero eligible | 2021–2021/full-text kept 1 document and 46 chunks; From 2022/full-text kept zero; no silent relaxation and no branch calls for empty scope |
| Cache and cost | Snapshot/query reuse passed. Bounded acceptance made **0 new embedding calls**; preflight ledger stayed at 6 calls / 17,797 tokens / USD0.00035594 embedding estimate / zero uncertain reservations |
| Cloud trace read-back | **35 completed records across 5 roots**, one batch, safe metadata and empty inputs/outputs verified |
| Native Chrome | Desktop ready selection, Tab/Space search, source excerpts, filters; 390×844 preview paraphrase, wrapping, rank table and edit invalidation passed |
| Manual relevance | Direct HSD17B13 Results: dense3/lexical32/fused11 for exact-ID; dense3/lexical31/fused10 for paraphrase. More candidates did not improve this passage's rank |

The first live attempt stopped on LangSmith HTTP429 during trace read-back after successful retrieval. The helper now batches expected IDs and does not immediately retry a rate limit. Its two focused tests and final complete live rerun passed. Original nonempty searches each recorded one Pinecone read unit; the final cached replay displays original usage. Reconciliation/storage costs remain partial. The preflight embedding totals differ from the earlier M05 exercise totals and are not assigned to M06; no new embeddings were made during the bounded acceptance exercise.

Browser scope: native Chrome, with a script-free 390-pixel iframe rather than a physical device. Numeric-field automation did not reliably enter a valid nondefault RRF k; only edit invalidation was manually observed, with valid settings and bounds covered by automated checks. Final direct Question page has default hints and the prepared hybrid selected. API/web/database/worker remain running; temporary preview server stopped. No Safari final acceptance is claimed for M06.

Rulings and review outcomes are preserved in [decisions D14](decisions.md#d14--m06-shared-scope-hybrid-retrieval) and the verification record. The PRD is unchanged. M00's generation-model smoke remains unrun. **Next action: learner walkthrough, questions, understanding confirmation and explicit M07 approval. Never automatic progression.**

## Batch M06 re-verification — November 1, 2026

No product changes or rebuilt features. Fresh full backend suite: **557 passed**, 13 existing upstream LangSmith warnings (57.71 seconds); independent reviewer reran **120 web** and **74 targeted backend** checks. TypeScript and production build passed. `scripts/m06_smoke.py --live --dense-snapshot 75d37704-3ea5-5cb2-a054-18408c21abc1` passed actual local/provider trace readback, all four query/filter cases, cache identity, canonical text/RRF and unchanged embedding ledger. Native Chrome reran the cached exact query and opened the target Results passage with exact source spans/offsets. Evidence: [batch verification](m06-batch-verification.json). Independent audit found no material M06 defect; known relevance and nondefault-k browser limitations remain disclosed. This is agent verification, not human approval. M07 awaits resolution of the earlier M00 smoke, then continues automatically.

## Batch M00 gap closed — November 1, 2026

The original two synthetic cases ran through the configured OpenAI account with pinned `gpt-5.4-mini-2026-03-17`, strict schema, no tools, reasoning none and ≤300 output tokens/case. Actual A names DEMO-GENE with the allowed citation; B explicitly states that the entry establishes no independent participant count. **Two calls, 381 input/79 output tokens, USD0.00064125 estimated token cost.** No source data entered the corpus. Actual results and initial checker failure are retained in [M00 evidence](m00-verification.json).

A narrow checker bug rejected the negative determiner “any”. Its new regression failed before correction; all 16 focused tests then passed. Saved actual outputs were revalidated without any further API calls, and initial evidence remains intact. Independent review found no material issue, checked identical output/model/usage/prompt hashes and repeat-call rejection. Final full backend suite **573 passed**, 13 existing upstream warnings, 59.76 seconds. Existing web 120/typecheck/build and M06 live/UI checks passed in this batch; the standalone smoke does not change the app. M00 is agent-verified, not human-approved. Earlier pending-M00 notes are historical and superseded by this evidence.

Next: M07, automatically authorized by the temporary batch instruction. M11 remains out of scope.

## M07 in progress

Starts from `aa7c883` after resolved M00 and re-verified M06. Design/plan: `docs/superpowers/specs/2026-11-01-m07-design.md`, `docs/superpowers/plans/2026-11-01-m07.md`. Model availability, API limits and public price row checked; evidence in `m07-provider-check.json`. Task 1 backend, Task 2 disjoint web boundary/UI, Task 3 live/manual/review gates. No M08 work until M07 passes.

## M07 verified — automatic continuation to M08

M07 delivers pinned Pinecone reranking, canonical context selection, durable shared budget/idempotency, explicit fused fallback, local sanitized stage audit and inspectable Question controls. Evidence: [M07 verification](m07-verification.json). Final backend suite **605 passed**,13 existing LangSmith warnings,74.10seconds; web **134 passed**, typecheck/build and diff checks passed. Three actual reranker requests settled at **USD0.006**, zero new embeddings. Exact/paraphrase changed ordering; one-candidate comparison stayed rank1. Canonical source excerpts, cache identity and15 cloud trace records passed, then cached replay passed after review with no new rerank calls.

Independent review found missing durable stage history on cloud-trace failure. Fixed with an additive sanitized local audit and outage/post-egress revocation regressions; reviewer rechecked and found no remaining material issue. Existing prepatch live rows retain their original result/cloud trace, with empty local audit; no historical timing was manufactured.

Native Chrome checked exact context and both selected source excerpts, unchanged-order case, cached cost labels, settings invalidation, and actual paraphrase at390px. Simulated timeout used the actual presentation component with an explicitly illustrative fixture, plus deterministic backend timeout tests; it is not a live provider failure. Source selectors initially appeared empty in collapsed native accessibility output; opening them showed options, and the app worked. No code defect or hydration failure was found.

Relevance remains limited: exact target Results improved fused11→rerank5 but did not enter the final two-passage document allowance; Discussion chunks were selected. These606tokens are source material, not a verified answer. The small single-source exercise establishes bounded behavior, not comprehensive evidence or stronger science. Provider total elapsed check can overrun by one bounded read; partial costs and upstream deprecation warnings remain.

**M07 is agent-verified, not human-approved. M08 is now next under the temporary batch authorization. No M11.**

## M08 implementation record

Starts from verified M07 `eed70e0`. Design and exact shared wire contract in `docs/superpowers/specs/2026-11-01-m08-design.md`; plan in `docs/superpowers/plans/2026-11-01-m08.md`. Separate extraction, draft and support calls use the M00 pinned model with one optional bounded repair/recheck. PostgreSQL retains revisions, budget reservations and sanitized stage history. Web/backend tasks have disjoint ownership; only root runs the limited actual evaluation. M09 has not started.

### M08 first live evaluation — required check failed safely

Draft `aacad1a9-fc4d-4b15-bbef-7337fe4124b0` used the actual configured model on the exact saved M07 context. It completed **insufficient**, with every proposed extraction rejected and no supported claims. The answerable-case gate failed, so M09 did not start. Actual usage: **1 call,1,340 input/579 output tokens, USD0.0036105 settled**, no uncertain charge. Native Chrome showed the abstention and rejected-evidence warnings. Original result/IDs/usage/trace retained in `.local/m08-smoke.json`.

The extraction proposal had not been retained, so its precise rejection reasons cannot now be established; no reason is invented. The correction adds immutable local extraction proposals and fixed rejection diagnostics (no raw text in public audit/cloud traces), and makes the prompt reflect the existing exact-quote/field/value rules. Citation and numeric guards are not relaxed. The initial failed record remains unchanged and auditable.

Ruling: after affected checks and independent review, permit a deliberately new `m08-live-v2` evaluation of the same two required cases, each under USD0.25/run and the existing USD5/day admission. This adds at most two drafts after the single settled failed case, still within the user's approved budget; no automatic retry or uncertain-charge replay. Preserve the v1 report, use distinct operation keys and `.local/m08-smoke-v2.json`, and stop again on any required failure. This replaces the plan's initial two-draft evaluation estimate because live evidence exposed a failure.

### M08 second live evaluation — readback and identity findings

Draft `13c99236-50cd-4be6-87f5-18c71e2df7fa` completed a partial result: three accepted evidence extractions, three claims, five generation/support/repair calls, **4,731 input/1,977 output tokens, USD0.01244475 settled**, no uncertain charge. The web readback returned502 because it incorrectly equated a content version's original metadata revision with the retrieval snapshot's later pinned revision. Backend200 and the original completed result were preserved in `.local/m08-smoke-v2.json`.

Independent review then identified a substantive scientific defect: a machine-supported “Another study…” statement combined different endpoints/models from the same authors' study without a curated identity basis. Exact quotes and offsets passed, but semantic support was insufficient. A proposed conflict was likewise misleading, although explicitly unresolved. M08 remains incomplete and M09 has not started. The fix adds implicit identity-language regressions and fail-closed reads for formerly supported claims that no longer satisfy the deterministic guard; the immutable original result is not rewritten. Conflict instructions now require a comparable endpoint and comparison.

After these fixes, affected checks and independent re-review pass, a deliberate `m08-live-v3` evaluation may run the two required cases within the existing USD0.25/run and USD5/day limits. The failed v1/v2 attempts remain preserved; neither is represented as passing, and there is no automatic paid retry. The source-grounded case has now exposed two distinct failures; total settled generation spending for them is USD0.01605525. The unanswerable case has not yet been called.

### M08 third live evaluation — manual scope failure, unanswerable passes

The source draft `bb0e36f8-54f0-4f3a-9400-6bfc92e72f52` passed the earlier automated citation checks but failed manual review: it inserted `rs72613567` into a claim whose quotation named only HSD17B13/TM6SF2. Its model checker accepted that unsupported specificity despite limitations admitting the gap. **3 calls,2,370 input/920 output tokens,USD0.0059175 settled.** Independent reviewer confirmed a material scope failure. The cloud trace check also stopped; its specific error is being diagnosed.

The required unanswerable question completed as **insufficient,zero claims**, draft `67bec017-3cec-4ba3-a38c-5e3ce99f2f01`: **2 calls,2,491 input/709 output tokens,USD0.00505875 settled**, no uncertain charges. This actual abstention is preserved and can be revalidated without another paid call.

Conservative M08 rule: a supported scientific claim must appear verbatim within every attached canonical quotation, alongside existing independent semantic, identity, location, numeric and count checks. Paraphrases remain unresolved. Exact wording is necessary, not sufficient; negation/context still require semantic checking. This reduced capability is explicitly disclosed. The change does not rewrite historical results; unsafe earlier classifications fail closed on read. After tests and independent review pass, one deliberate `m08-live-v4` source-grounded case is permitted within the existing budget, reusing the prior unanswerable case. No M09 progression before full acceptance.

### M08 fourth live evaluation — safe insufficiency and corrected evaluation scope

Draft `034dcff4-25e8-465b-ab2a-2a8dd4ede2f0` completed insufficient with two exact-source claims remaining unresolved, **5 calls,3,903 input/1,262 output tokens,USD0.00860625 settled**. The checker explicitly declined fragments lacking surrounding context. The original question's expected supported answer was also too strong for the selected Discussion passages: independent canonical review found no established rs72613567/fibrosis direction or effect in that context. The original positive-case gate remains failed, preserved in `.local/m08-smoke-v4.json`; it is not relabeled as successful.

The support/recheck input is being corrected to include the surrounding **already selected canonical mapping region**, with deduplicated source references. This adds no new source or retrieval and preserves the same payload/call/deadline bounds. Exact quotations alone can omit nearby negation or qualifiers; the checker must see available context and still return unknown when insufficient.

After checks/review, the declared `m08-live-v5` development case asks: **“Which genetic model was described as most robust for predicting advanced and significant fibrosis when added to well-known clinical factors?”** Canonical inspection identified a direct full clause in the source. The source-grounded gate remains at least one supported, correctly scoped claim with every citation verified; no assertion or numeric criterion is weakened. This new query/context and one draft stay within existing approved limits. The real prior unanswerable case is reused by fresh GET. Settled M08 generation cost through v4 is USD0.03563775 across five drafts; no uncertainty or invoice-total claim. M09 has not started.

The original v3 trace failure's exact cause was not retained. A separate read-only probe observed ReadTimeout with the inherited1.5-second production write timeout. Acceptance readback now permits20seconds with no SDK/application retry, and both actual v3 traces passed (5 and4 completed children; sanitized metadata, empty inputs/outputs). Production trace-write deadlines remain unchanged.

## M08 verified — automatic continuation to M09

Final evidence: [M08 verification](m08-verification.json). Backend **698 passed** (13 existing warnings,96.65seconds); focused70, web**158**, TypeScript/build passed. Final smoke reporting/reuse checks23passed. Independent backend, web, live-content and final focus reviews passed. Required live acceptance and complete cached replay passed, with11 actual cloud trace records checked. Earlier failed attempts and the mis-specified positive question remain preserved above.

The final narrow question returns a scoped PNPLA3 model statement with one exact citation, draft `f54ae132-7365-4978-97ff-e2b4414dbf45`. Native Chrome opened every citation (one), checked the highlighted source paragraph, metadata/version/DOI, and completed the cached Question→context→draft flow. At390×844CSSpixels, wrapping, source drawer, Tab/ShiftTab loop, Escape/opener restoration, local cancellation and same-record reload passed. A keyboard wrap defect was fixed and independently reviewed before rechecking. This is iframe/narrow-browser testing, not a physical phone test.

The actual pediatric-treatment question abstains with zero claims, draft `67bec017-3cec-4ba3-a38c-5e3ce99f2f01`, reused without new generation. Removed-passage and abstract-only visuals use the real presentation component with explicit illustrative data; the removal state comes from the real deterministic verifier, not a live provider substitute.

M08 made **6 actual drafts,19 generation calls,18,414 input/6,250 output tokens,USD0.04193550 estimated generation cost**, all settled. Two new query embeddings used44tokens (USD0.00000088) and two new rerank requests costUSD0.004. Infrastructure/storage and Pinecone retrieval costs are excluded. Final cached smoke/UI replay created no further generation work. Failed source attempts are included, not hidden.

Checker `m08-v4` requires exact claim wording in every canonical quote, separate semantics assessed with the surrounding already selected mapping, deterministic identity/location/numeric checks and unavailable-count-basis rejection. Non-verbatim paraphrases remain unresolved. Unanswered questions/conflicts make an otherwise supported answer partial. Old unsafe results fail closed without rewriting immutable history. This is a conservative source-quotation draft, not expert scientific approval or a retrieval-quality benchmark. The original variant-specific question remains unsupported by its selected context. LangGraph resume/cancellation and exports remain deferred.

**M08 is agent-verified, not human-approved. M09 now proceeds under the temporary authorization. M11 remains forbidden.**

## M09 in progress

Starts from M08 commit `953cbde`. Design/plan: `docs/superpowers/specs/2026-11-01-m09-design.md` and `docs/superpowers/plans/2026-11-01-m09.md`. Independent design review confirmed the immutable pin/count scope and review-provenance requirements. Research human attestation is an explicit local user action, never manufactured by the agent; agent checks remain excluded from reviewed-study counts. Positive scenarios use isolated, clearly illustrative fixture records. Older M08 runs remain unassessed; explicit reassessments are separate artifacts. No graph/M10 implementation begins before M09 passes.

## M09 verified — automatic continuation to M10

[Verification evidence](m09-verification.json). PostgreSQL now holds append-only study/cohort identities, canonical cited assertions, explicit review provenance, immutable snapshots and count summaries. Real identified-study counts require an unambiguous human-attested study and document link; agent proposals do not count. New drafts atomically pin registry/count sidecars; old M08 drafts remain unassessed at creation. Explicit reassessments never rewrite earlier science or counts.

Backend757passed (13 existing warnings,105.74s), focused91, web184, TypeScript/build passed. Subsequent test-only capacity refinement1passed; strengthened acceptance-checker24passed. Independent backend/web reviews closed all material findings. Fixes cover wrong count-result/input binding, duplicate identity exclusion, direct history deletion, write capacities, complete fixture review provenance, snapshot IDs, body limits, sidecar integrity and missing concurrency/isolation/withdrawal regressions. The initial full-suite hash-test failure and acceptance-checker false-pass risk are retained in the evidence.

Actual local PostgreSQL/HTTP checks and strict replay passed: two reports/one study; one report/three analyses; meta-analysis membership; same-name/unknown-overlap records; and historical correction from one to two identified studies while the old assessment stays unchanged. Every semantic negative completed HTTP200 with valid:false. The actual M08 source draft retained its supported claim and citation; its proposed study/link plus agent-only uncertain review remained excluded, with1document/0identifiedstudies and null independence/participants. No provider calls or human attestations occurred.

Native M09 walkthrough could not run: Chrome and Safari returned cgWindowNotFound; no browser surface was available and a fresh Chrome tab request failed. Under the user's “where tools allow” instruction, this is recorded as untested, not a manual pass. Visual, keyboard, narrow viewport and hydration checks remain a limitation. Actual HTTP scenarios, guarded error responses and automated UI/controller/wire checks are distinct evidence. An ad hoc HTML probe expected client-rendered text in the server loading shell; that assumption was invalid. Two error probes initially used backend-style expected statuses for the web boundary; inspection established its closed-route400 and oversize413 responses, preserved in the evidence without product changes.

M09 is agent-verified, not human-approved. M10 now proceeds under the existing temporary authorization; no M11, deployment or publication.

## M10 in progress

Starts from verifiedM09commit755046b. Design/plan in docs/superpowers/specs/2026-11-01-m10-design.md and plans/2026-11-01-m10.md. Independent preflight clarified exact source scope, revision/replay/deadline behavior and immutable saved graph results. LocalNeo4jCommunity setup uses officialHomebrew andisolatedprojectdirectories; no hostedservice. Backend/web implementation follows fixedwirecontract; actualNeo4j replay/outage checks mandatory. NativeUI currentlyunavailablewillberetried. M11 is not authorized.

### M10 integration checks passed; final review in progress

Stable final backend run:838passed,13 existing LangSmith warnings,106.01seconds. The superseded819pass/8helper-failure run overlapped helper/test edits; it is preserved, not treated as a pass. Final helper32targeted and independent backend/web/runtime reviews passed their scopes. Initial final web208/type/build passed; source inspection found one last recovery-button mismatch (processing at exhausted attempt3 must still allow the lock-protected recovery probe), now assigned for a focused UI correction and recheck.

Actual PostgreSQL/Neo4j/HTTP acceptance passed in `.local/m10-smoke.json`: background preparation via POST; shared resource7nodes/6edges without fabricated overlap; cited subset2nodes/1edge with unreviewed disjointness excluded; unknown pair2nodes/0edges; meta membership3nodes/2edges. Explicit event replay preserved exact actual canonical row sets. The2node query truncates visibly. Old history remains stale on its original basis. Actual Neo4j stop yields unavailable current status and an empty fresh result; explicit immutable history still reads identically. Restart revalidates ready and unchanged graph rows. The original real M08 draft still has its supported claim/citation and unassessed original count history. No model/cloud calls or human attestations were performed.

Final native retry after production restart still has browsers[] and Chrome cgWindowNotFound. M09/M10 visual, keyboard, narrow and hydration checks remain untested; no manual pass is invented. Final tamper/error probes, whole-M10 review, durable evidence and local commit remain. M11 has not started.

Final live tamper/error probes passed: altering only the synthetic subset edge relation, leaving metadata unchanged, made status and a fresh query unavailable with no graph/provenance. The exact original row and metadata were restored; readiness returned. Invalid template/root400, foreign origin403 and oversized body413 returned exact safe codes. The UI recovery gate is fixed; affected13checks, final210webtests, typecheck/build passed. Whole-M10 independent review remains before final completion; implementation/evidence checkpoint will be committed locally for that review.

## M10 verified — authorized batch complete; stopped before M11

[Final M10 verification](m10-verification.json), implementation commit `591e8db`. Stable backend838passed,13 existing upstream warnings,106.01seconds; final web210passed, TypeScript and production build passed. The final UI correction also has13 affected checks. Runtime helper32 and independent acceptance-checker20 are included in the full backend result. Actual local acceptance and tamper/error probes passed as recorded above. After the final production restart, all four pages returned HTTP200, current subset projection was ready, and its saved result remained identical. This server readback does not establish browser hydration.

Independent backend, web, runtime and final whole-integration reviews found no unresolved material finding after fixes. Corrections include exact scoped graph/source reconciliation, fresh head checks, nested operation deadlines, background preparation and abandoned-worker recovery, source-unavailable errors, final-attempt recovery button behavior, request-wide web deadline, and exact owned-process/symlink guards. The final reviewer inspected the complete M10 change and actual evidence, including the last UI fix; it did not invent independent test executions. Superseded failures and earlier reports remain preserved.

M10 delivers a revisioned Postgres outbox, local Neo4j projection, three bounded graph queries, immutable saved query history and a separate source-backed relationship panel. Unsupported/proposed relationships remain excluded. Same resource, no edge, meta membership and even documented relationships never authorize summing participants or asserting independence. Real research proposals remain unresolved; positive graph scenarios are clearly synthetic. No human attestation, model/provider charge, M11 code, export, deployment or publication was added in M09/M10.

Limitations: native M09/M10 visual, keyboard, narrow-screen and hydration checks remain untested because the UI tool is unavailable. Existing13 LangSmith warnings remain. Application time budgets are cooperative rather than hard runtime preemption; helper lifecycle subprocesses have no internal total timeout. Local graph heap/page-cache caps are not total memory/disk quotas. The source-grounded M08 result is a narrowly supported quotation, not a complete answer to the original variant-specific question or expert scientific approval.

The app is running at `http://127.0.0.1:3000`; API8000, project PostgreSQL55432 and Neo4j17687/17474 are running. The ingestion worker remains stopped; viewing saved evidence and preparing graph projections do not need it. Open the saved draft via README, inspect its exact citation, then the separate illustrative relationship scenarios and saved count basis. Startup/lifecycle instructions are in README. Private state and review ledgers are retained for resumption; no branch/workspace deletion, merge or push. The local `codex/through-m10` branch is preserved.

**M00/M06 re-verification and M07–M10 are agent-verified, not human-approved. No learner-understanding confirmation is fabricated. M11 has not started; this batch stops here.**

## Expanded autonomous authorization — through M14, November 3, 2026

The user instructed: “go ahead with the other milestones without my permission- complete the project until M14- review your work every time a milestone finishes”. This explicitly replaces the previous stop-before-M11 boundary and individual approval/understanding pauses for M11–M14. Work proceeds sequentially, with tests, required live checks, manual/UI checks where tools allow, independent review and fixes before each next milestone. Mark results agent-verified, not human-approved. Stop after M14; M15–M16 remain outside this batch, so “complete” here means through the requested milestone, not the enriched-release scope.

Existing fixed stack, private credentials, USD0.25/run and USD5/day variable admission, provenance/citation/count safeguards and synthetic labeling remain binding. No external deployment/publication, stack replacement or deferred features are authorized. M13's local evaluation report is a repository deliverable; any missed release gate must withhold the release honestly. No human scientific review or fresh-user walkthrough is fabricated. Ask only for a genuine credential, permission, consequential scope or budget blocker; continue independent work where possible.

Initial inspection: clean repository at bcc9941 on codex/through-m10, with documented M10 backend838/web210/typecheck/build/live-Neo4j checks and independent reviews. Local PostgreSQL/API/web/Neo4j are present. No M11–M14 implementation files or plans exist. Preserve the project checkout/private assets per D14; use a new local continuation branch, without rebuilding completed work.

M11 preflight: independent baseline audit confirms actual saved M08 draft, M09 registry and M10 graph HTTP200/readiness. Official LangGraph/checkpointer package metadata checked; runtime compatibility still pending. Native Chrome now works: reloaded M10 UI, selected saved multiple-analysis assessment/history, inspected7nodes/6directedrelationships with explicit historical/unknown-participant labels, and opened its correctly labeled synthetic exact-source drawer. These are new November3 baseline observations, not retroactive completion of all previous visual/narrow checks.
### M11 implementation continuation — account limit, not milestone completion

On November 3 the user reiterated “keep working.” The backend, web, and independent-checker subagents then stopped with the account usage-limit error (tool-reported retry time: November 4, 2026, 10:32 AM). Their partial files remain in the shared checkout. Root continued implementation locally. No M11 completion, independent final review, live recovery, or human approval is claimed. M12–M14 have not started.

Verified foundations so far: exact pinned LangGraph dependencies installed; actual PostgreSQL saver setup and cross-connection persistence; real StateGraph parallel branch/join test; isolated PostgreSQL admission/registry pin/envelope and response-journal tests; generator transport separated from replayable parsing while retaining the existing public adapter. The focused backend command in `.local/m11-foundations.log` passed **183 tests** with the existing 13 LangSmith deprecation warnings. This includes synthetic independent acceptance-checker cases, not a live end-to-end review. An initial checker run had 143 passes and one exception-type mismatch for non-finite JSON; that mismatch was corrected and the combined suite passed. Generator-only checks passed 27 tests. Raw responses can be saved before parsing, with no transport retry.

Web foundations: strict run types/validators and a fixed-route bounded JSON/SSE proxy. The targeted run contract/proxy tests passed **8 tests** (`.local/m11-web-proxy-green-attempt1.log`). No new Question/Evidence run UI or API routes are mounted yet. Root corrected the independent checker’s synthetic draft URL to the existing `/api/v1/evidence-drafts/{id}` endpoint and its fixture filters to the actual M06 fields; this was a fixture-contract correction, not a weakened guard.

Remaining M11 work: complete worker ownership/fencing, deadline/recovery/cancel semantics, shared-budget transfers, canonical staged retrieval/context/evidence adapters, owned-draft migration/pinning, graph sidecar, safe traces, HTTP/SSE routes, user-facing controller and run workspace; complete negative/regression checks and full suites; actual worker termination/resume and cancellation, actual configured generation/support and cloud trace readback, native desktop/narrow/keyboard verification; separate review and fixes. Foundations remain unmounted to avoid presenting an incomplete review as usable. Resume from these files and the task ledger; do not repeat paid acceptance automatically or advance to M12.

M11 foundation checkpoint (November4): full backend suite **1,019 passed**, 13 existing LangSmith deprecation warnings, in124.89s (`.local/m11-foundation-backend-full.log`); full web suite **219 passed** (`.local/m11-foundation-web-full.log`); `npm run typecheck` and `npm run build` passed (`.local/m11-foundation-{typecheck,build}.log`); `git diff --check` passed. These checks verify the current unmounted foundations and M00–M10 regressions, not M11 completion. Separate root self-review found and fixed the cancelled-admission status bug, web deadline/terminal/uncertainty validation gaps, missing graph snapshot proof, and a connection-context-manager integration error in the new lifecycle module. Independent final review remains unavailable after the agent usage-limit errors. No M11 paid provider call or live process kill has occurred.

November4 continuation: agent execution became available again; backend/web work resumed and a fresh independent review inspected immutable foundation commit`3660b10` against`cd4ac43`. Its six material findings and reproduction recipes are preserved in `.superpowers/sdd/2026-11-03-m11/foundation-review.md`: interrupted cancellation and queued/interrupted expiry could strand slots/envelopes; successful finish did not enforce deadline/unknown submission; graph wrapper completeness could hide stale/truncated/omitted results; recovery audit did not reconcile call counts/costs; skipped stages could bypass generation prerequisites. Backend reports RED/GREEN fixes for the lifecycle cases, including actual advisory-lock ownership and source-revocation checks. Web graph-state fixes remain in progress. Root reproduced and fixed the two acceptance-checker findings; **152 checker tests passed** (`.local/m11-checker-binding-green.log`), including a corrected distinction between a saved stage-artifact ID and its canonical fused search ID. These corrections have not yet received the final integrated milestone review.

### M11 review and integration checkpoint — November 4

M11 remains the first incomplete milestone. The staged backend now connects canonical retrieval/context, owned drafts, evidence verification, graph checks, durable stage events and the recovery worker CLI. API/SSE/trace wiring and proactive source-removal cleanup remain under implementation; final backend integration review is pending. A backend development suite reported 1,123 passing tests in its log, but its shell wrapper then failed on a reserved zsh variable. A final standalone full-suite command with an observed successful exit is still required.

Independent web review found an ambiguous-retry persistence bug, evidence publication after a later source-withdrawal check, and overly strict graph coverage handling. These were reproduced and fixed; fresh web validation passed **252 tests**, TypeScript and production build (`.local/m11-web-review-final-*.log`). A focused rereview then found another admission sequence to fix: an earlier rejected request must not bypass a different unconfirmed request after reload. Native checks and actual mounted HTTP checks remain pending; serializer and synthetic HTTP parity are not live acceptance.

Independent harness review found seven material verification gaps, retained in `.superpowers/sdd/2026-11-03-m11/harness-review.md`: forbidden resume/cancel JSON bodies, erased uncertain-cost holds, untyped trace metadata, unchecked checkpoint start content, body/deadline bounds applied after buffering, continued generation after termination skips, and incomplete final SSE replay acceptance. Harness fixes are in progress before any paid execution. Root reproduced the skip and cost false passes, added state-specific cost holds and terminating-branch rules, and strengthened independent graph-wrapper checks. Latest pure checker suite: **178 passed**, 13 existing warnings (`.local/m11-checker-graph-green.log`). Ordinary graph failure may retain exact proven saved partial results labeled unavailable; source withdrawal cannot retain scientific payloads. Mixed graph states use conservative precedence, and no executable root is not assessable.

No M11 live provider call, cloud trace readback, worker process kill, or new native UI acceptance has run. Old M10 services remain running until controlled handoff. M12–M14 have not started. All claims above are development evidence, not M11 completion or human approval.

Further November4 review: the remaining web admission guard and mixed stale/truncated graph aggregation fixes passed **253 web tests**, TypeScript/build, and a fresh independent rereview (`web-rereview.md`; `.local/m11-web-w4-final-*.log`). Harness review is also closed after a further terminal received-but-unsettled accounting correction: **295 pure checks** (183 independent checker +112 harness) passed in `.local/m11-checker-terminal-hold-green.log`, independently rereviewed in `harness-rereview.md`. These include actual installed HTTPX transport doubles, not live socket/provider evidence.

Backend adapters were independently reviewed and fixed for abandoned pre-send context ownership, lexical retrieval's10-second cap, and graph timeout retention of saved sidecars. Their rereview found no remaining material adapter/evidence runtime defect; two negative-path verification gaps still need explicit tests (expired lexical publication and failure after draft/revision writes). The run router is now mounted in source;71 existing application-route regressions passed. The running server has not yet been restarted. A separate backend integration review identified a terminal SSE interleaving race and missing aggregate local5-second stage limits; fixes/review/full-suite evidence remain pending.

Root completed the sanitized terminal trace projection with actual stage/provider intervals, stable trace IDs, typed metadata, empty I/O, source-text suppression, and independent structural-checker parity. The initial26 checks included PostgreSQL with a client double. Independent trace review then required transport hardening. New focused evidence: **32 pure checks passed** (`.local/m11-trace-transport-final.log`) covering the installed SDK wire, fixed upload origin, refused redirects/environment proxies, bounded response streaming, total in-flight delivery deadline, and safe telemetry failure. The hardened transport is under independent rereview; actual private LangSmith readback remains mandatory and unrun. No scientific provider call or worker-kill acceptance has been performed in M11.

### M11 runtime handoff and live preflight — November 4

The final standalone backend suite passed **1,313 tests**,13 existing warnings,219.66s, exit0 (`.local/m11-backend-final2.log`). The earlier final-suite attempt was deliberately interrupted to fix an SSE rotation edge and is preserved separately. Backend rereview closed the SSE/local-deadline findings, including connection-time allowance, lexical expiry without a success marker, and rollback after revision/draft writes. The hardened trace projection passed34 pure checks and independent rereview; its PostgreSQL sentinel check is included in the full suite. A supplementary actual PostgreSQL/provider-double fuse-checkpoint check passed1test after the independent reader learned the exact empty LangGraph join bookkeeping set. This is real checkpoint compatibility, not a paid generation or process-kill result.

API and production web servers were restarted with the updated source/build. Actual loopback HTTP checks passed for all four pages, database readiness, new-route error boundaries, the saved M08 supported citation, original M09 history, and the saved seven-node/six-edge M10 graph with unknown independence/participant totals. Evidence: `.local/m11-runtime-http.json`. No new review was admitted by these probes. Budget preflight at14:59UTC found USD0 used/held today and0active reviews under the unchanged USD0.25/run and USD5/day caps.

Native UI retry after restart remains unavailable: Chrome and Safari return `cgWindowNotFound`, browser inventory is empty, and Chrome/in-app tab creation reports unavailable. M11 desktop/narrow/keyboard/hydration checks are therefore untested, not passed; the user's “where tools allow” condition applies. Earlier M10 native observations are not reused as M11 evidence.

Read-only cloud preflight intentionally used an existing M08 trace before any fresh paid M11 run. The first REST collection failed because LangSmith permits100records per page, whereas the adapter sent101; the failed report is preserved in `.local/m11-readback-schema-check.json`. A bounded direct query with100returned HTTP200 and6records, including explicitly selected serialized content. Raw REST also exposes additional service fields and timezone-naive service timestamps that the installed SDK normalizes. The independent reader is being corrected with explicit closed types/empty-content rules, per-page100/total101 bounds, and the SDK's documented-in-code UTC interpretation; no scientific timestamps or privacy checks are relaxed. Raw responses remain private. Fresh M11 process-kill/resume, generation, complete private trace-tree acceptance and final milestone review have not yet run. M12 has not begun.

### M11 actual interruption and saved-run acceptance — November 4

Actual source run `d7a442ab-8b64-4b91-ba93-fa5df6f4636f` reached the durable fuse checkpoint, had its owned worker process killed, recovered as interrupted, and resumed explicitly under the same run and original deadline. Retrieval IDs/results and durable call history survived. It completed with supported evidence, three actual generation calls, no repair, USD0.006105 new estimated cost, USD0.00200046 attributed reused cost, zero reserved or uncertain cost. The source run's private trace was submitted; complete cloud readback is still pending.

The live acceptance runner failed after completion on its strict UTC timestamp parser, preserved in `.local/m11-live-20261104.json` and its log. Read-only database diagnosis confirmed session timezone America/New_York: the new owned draft was created at10:05:03.091724-05:00, after its run at10:04:58.441712-05:00. The helper had stringified the database timezone rather than normalizing to UTC. The checker remains strict; a projection fix and regression are in progress. No repeated paid generation is needed. Continue source verification read-only against this saved run, preserve the failed report, then execute only the two still-prepared cancellation/empty cases with their original durable keys. M11 remains incomplete; M12–M14 have not started.

The corrected independent cloud REST collector passed schema-only readback on the old M08 trace (six records, serialized content selected and checked), saved in `.local/m11-readback-schema-check-v2.json`. This is transport/schema evidence, not acceptance of the new M11 trace. Latest affected helper/checker suite passed372 tests; independent readback rereview closed the actual-API parity findings.

Final whole-M11 review found two web integration defects before the cancellation gate: post-commit5xx admission errors were treated as definitive rejection, and a first queued cancellation's202/terminal acknowledgement was rejected by the proxy. Both were reproduced and fixed. Fresh web256 tests, typecheck and production build passed (`.local/m11-web-whole-review-final-*.log`); the production web was restarted. The graph usage label now accurately says saved graph results. Independent rereview closed these findings. A narrow completion/cancellation race may still show an ambiguous acknowledgement resolved by authoritative reload; it does not repeat work.

The saved source check then exposed a helper-only contract mismatch: public context candidates omit metadata revision IDs. The independent checker now requires a separate closed projection of the run's frozen corpus members, obtained by workspace/run-scoped SQL and bound to the original hybrid/dense snapshot. It does not infer identity from the citation being checked. Eleven new regressions first failed; the checker now passes194tests. Actual read-only source verification then passed one supported claim, exact citation/version/metadata/source offsets, overlap bindings and all34terminal events (`.local/m11-source-readonly-diagnostic-v2.json`); the earlier failed diagnostic is retained.

Actual new M11 private trace readback returned21records and exact expected IDs, with no forbidden content detected before schema validation. Its first verification failed on service-injected numeric `ls_run_depth`, absent from upload metadata. The reader is being updated to require a closed integer equal to each record's actual ancestry depth; raw pages and the failed diagnostic remain private. Cloud readback is not yet marked passed. No extra scientific generation has run. The narrow continuation helper and frozen-source reader currently pass405affected tests and are under independent review. M11 remains incomplete; M12 has not started.

## M11 agent-verified — continue automatically to M12

The controlled continuation passed with exit0 (`.local/m11-continuation-20261104.json` and log). It preserved the original failed report's exact bytes/SHA256 and performed only readback on the completed source run. Exact citation/source/version/metadata checks passed for one supported claim;34complete events and21exact private trace nodes passed, including empty I/O, absent sensitive/source sentinels, no shared trace token and overlapping retrieval intervals. The trace reader requires the observed service depth to be a strict integer equal to actual ancestry. The source result and three charged generation calls were not repeated.

The two original prepared tail keys were used once. Run `a7a4179a-1ddd-4161-98eb-85bfce468adb` cancelled while queued; a subsequent targeted worker started no downstream calls and left no reservation. Run `54468392-ef8c-4c5a-aeec-7db6e305fabf` used the impossible-year filter and completed insufficient with zero embedding, rerank, generation and graph calls. New source-generation cost remains USD0.006105 estimated, with no uncertainty/hold; reused USD0.00200046 is attributed separately. Costs remain partial estimates.

Final evidence: backend1313passed/13existingwarnings, actual PostgreSQL saver compatibility1passed; final web256passed/typecheck/production build; affected helper/checker417passed and pure trace34passed. A mistaken intermediate selection also ran one isolated random-workspace PostgreSQL/client-double test (452mixed checks); its teardown passed, no paid/cloud calls occurred, and the correct pure selections were rerun separately. Counts are not additive unique-test totals. Final `git diff --check` passed.

Independent whole-M11 review inspected the actual saved proofs and closed with no material outstanding code/live finding. Focused backend, web, harness, trace and continuation reviews and their superseded failures remain in the private ledger. [Sanitized verification](m11-verification.json) records evidence, fixes and limitations. Native visual, keyboard, narrow-screen and hydration checks remain untested because browser inventory is empty and native Chrome returns cgWindowNotFound; no pass is invented. The rare completion/cancellation acknowledgement race safely requires authoritative reload; source publication's true simultaneous withdrawal race was not directly exercised, though deterministic revocation/rollback tests and lock-order review passed.

The local app is at http://127.0.0.1:3000; API8000, PostgreSQL55432 and Neo4j17687/17474 remain running. Production web was restarted after the final fixes and all four pages returned200. Continuous review and ingestion workers are stopped for controlled testing. README explains their separate startup commands and links the saved run; docs/m11-walkthrough.md explains durable workflows versus evidence relationships. M11 is agent-verified, not human-approved. Under the expanded user authorization, proceed sequentially to M12 now; M15 remains excluded.

### M12 started — versioned briefs and local export

M11 committed locally as970166a. Read PRD3.5/8/12.2/M12 and inspected the existing illustrative Brief, canonical evidence validation, original count scope and source-removal transaction hooks. The M12 design and sequential task plan are saved under docs/superpowers. Independent design review confirmed a conservative no-new-provider recheck can meet M12: only exact originally supported claim wording retains semantic support, and every revision reruns source/count checks. Arbitrary new wording or user notes remain unresolved drafts until supported through a new source review. This limitation is visible in the UI/export, not silently called a fresh semantic check.

The design requires immutable revisions/checks/reviews, server citations and all eight sections, original count scope plus separately computed cited-document/evidence counts, bounded local Markdown/JSON exports, proactive source-content purge, and publication locks over the complete source dependency set. Human review is explicit local attestation; agents will not submit one on real research. No new provider call, external publication, enrichment or dependency is planned. Backend response contracts and actual service fixtures are established before frontend implementation to prevent invented wire-shape parity. M12 implementation/tests/live acceptance remain pending; M13 has not started.

M12 contract handoff: closed inputs/views and manifest models are defined in services/api/app/briefs/contracts.py;19initial contract checks passed. Backend implementation now owns the database test window; frontend and independent acceptance helpers work against that shared schema. Initial helper transport/journal safeguards pass23pure tests, not live evidence. Actual service-produced fixtures and integrated checks remain pending. The independent design review also caught unchecked model notes in original draft/claim/evidence limitations and conflict/question prose: `UNVERIFIED_RUN_CONTEXT` blocks verified export rather than silently treating those strings as facts. Citation rationale is excluded from the verified manifest. The accepted policy and paired Markdown/JSON hash rules are recorded in D21 and the design addendum.

M12 core development evidence:28backend checks passed against real local PostgreSQL and canonical M11 services with provider doubles, followed by one service-fixture generation check. Shared responses and authoritative source facts are explicitly synthetic/not live and contain no human attestation; frontend and independent checker now use those actual service shapes. The independent helper has42pure safeguard checks, including bounded immutable-artifact reads and independent SHA256. Root review identified exact verification/review replay identities and a current-revision read race; fixes/regressions are in progress. Routes, complete adversarial checks, full integration/review and actual export acceptance remain pending. No M12 live/provider action or M13 work has begun.

M12 independent backend review found three material issues before live acceptance: valid original context could overflow the section paragraph cap; a registry assertion can depend on its originating draft's complete corpus, including a non-cited source missing from the initial purge/lock closure; and request-body receive time was unbounded before the service deadline began. The author reproduced these and is implementing lossless bounded context grouping, complete canonical origin-corpus dependency tracking and an aggregate body deadline. These remain verification/review gates, not accepted limitations. The current web implementation passed273tests/typecheck/build and is adding inner-manifest checks before its final run.

Root reproduced an independent-checker false pass with18checksum-valid attacks adding scientific prose outside the eight sections or replacing a fixed policy warning. Closed preamble/footer and exact conditional warning checks now pass114pure helper/checker tests (`.local/m12-proof-extra-prose-green-attempt.log`), with the18failed regressions retained separately. The helper has resumed scoped SQL source collection and live orchestration; no actual M12 HTTP/export/provider action has run. Backend retains exclusive database test ownership.

M12 review continuation: the independent backend rereview closed the context-packing, originating-corpus dependency and request-body deadline findings. The author's first full-suite process ended without a completion summary when its agent session ended; `.local/m12-backend-final.log` is interrupted evidence, not a pass. Root now owns the full suite and database window in session84011, logging to `.local/m12-backend-final2.log`. No live M12 operation has been performed.

The independent web review found that an ambiguous create/edit followed by source withdrawal could leave an unrecoverable pending key, and dependent export/inspection requests could restart the browser deadline. The authors are implementing a shared40-second operation deadline and an explicit atomic resolve-or-retire endpoint: confirm the original committed operation with opaque IDs, or durably retire its key so a late original request cannot create a duplicate. Resolution retains no scientific prose and never submits a replacement operation automatically. These fixes remain pending verification and rereview.

Independent helper review found missing request/response bindings and a FIFO that could block before the regular-file check. Root reproduced15 request-binding failures and one bounded FIFO failure, then fixed exact submitted content, operation scope, export mode/format/revision binding, and nonblocking descriptor admission. Both helper files now pass184pure tests with13existing warnings, exit0 (`.local/m12-helper-review-green.log`). The earlier168-test helper result predates these fixes. Actual SQL/HTTP parity, export acceptance and final UI checks remain pending; no human attestation or M13 work is claimed.

M12 final integration checkpoint: the baseline full backend suite completed with1,688passes,13existing warnings and exit0 in516.49seconds. Atomic recovery then passed46pure contract tests and12focused PostgreSQL tests in77.73seconds, with actual service-produced committed/retired receipts. The final web review additionally caught unsaved edits being lost by navigation after create/recovery; automatic navigation now waits for clean input. All three web findings and both helper findings are closed. Final web checks pass287tests, typecheck, build and diff (`.local/m12-web-review-navigation-final-*`). The184helper checks also passed again against the regenerated fixture.

Root restarted API in session50330 and production web in76119; all four pages and `/api/ready` returned200 (`.local/m12-runtime-check.json`). Read-only actual M12 source preflight passed: current HTTP and scoped SQL source pins, original artifact hashes, and identical before/after M11 audit/checkpoint/usage (`.local/m12-source-preflight-20261104.json`). No brief write, new scientific call or real human attestation occurred. Native inventory again has no browser binding; Chrome reports `cgWindowNotFound`, so visual/keyboard/narrow-screen/hydration/download checks remain untested. Final integrated backend suite is root-owned in session14674, `.local/m12-backend-integrated-final.log`; actual create/edit/export acceptance and whole-milestone completion remain pending. M13 has not started.

## M12 agent-verified — continue automatically to M13

The final integrated backend suite completed with **1,723passes**,13existing upstream warnings and exit0 in607.87seconds (`.local/m12-backend-integrated-final.log`). Final web checks passed **287tests**, typecheck and production build (`.local/m12-web-review-navigation-final-*`). Focused recovery/helper results are subsets or earlier evidence, not extra unique-test counts. All material backend, frontend and independent-helper findings are fixed and independently rereviewed. The whole-milestone reviewer checked every acceptance criterion and the stable actual evidence; no material finding remains.

Actual local M12 acceptance completed13journaled operations with exit0 (`.local/m12-live-20261104.json`). Brief `ed89fa35-c92b-4b01-9a59-3aa81f8da76b` has verified original revision1, explicitly labeled synthetic unsupported revision2 with failed verification and rejected verified export, and restored exact original revision3 with a new passing check. Current revision is `33571707-d9a0-4e9a-b44c-c0ab2a2b72bd`. Six actual Markdown/JSON exports were independently checked against original citations, source/version/metadata/span/chunk/artifact hashes, configuration and count scope. Revision1 and its exports remained immutable. Three original scientific journal entries,11stage results, checkpoint, source facts and usage remained identical: **zero new scientific calls** and no real human attestation.

The actual recovery route returned exact committed identity receipts for create/edit/verify/export using their original keys; no retirement or replacement was submitted (`.local/m12-resolution-live-20261104.json`). Source-withdrawal purge, removed originating-corpus members, unsupported independence/counts, illustrative rejection, concurrency, rollback and retirement/late-arrival fencing passed isolated PostgreSQL checks. Native UI remains unavailable and explicitly untested; HTTP and controller results do not substitute for visual/keyboard/hydration/download checks. Reverification conservatively accepts exact originally supported wording; new text or notes remain unresolved. Independent-study and participant totals remain unassessed.

Sanitized evidence is in `docs/m12-verification.json`; opening and checking instructions are in README and `docs/m12-walkthrough.md`. The API and final production web remain at8000/3000; local PostgreSQL/Neo4j remain running, continuous workers stopped. M12 is agent-verified, not human-approved. Continue automatically to M13 under the through-M14 authorization; M15 remains excluded.

### M13 started — frozen evaluation and honest release gates

M12 committed locally as8e3f7a8 with a clean checkout. Read PRD13/M13, the M00 evaluation plan and prior boundary/rerank evidence. Two independent read-only audits are inspecting corpus/gold-span feasibility and evaluator/provider/budget integration before implementation. Existing ten seed questions are development material, not held-out questions. No benchmark or new provider/index/run operation has begun.

The M00 plan requires human-reviewed source judgments, and none have been supplied. Any agent-curated, independently agent-reviewed labels and resulting metrics must be explicitly provisional diagnostics. Human gold-label, citation-support/usefulness and fresh-user gates remain unperformed; release will be withheld rather than inferred from agent tests. This preserves the PRD's existing release rule, which permits M13 completion with release explicitly withheld. Existing later parsed versions and an indexing snapshot must not silently replace the only ready original46-chunk snapshot, or cause an unrelated queued job to be processed. Freeze exact scope/configuration/split before comparisons and retain all failures.

M13 implementation checkpoint: the independently reviewed design and plan are committed as faab5bd. Targeted dense/hybrid snapshot processors share the existing locked processing pipelines and leave unrelated queued work unchanged;20new checks and359affected checks passed with observed exits, and independent review found no material issue. The source-first benchmark is serialized but not yet frozen:30questions,29question-specific judgments drawn from23distinct clauses,85source-span hashes,22positive/partial cases and8without positive answer gold. Root independently verified the original and parsed artifact hashes, exact source slices, all30question mappings and unchanged original10development seeds. Both chunking arms pin the same source/parser version and metadata. All labels remain provisional and human review pending.

The pure evaluator and bounded live runner remain under implementation/review. Named synthetic contradiction and table-versus-prose fixtures use canonical ingestion, retrieval, workflow and brief paths with provider doubles; their focused checks pass, with affected regressions pending. No actual M13 provider/index/search/generation operation or measured ranking has occurred. The declared execution is60retrieval/context cases and32baseline workflow runs (all30questions plus one extra development observation each for D11/D13), with a2USD incremental stop inside the existing0.25USD/run and5USD/day caps. Each real graph-subset comparison must bind its own question/run/context/assessment; synthetic graph diagnostics remain separate.


M13 benchmark frozen before measurements: `evals/freeze.v1.json` SHA256 `7eee82f8ae70a3d8409c7974249ddfb726e0afac53a33af560443cceadc6d2a3`. The independent core/dataset reviewer verified all85source spans,29judgments, original10seed texts and actual configuration hashes;300brute-force synthetic metric comparisons agreed. Review found a FIFO/symlink read hazard and missing selected-context ranking/document-limit checks. Root reproduced the failures, fixed bounded descriptor admission and ordered selection/max2per-document validation, and the reviewer independently passed61evaluator tests. The seven reviewed dataset file hashes are bound in the freeze; human review remains pending. No actual M13 measurement has begun. Runner receipt-binding and independent review are separate remaining gates.

M13 runner review is closed after fixes to partial-failure accounting, exact frozen request/receipt bindings and continuation budget checks. Known costs remain visible when later stages fail; missing accounting is explicitly a lower bound. Independent final checks passed112pure tests (61core plus51runner), with13existing warnings. Actual read-only wire checks matched85source spans,46baseline chunks and an existing M11 development search/context against canonical storage. A timestamp serialization mismatch was fixed by comparing equivalent timezone-aware instants only for `created_at`; all other frozen fields remain exact. This historical compatibility check made zero new provider calls and is not a new benchmark observation.

The named synthetic conflict fixtures passed115affected checks and independent review. Web checks passed287tests, typecheck and production build; all five pages and readiness returned200. Native Chrome and Safari access both fail with `cgWindowNotFound`, so visual/keyboard/hydration/download checks and a fresh-user walkthrough remain untested. Root's first full backend run is still in progress and includes a failure under investigation; it is not recorded as passed. Live preparation/evaluation and the final integrated milestone gate remain pending.


The final M13 backend suite completed with **1,857 passes**,13existing warnings and exit0 in598.78seconds (`.local/m13-backend-final.log`). The first live preparation then stopped on a runner/proxy request-shape mismatch: the chunk endpoint accepts only size/overlap inputs, while the helper sent the full canonical configuration. Its original journal remains unchanged with a submitted intent and no saved HTTP response. Read-only inspection found no300/50chunk set, unchanged budget and unchanged unrelated indexing state; no paid operation had begun. A separate reproduction through the actual web handler rejected that exact body before upstream fetch. This does not invent the missing historical HTTP status.

The helper now sends the two accepted inputs and still verifies all eight returned configuration fields and their hash before paid indexing. HTTP failures retain bounded diagnostics without converting uncertain intents into successes or retrying them. Independent review closed after115affected pure tests and checks of the other mutation request formats. Root will preserve the failed report and bind the handler/state proofs in a separate manual resolution artifact before an explicit corrected preparation attempt. Frozen questions/configurations are unchanged, and no measured retrieval or generation observation has occurred. M13 remains in progress; release is withheld.


Corrected live preparation passed with five confirmed operations in a new attempt journal; the original failed journal remains unchanged and is linked by a separate, reviewed manual resolution record. The alternative has65chunks versus46in the baseline, both from the same original source/parser/metadata. Its65embedding inputs reused verified cached vectors, so recorded embedding spending did not increase; unpriced Pinecone components remain unknown. The unrelated indexing checkpoint is unchanged. The60retrieval/context comparisons are now running against the unchanged freeze, with generation and graph evaluation still pending.


All60retrieval/context cases completed and passed source/scope/accounting validation. Generation stopped while recording H08 after29other results. The actual H08 workflow correctly rejected a support response containing a changed citation UUID; no claims were published, three calls were settled and no charge is uncertain. Its failed held-out observation will be retained without a model rerun. The recorder's existing checkpoint reader did not recognize the failed-node error marker, so a narrow M13 bookkeeping fix is under independent review. H09/H10 have not yet run. The independent semantic review also identified eleven answer-completeness failures among the29recorded cases, with no unsafe endorsed conclusion observed. These quality failures remain in the report; they are not replaced with successful cases.


The H08 recorder correction passed root’s fresh read-only runtime capture (10 stages, three settled calls, zero mutations), independent review and 566 affected pure checks. Confirmed continuation completed with exit 0: all 32 observations are recorded, H08 remains failed, and only H09/H10 were newly executed. All 32 answers were independently reviewed: 20 expected-behavior passes, 11 completeness failures and H08’s execution failure. All eight no-gold questions abstained or explicitly narrowed scope. The 33 checked citation locations include unresolved proposals; they are not 33 human-supported claims.

The graph phase then stopped before any POST because historical graph result IDs were mistaken for assessment IDs. Root verified the correct assessment/result/template/root bindings read-only against all four existing ready synthetic fixtures. Independent review also found graph summaries were not bound during offline replay. Both recorder fixes are in progress; scientific configuration and frozen data remain unchanged. No graph pass or M13 completion is claimed.


M13 final execution is complete: root graph continuation exited 0 with all three own-question comparisons and four fresh synthetic Neo4j queries, bringing the journal to 193 confirmed operations. The exact historical fixture result, assessment, template and root IDs are now separately pinned. Offline replay binds graph receipts, source assertions and count safeguards; altered counts, substituted relationships and incomplete completion claims are rejected. Root and independent reviewer each passed the final 611 affected pure tests. The earlier 1,857-test full backend result covers unchanged production, scientific evaluator and adversarial code; it predates the later recorder-only fixes and is not mislabeled as testing their final bytes. Web 287 tests, typecheck and build remain passing with no web changes.

A separate private reviewed copy preserves raw results and operation receipts and applies only independently reviewed semantic checks to their exact case/run/raw/freeze/preparation identities. Its deterministic replay matches the sanitized committed scores. Source artifacts, frozen evaluator/configurations and the unrelated indexing state remain unchanged. Known new evaluation cost is USD 0.29015248, zero uncertain reservation; unpriced Pinecone dollar components remain unknown. The final public report and whole-milestone acceptance review are being closed before M14 begins.


## M13 agent-verified — continue automatically to M14

Independent whole-milestone review is closed with no unresolved material code/evidence findings. Final reports retain all required observations and limitations: 60 retrieval cases, 32 workflows including H08 failed, 11 incomplete answers, three real comparisons with unassessed independence and four explicitly synthetic graph diagnostics. Deterministic replay, exact source/filter/citation bindings and unchanged frozen configurations passed. Final affected checks passed 611 tests under both root and independent review; the dated full 1,857-test baseline and 287 web/type/build checks are separately scoped in `docs/m13-verification.json`.

The paper-MVP release is explicitly withheld under PRD M13 acceptance. Baseline provisional reranked recall is 1.0; alternative 0.8484848 misses the unchanged 0.85 target. Human labels/support/faithfulness/usefulness and a fresh-user walkthrough remain unperformed. Native UI remains unavailable and untested. These quality and release limitations are not marked as passing. Agent verification is not human approval.

Sanitized scores/provenance are in `evals/results/`, interpretation in `docs/evaluation-report.md`, and offline replay/opening prerequisites in README. The existing configured app remains local at ports 3000/8000; continuous workers remain stopped. Under the user's through-M14 authorization, begin M14 after this local commit and stop before M15. No deployment or external publication occurred.


### M14 started — official contract and bounded operator diagnostic

M13 committed as `ad9ce3e`, then the independently reviewed M14 design/plan and actual discovered contract were committed as `9634437`. Official documentation and a root-owned read-only handshake confirm the HTTPS data MCP endpoint, protocol 2025-06-18 and five tools. Only three reviewed tools are allowed by the adapter. Server software version 2026.7.1 is distinct from supplied data-release fields. Discovery resolved HSD17B13 to ENSG00000170509 and returned phenotype EFO_1001248 labeled “non-alcoholic fatty liver”; the diagnostic explicitly uses that narrower scope without changing the app's broader disease default. The first bounded discovery page returned ten of 232 provider evidence records and a cursor. These are database records, not independent studies or an exhaustive literature search.

The M14 implementation uses existing Python/httpx in a local operator command, with six tool calls, two ten-row pages, strict schemas/templates and private response/provenance artifacts. No API/UI/workflow/DB changes, new model calls or M15 enrichment are included. A standalone local audit is used; no M14 cloud trace or read-back is claimed. Discovery is preparation; final acceptance still requires the implemented adapter's actual smoke, replay, field inspection, deterministic error tests and independent review.


### Chat handoff requested

The user requested continuation in another chat on November 4. M13 is complete; M14 remains in progress. Three implementation/review subagents hit an account usage limit before the final timeout/finalization correction and final review. No final implemented-adapter live acceptance has run. Exact current state, unfinished code boundaries, observed tests and next commands are saved in `docs/M14-handoff.md`. Work stopped here without marking M14 complete or starting M15.

### M14 final implemented-adapter evidence

The resumed timeout/replay corrections have passing regressions and independent pre-live spec/quality review. Timer admission/network/decode is separated from immutable received-receipt persistence and bounded projection. Submitted-but-unsent intent and finalization timeout use local rejection proofs with unchanged network/tool counts. Replay validates exact prior state, counters, JSON request/response types and the local workspace. The earlier wire-error reclassification, directory durability and unsafe saved-status issues are closed. Failed intermediate logs remain retained.

The broad backend checkpoint passed **2,092 tests**, 13 existing LangSmith dependency warnings, exit 0,619.10 seconds (`.local/m14-backend-final.log`). That run began before the final isolated admission/JSON identity corrections; the **188-test current affected suite** passed after them,13 warnings,exit 0,0.73 seconds (`.local/m14-affected-final.log`). It includes all M14 and unchanged workflow contract tests, including rejection of `include_open_targets=true`. These overlapping counts are not additive. No M14 web changes were made; M13's 287 web tests/typecheck/build remain a dated baseline, not a fresh run.

After required checks and review, root confirmed `.local/m14-live-20261104` did not exist and executed the implemented adapter exactly once. The live command exited0, using five tool calls and eight HTTP requests. It selected HSD17B13 `ENSG00000170509` and explicitly selected `EFO_1001248`, source label “non-alcoholic fatty liver.” Two ten-row pages retained twenty of 232 provider evidence records with a remaining cursor, `status=partial`, `complete=false`, and `PAGE_LIMIT`. Protocol 2025-06-18 / server 2026.7.1 matched the pinned contract. Supplied release stayed `{year:"26",month:"09",iteration:null}`. Zero generation calls; provider cost unknown. The saved audit interval was 2026-11-05T03:41:25.980212Z–03:41:27.963325Z, November 4 at 22:41 New York time; this is not a hard process-runtime claim.

Separate CLI replay exited0 without network. Root reparsed `response-07.raw` as SSE and checked the first record's `score=1` at `/result/structuredContent/data/target/evidences/rows/0/score`, matching raw SHA256 `484eec0e3b27bc9de6f1189f6a0ff0dd56943f96d77443156928b562b1499125` and canonical value hash. This is source-defined, not a causality probability. The actual page cap and separately labeled synthetic truncation/error cases remain distinguishable. Private raw files are ignored and owner-only; code hashes and sanitized facts are in `docs/m14-verification.json`.

Read-only local checks found API health/ready 200 and web Question/Evidence/Brief 200, with web-root 307 redirect. No new browser UI was created or native UI acceptance claimed. Continuous ingestion/review workers remain stopped. The unrelated hybrid index row still exactly matches its original M13 hash after all backend/live work (`.local/m14-unrelated-state-final.json`). No API/UI/database schema/workflow behavior, dependency, credential, cloud trace, model call, deployment or publication was added. Final independent saved-evidence acceptance and local commit close the milestone; M15 remains outside the authorization.


## M14 agent-verified — authorized batch complete

Independent final spec, quality and saved-evidence acceptance all passed (`.superpowers/sdd/2026-11-04-m14/resumed-review.md`). The reviewer independently disabled HTTP client construction for replay, matched all four current implementation hashes, decoded and hashed all eight raw exchanges, and checked all 150 field locators/value hashes. Aggregate wire bytes were 206,675, with a maximum response of 176,465 bytes, within the declared caps. All eighteen run files and the run directory have private ownership/modes. No unresolved material finding remains.

The [walkthrough](m14-walkthrough.md), [verification](m14-verification.json), README, decisions and learning log record the actual result and its limits. The historical `M14-handoff.md` is marked superseded so it cannot trigger another live attempt. The implementation and sanitized evidence are committed locally on `codex/through-m14`; private raw artifacts remain in the existing checkout. This completes the authorized through-M14 batch. **Stop here: M15 has not started, answer enrichment remains disabled, and paper/enriched product release remains withheld.** No human scientific approval or learner-understanding confirmation is inferred.


## November 19 authorization and M15 handoff

The user's direct request authorizes the final two milestones and the already approved design. The response “Keep scientific validation pending” explicitly leaves human scientific judgments open. M15 engineering passed the bounded off/on/fault checks, independent raw-receipt/count/export verification and code review. M16 proceeds under that authorization; final acceptance and release are not inferred.

All 2,154 collected backend tests passed across the broad run (2,145 passes and nine deadline failures during host sleep) and an awake rerun of the exact nine affected tests. The absolute 120-second deadline was not relaxed. Web 308 tests, typecheck and build passed. The independent M15 helper passed 13 tests. Safari inspected all four real screens at desktop and 390 × 844, and the resulting field-focus, primary citation-focus and narrow-layout fixes passed native follow-up. Graph/registry remount focus passed focused tests and independent review.

The original 7672a950 source snapshot and M13 benchmark remain intact. M15 real outputs use one paper, actual partial Open Targets coverage (20/232), and unknown independent-study/participant totals. An injected external transport failure preserved paper evidence. The two draft-only Brief outcomes remain recorded alongside the machine-verified enriched Brief. No human attestation was written.

M16 preflight exposed missing managed removal: older internal tombstone tests revoked derived results but did not prove user-facing removal or direct-source withholding. This is being completed as required hardening, with disposable-workspace tests and no deletion of the user's original sources. Clean archive setup already passed without copying private configuration or source artifacts; the final post-hardening runtime walkthrough remains pending.


## November 22 — M16 implementation and final verification

Implementation commits `be193fb` and `fcc1e59` close metadata correction, structured variant/study-type filters, Library year/source-type/population filters, actual current/historical index status, and withdrawal finalization gaps. Corrections preserve immutable source observations and private historical receipts; true withdrawal retains its separate purge behavior. Reimports cannot silently downgrade adverse publication notices. Independent reviews reproduced and closed request-size, uncertain-save, punctuation, stale-response, focus, source-notice and full-snapshot-readiness defects.

The final full backend invocation passed **2,250 tests**, with 13 existing LangSmith deprecation warnings, in 914.74 seconds. The full web suite passed **349 tests**; type checking and production build passed. The `fcc1e59` clean archive installed locked dependencies from local caches, typechecked and built without private configuration or prior artifacts. Its scan covered 524 committed files and 22 browser assets with zero unresolved findings. Earlier interrupted verification logs remain private and are not counted as passing runs.

The isolated live attempt admitted P06 through the actual API, then recorded a retryable `FETCH_FAILED` at acquisition on attempt 1. It published no source version and made no indexing or model call. Separate clients completed TLS but intermittently received no response headers from EuropePMC; one successful diagnostic download matched the known 119,976-byte source. The application request still failed. The fresh two-mode/citation/export/withdrawal acceptance is therefore **blocked, not passed**. The original attempt and its failure evidence remain preserved. Commit `1114263` adds a guarded one-time continuation for this exact pre-provider failure; 18 helper tests and independent review pass, but no continuation has executed. Its fresh archive also installed, typechecked, built and passed the artifact audit; application source files are unchanged from the full test run.

The API and web app were restarted on loopback. All four screens and health/readiness routes returned 200; the original four-document Library and all three saved M15 evidence examples remain readable. Combined Library filters were checked through the real web proxy. Native Safari previously verified removal-dialog cancellation/focus and the six-case review packet; the final metadata/Library controls remain unverified because native and in-app browser control were unavailable. No real source was removed or human attestation recorded.

See [M16 verification](m16-verification.json), [setup](m16-setup.md), [walkthrough](m16-walkthrough.md) and [operations](operations.md) for exact evidence and recovery instructions. The frozen M13 results and human worksheet are unchanged. M16 final acceptance and product release remain pending.

## November 24 — Final Safari verification

The user confirmed Safari was open and visible. Native control became available, resolving the November 22 browser blocker. The unchanged application sources at `fcc1e59` were checked from checkout `437aa84`. Library year, source-type and population filters combined correctly; an invalid year cleared results, showed its constraint and disabled Refresh. The metadata editor enforced a correction reason and the source-check confirmation. Cancel discarded the unsaved reason, reset the form and returned focus to the correction control. The current index status remained distinct from the last indexed version.

Desktop and 390 × 844 Safari screenshots showed readable Library filters and metadata controls, including the narrow form footer and fixed Close control. Question's advanced variant and study-type inputs also fit at that viewport. Keyboard checks covered editor-heading-to-Title focus, source-drawer Tab/Shift-Tab wrap, Escape dismissal and return to the exact source opener. These are agent-operated interface checks, not a fresh-user walkthrough. No metadata correction was saved, source removed, human attestation recorded or review run. Read-only API verification confirmed the inspected source's original metadata revision and latest version remained unchanged. Exact scope is recorded in [M16 verification](m16-verification.json), with private observations in `.local/m16-native-20261124.json`.

A single read-only preflight through the unchanged application acquisition path again returned `FETCH_FAILED`, with no bytes or hash. It did not retry the saved import or make a paid call. The original failure journal and guarded continuation remain untouched; fresh live acceptance is still blocked. Scientific validation stays pending as requested, and release remains withheld.


## November 30 — Reusable papers and plain-language workflow

The user clarified the central problem: a researcher needs to ask repeated questions across saved papers without repeatedly pasting the collection into a chat's limited context. The problem is not that the papers are inherently hard to understand. PRD v1.3 now states that reusable-library purpose and distinguishes one-time-per-version ingestion/indexing from retrieval for each question. The app does not promise error-free answers, exhaustive retrieval or elimination of context degradation.

The Library now leads with “Save papers. Keep asking,” a three-step guide, a plain-language RAG explanation and a real “Ask your papers” link. Question explains reuse and source limits, offers simple example questions and a “Find an answer” action. Paper-only scope remains the default; optional database information and technical processing details are expandable, while spending limits remain visible. Evidence leads with source inspection, keeps uncertain points visible, moves check internals into details and provides “Ask another question.” Prior all-source scope and timestamp fixes were preserved. No backend behavior was changed in this follow-up.

Verification: baseline and final web tests passed 370/370; typecheck and production build passed. Independent code/content review found no material issue. The restarted local web app serves updated Library, Question and Evidence pages with HTTP 200; health returns 200. Read-only access to saved run `3268fb03-8b7f-4050-bdc2-884a994a238e` confirms completed/partial status, four supported claims out of five, five citations and the same ready two-paper snapshot. No new review, import or paid generation was started. The two-minute speaking script was revised to 189 words and its single-page PDF was rendered and visually checked.

Fresh browser visual/interaction verification could not be completed: Safari returned `cgWindowNotFound`, Chrome timed out, and the in-app browser access host was unavailable. The automated and HTTP checks above do not establish desktop or mobile visual acceptance. Scientific validation, fresh-import acceptance and product release remain pending as before. Nothing was committed, pushed or published.

## November 30 — Four-page layout and saved-answer checks

The user supplied the empty HgLab GitHub repository and requested a check of every page before uploading the source for the Week 2 demonstration. Safari access became available. The Question defect was reproduced: a full-width text-input selector also matched radio buttons, squeezing their labels into a vertical strip. Radios now use compact 18-pixel dimensions and are excluded from the full-width rule. Both search-scope options work, and the ready two-paper list fits at desktop and 390 × 844 widths.

The page review also reproduced a saved-answer loading defect when Safari reported the document as hidden. Initial loading and the explicit Reload action returned without reading anything. Both now perform a single read even when hidden; background polling and event streams remain visibility-gated. Source, citation, hash and withdrawal checks are unchanged. Two regression tests failed before the fix and passed afterward.

Native Safari checks covered all four main pages at desktop and 390 × 844 widths: Library guide, search/filter controls and paper rows; Question form and source scope; the saved Evidence answer and its stacked citation cards; and a saved Brief, version selector, status and export controls. Library source inspection opened and closed with focus returned to its opener. Evidence check details expanded without overlapping adjacent content. The exact citation drawer showed highlighted source text and a reachable Close control at both widths. A fresh load of the saved answer in responsive mode succeeded after the loader fix. No new review, import, paid generation, export, source removal or human attestation was performed in this check.

Final verification: **372/372 web tests passed**, strict TypeScript checking and the production build passed, and `git diff --check` passed. An independent review found no material issue in the radio or visibility fixes. The local production server was restarted with the checked build. These checks support recording the existing local demonstration; they do not complete fresh-import acceptance or scientific validation. Repository publication is a source-code submission, not a production service release.
