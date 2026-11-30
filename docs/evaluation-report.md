# M13 paper evaluation

**Agent-verified evaluation; paper-MVP release is withheld.** Same-source preparation, all 60 retrieval/context comparisons, 32 workflow observations and seven graph diagnostics are recorded and replay-verified. The workflows include 31 completed runs and one retained failure. Independent agent review found 11 answer-completeness failures in addition to that execution failure. These are provisional one-paper diagnostics, not human scientific validation or a general improvement claim. Independent final review closed with no unresolved material finding. The [verification record](m13-verification.json), [scores](../evals/results/m13-scores.v1.json) and [sanitized evidence](../evals/results/m13-evidence.v1.json) retain the outcomes and denominators.

## Frozen scope

The benchmark contains 30 questions: 20 development questions and 10 held-out question wordings. The original ten M00 seeds remain unchanged development material. There are 29 question-specific relevance judgments drawn from 23 distinct source intervals: 22 questions have positive or partial relevance labels, and eight have no positive answer gold. All labels are `agent_provisional`, independently agent-reviewed, with human review pending.

The selected corpus is one immutable 2021 publication: Paternostro et al., *Combined effects of PNPLA3, TM6SF2 and HSD17B13 variants on severity of biopsy-proven non-alcoholic fatty liver disease*, [DOI 10.1007/s12072-021-10200-y](https://doi.org/10.1007/s12072-021-10200-y), acquired under recorded [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) terms. This is one publication, not a verified count of independent studies or unique participants.

| Pin | Frozen value |
| --- | --- |
| Benchmark | `hgel-p06-provisional-m13-v1` |
| Freeze SHA256 | `7eee82f8ae70a3d8409c7974249ddfb726e0afac53a33af560443cceadc6d2a3` |
| Document | `2c6dc7b6-6730-45f1-aa73-c37d6bb931b3` |
| Source version | `261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b` |
| Metadata revision | `19fbc50c-dea5-45a5-b27a-efe2420c7bd9` |
| Original parser | `m03-parser-v1.1` |
| Baseline hybrid snapshot | `7672a950-1098-56b0-99e7-0e959b838510` |
| Original artifact SHA256 | `b0681cc25ea9ba5af032801ad0cedd14b96a584624a849508f6095ced39b5b42` |
| Parsed artifact SHA256 | `edab8703962b0f286f1e4340e3040c9bf5f8fe12dac154d46a775362690df519` |

[The freeze](../evals/freeze.v1.json) binds the exact seven dataset and configuration files before measurements. [Source metadata](../evals/configs/sources.v1.json) records all 85 authoritative span hashes and lengths. Full source text, prepared chunk mappings and live response artifacts remain in ignored private evidence. The freeze was committed in `774619c`; the reviewed runner and named adversarial checks were committed in `636d9b0`.

The source and its passages were inspected during earlier development and curation. Held-out means new question wording frozen before this evaluation; it does not mean unseen papers, passages or a representative validation sample. D11 and D12 retain their known development exposure. D03, D06 and D18 have limitation-only or partial relevance labels, not complete mechanistic, cross-study conflict or supplementary-method answers. The empty scopes are D09 and H09; cohort reuse, independence and participant totals remain unknown where evidence is missing.

Complex numerical tables are excluded, and the supplement was not acquired. H04 uses only the qualitative allele classification in a table-linked footnote, retaining its quantitative-extraction prohibition. Recruitment geography is not genetic ancestry. Current publication-status metadata remains `not_checked`; these checks do not constitute comprehensive publication-status clearance.

## Comparisons and interpretation

| Setting | Baseline | Alternative |
| --- | --- | --- |
| Chunk body / overlap tokens | 500 / 75 | 300 / 50 |
| Source/parser/metadata | Same frozen original version | Same frozen original version |
| Prepared chunk count | 46 | 65, same original source/parser version |
| Tokenizer | `cl100k_base`, `tiktoken` 0.14.0 | Same |
| Embedding | `text-embedding-3-small`, 1,536 dimensions, cosine | Same |
| Retrieval | Lexical 40, dense 40, fused 80, RRF constant 60 | Same |
| Reranker | `bge-reranker-v2-m3`, first 30 fused candidates, top 10 | Same |
| Selected context | At most 8 chunks, 2 per document, 6,000 tokens | Same |
| Workflow | `papers-m11-v1` | Retrieval comparison only |

The exact [baseline](../evals/configs/baseline.v1.json) and [alternative](../evals/configs/alternative.v1.json) configuration files pin the embedding and workflow hashes. Later source/parser versions and unrelated queued indexing work are excluded. Only chunk size and overlap vary between arms.

The declared retrieval sample is 60 search/context cases, covering every question on both arms, with development preceding held-out questions. Each actual hybrid search supplies lexical, dense and RRF rankings; its context request supplies the reranked top ten before diversity selection. These are four ranking projections, not four independently timed applications. Final selected-context recall is separate.

Passage recall at 10 requires complete coverage of a frozen source interval by the union of retrieved ranges. Overlapping chunks do not earn duplicate recall credit. Custom binary passage nDCG at 10 uses maximum-weight one-chunk/one-gold matching. It depends on chunk granularity: one chunk covering two gold intervals scores about 0.613, whereas two perfect matching chunks score 1 with the same recall. MRR uses the first single candidate fully covering a gold interval. Union recall can therefore succeed without a single-hit MRR gain. Higher nDCG alone does not establish better source coverage.

Questions without positive gold receive null retrieval metrics and do not enter the positive-relevance denominator. A missing, failed or unavailable required answerable cell prevents a complete macro or complete paired comparison. Observed-case means retain their completed/required denominators. Fused fallback is never called successful reranking. An evaluated answer must also address the question: a valid citation to unrelated text is not a no-answer pass.

The full-workflow sample is 32 baseline runs: each frozen question once, plus one additional development observation each for D11 and D13. Held-out generation is performed once after the freeze. Failures are retained, not resampled to reach 30. First-pass, development-repeat, answer-status and cache populations remain separate. Retrieval/context timing is a serial diagnostic request measurement; workflow timing includes the targeted worker command, startup and trace delivery. Percentiles require at least 30 completed observations in the named population; smaller samples are exploratory.

The declared real graph subset is D07, D08 and D10. Each comparison must use its own question, run, draft, context, assessment and registry pins. Four separate illustrative shared-resource, subset, unknown-overlap and meta-membership cases test graph relationships; their no-traversal baseline is source assertions, not vector retrieval. Synthetic cases do not enter real-paper quality denominators. An absent edge does not establish independence. The real-paper comparisons remain not assessable, so semantic benefit is unmeasured.

## Measured results

Same-source preparation and all **60 retrieval/context cases completed**, with zero failed or unavailable retrieval cases. Root observed exit 0 for preparation and retrieval in `.local/m13-prepare-attempt2.log` and `.local/m13-retrieval-live.log`. Root observed exit 0 for the generation continuation: all 32 declared observations are recorded, including the retained H08 failure. The first graph command exited 1 before any POST because four historical result IDs were mistaken for assessment IDs. The correction was independently reviewed; the subsequent graph command exited 0 with all three real comparisons and four synthetic diagnostics. Final deterministic replay and readback passed. The original failure is retained below. The historical M11 compatibility result remains excluded from these new observations.

The alternative contains 65 chunks of the same original source/parser version, alongside the 46-chunk baseline. Its hybrid snapshot is `e7b18650-d3dd-5f4f-8842-c149665189bc`, dense snapshot `faea2551-28e9-56ae-9877-ad21e543b34c`, and chunk set `ced808a8-3199-5394-9144-d15baf7f4202`. The private preparation SHA256 is `9aea863b62528a8a78e2c14cf366215fea46e81f03bfa32f52e408eb9f9820b6`. All 65 alternative embedding inputs were served from the existing vector cache, with zero new embedding calls or recorded embedding cost during preparation. This does not imply free indexing or infrastructure. The unrelated queued snapshot remained unchanged (`.local/m13-unrelated-after-preparation.json`).

All four ranking modes have complete positive-label denominators in each arm: 22/22 overall, 14/14 development and 8/8 held-out wording. The eight no-gold questions per arm (six development, two held-out) are excluded from these means. Numbers below are **provisional diagnostics on one inspected paper**. Custom nDCG retains the granularity caveat above.

| Ranking at 10 | 500/75 recall | 500/75 nDCG | 500/75 MRR | 300/50 recall | 300/50 nDCG | 300/50 MRR |
| --- | --- | --- | --- | --- | --- | --- |
| Lexical | 0.6364 | 0.4196 | 0.3517 | 0.4545 | 0.2225 | 0.1625 |
| Dense | 0.8333 | 0.7429 | 0.7500 | 0.8636 | 0.7165 | 0.6974 |
| RRF | 0.8333 | 0.6780 | 0.6409 | 0.7424 | 0.5098 | 0.4573 |
| Reranked | 1.0000 | 0.8545 | 0.8924 | 0.8485 | 0.7550 | 0.7364 |

The split-specific recall results retain their positive-label and no-gold denominators:

| Arm / split | Positive completed/required | No gold | Lexical | Dense | RRF | Reranked |
| --- | --- | --- | --- | --- | --- | --- |
| 500/75 / dev | 14/14 | 6 | 0.5000 | 0.7381 | 0.7381 | 1.0000 |
| 500/75 / heldout | 8/8 | 2 | 0.8750 | 1.0000 | 1.0000 | 1.0000 |
| 300/50 / dev | 14/14 | 6 | 0.3571 | 0.7857 | 0.6667 | 0.7619 |
| 300/50 / heldout | 8/8 | 2 | 0.6250 | 1.0000 | 0.8750 | 1.0000 |

Selected-context coverage is a separate measure, after the two-chunks-per-document limit and other selection rules. It is not the reranked top-ten result:

| Split | 500/75 selected-context recall | 300/50 selected-context recall |
| --- | --- | --- |
| all | 0.8636 | 0.8182 |
| dev | 0.8571 | 0.7143 |
| heldout | 0.8750 | 1.0000 |

The observed overall alternative-minus-baseline recall differences are +0.0303 for dense, −0.1515 for reranked and −0.0455 for selected context. These paired measurements do not establish a causal or general improvement. The 500/75 reranked provisional recall is 1.0000; the alternative's 0.8484848 remains below the unchanged 0.85 target. Human gold labels and scientific quality judgments are still absent, so neither observation satisfies the human release gates. The default remains 500/75; no held-out tuning or configuration change follows these results.

Only populations with at least 30 completed observations receive percentiles. These actual times measure local serial diagnostic requests at concurrency 1, not M11 answer latency:

| Arm | Measured pipeline | Population | p50 seconds | p95 seconds |
| --- | --- | --- | --- | --- |
| 500/75 | Hybrid search | all, n=30 | 2.658 | 3.329 |
| 500/75 | Context request | all, n=30 | 1.980 | 2.323 |
| 500/75 | Serial search + context | all, n=30 | 4.792 | 5.433 |
| 300/50 | Hybrid search | all, n=30 | 2.328 | 2.771 |
| 300/50 | Context request | all, n=30 | 1.881 | 2.288 |
| 300/50 | Serial search + context | all, n=30 | 4.327 | 5.211 |

Each arm's all-case population includes two empty scopes. The baseline has two cases with both durable search/context results cached and 28 with neither cached; the alternative has 30 with neither cached, so its eligible `neither_cached` percentiles equal its all-case values. There are no mixed-cache cases. Nonempty groups have only 28 observations, and smaller cache/empty-scope groups are exploratory with no percentile claim. These flags describe durable search/context-result caching; query embeddings may be reused even when a search result is not cached. The samples do not establish a homogeneous warm-data latency gate. Both serial search-plus-context p95 values exceed 3 seconds, and do not establish the PRD warm-data retrieval gate.

Workflow latency is conditional on terminal completion. All 31 completed runs reused both durable retrieval/context results and include supported, partial and insufficient answers, two empty scopes and two planned development repetitions. H08 failed and is excluded from these completed-time distributions. The all-completed p95 is therefore not a first-pass or useful-answer service-level pass.

| Workflow population | Completed / required | p50 seconds | p95 seconds | Interpretation |
| --- | --- | --- | --- | --- |
| All terminal-completed | 31 / 32 | 14.328 | 25.251 | Conditional, mixed answer/status/scope population |
| Both retrieval/context cached | 31 / — | 14.328 | 25.251 | Same 31 observations, not additional evidence |
| First-pass questions | 29 / 30 | — | — | Below 30; exploratory median 14.328 s |
| Development repetitions | 2 / 2 | — | — | Exploratory median 11.883 s |
| Supported answers | 8 / — | — | — | Exploratory median 15.181 s |
| Partial answers | 5 / — | — | — | Exploratory median 22.117 s |
| Insufficient answers | 18 / — | — | — | Exploratory median 11.749 s |

Recorded estimates include reused attribution; newly incurred known spending is reported separately. All rows below are partial estimates, with zero unresolved reservations. Workflow rows include H08's failed, settled observation. The first-pass/repeat rows partition the workflow total; they must not be added to it again.

| Cost population | Cases | Recorded estimate USD | New known cost USD |
| --- | --- | --- | --- |
| Retrieval/context | 60 | 0.11201136 | 0.10801048 |
| All workflows | 32 | 0.24215420 | 0.18214200 |
| Workflow first pass | 30 | 0.23073211 | 0.17472075 |
| Planned development repeats | 2 | 0.01142209 | 0.00742125 |
| H08 failure, included above | 1 | 0.00836338 | 0.00636300 |
| Retrieval plus workflow total | 92 | 0.35416556 | 0.29015248 |

The batch recorded 26 new query-embedding calls, 54 reranker calls and 89 generation calls. Reported retrieval usage is 54 read units and zero write units. The shared same-day budget increased from USD 0.00610500 to USD 0.29625748, matching USD 0.29015248 newly incurred known cost, with zero active review reservations. Preparation reused 65 cached embedding inputs. No additional priced provider amount is recorded for local graph checks. These facts do not imply free infrastructure: Pinecone read/write/storage dollar components remain unknown.

Existing limits remain USD 0.25 per run and USD 5 per day, with an additional USD 2 incremental batch stop. Reserved or uncertain amounts count against admission. New known spending, unresolved reservations and reused estimates remain distinct; incomplete accounting must be labeled a lower bound.

The failed first nonpaid preparation remains preserved. Its command exited 1 at `prepare_chunks`, with one submitted intent and no saved HTTP response. The original `.local/m13-live-20261104.json` remains unchanged at SHA256 `9d9f0cd02dfd43778311121b8861a41bcc4439278edbe5909f1add349bdaf148`; its historical HTTP status is unknown. The helper had sent all eight configuration keys to a web handler accepting only `max_tokens` and `overlap_tokens`. Independent exact-body replay returned 400 with zero upstream calls, while read-only canonical state showed no matching chunk set, unchanged USD 0.006105 budget, zero active reviews and unchanged unrelated work. This supports a specific inference of nonapplication, not an invented original response.

The corrected request still verifies the full returned configuration against the freeze. Root and independent affected checks each passed 115 tests; the fix was committed as `8cf1f85`. `.local/m13-preparation-resolution.json` records the explicit nonpaid resolution and names the separately journaled second attempt, `.local/m13-live-20261104-attempt2.json`. The original intent was neither rewritten nor automatically retried. The benchmark freeze and labels remained unchanged.

The 32 workflow observations comprise 31 completed runs: eight `supported`, five `partial` and 18 `insufficient`. H08 is the remaining failed observation, not a successful abstention. These are application statuses, not human answer-quality scores. The extra D11/D13 development observations are preserved separately from the 30 first-pass questions. The first pass has 29 completed and one failed case; the two planned development repeats both completed. Frozen expected-behavior review passed 19/30 first-pass cases and 1/2 repetitions: 20/32 overall, with 12 failures retained. This is an agent diagnostic, not a human usefulness score.

H08's support-model response transposed a citation UUID. The application rejected the invalid claim/citation pair with `VERIFICATION_FAILED` before publishing any claims or citations. The failed run retained three settled generation calls totaling USD 0.006363, zero uncertainty and unavailable evidence. Its run answer status is `pending`, while the owned failed draft is `insufficient`; neither represents a completed answer. The received response was not corrected, and neither the model nor worker was rerun. H08 remains in failed denominators and outside completed-latency samples.

The separate recorder defect rejected the failed checkpoint's `__error__` bookkeeping channel after the worker had finished. The reviewed M13-only correction admits this narrowly corroborated terminal failure, binding the exact run, error, source pins, owned empty draft, checkpoint, events and settled receipts. It does not relax the application verifier or the M11 projector. Independent review passed 372 pure checks and replayed the saved actual failure without database or provider access. Root's fresh read-only parity artifact also reports success with zero mutations or provider calls. The failed journal snapshot remains bound by SHA256 `926ff71a7926a5296902f48cbe9385a812ceacebddf914caf31f176b5417ffc1`; continuation reused confirmed receipts to record H08, then ran only the previously unexecuted H09/H10 cases.

Independent agent review now covers all 32 actual cases and verified 33 exact citation locations, including unresolved proposals. It found eleven answer-completeness failures: D02-1, D06-1, D13-1, D15-1, D16-1, D17-1, D20-1, H01-1, H03-1, H05-1 and D13-2. H08 is an additional execution/answer failure. No unsafe endorsed count, population substitution, treatment-causality or independence conclusion was observed; that finding does not turn incomplete answers into useful ones. H09 retained its exclusion filters and made no generation calls. H10 withheld the requested independence conclusion; its seven-center statement remained unresolved, and independence/participant totals stayed unknown. The review is agent-only, not human support, faithfulness or usefulness validation.

Structured final evidence is essential to this interpretation. In D05, flattened text contains unresolved recruitment proposals without their labels; the actual draft and UI source mark those claims unsupported beneath an insufficient answer. H04 permits only qualitative allele notation and retains quantitative-table restrictions in canonical source/context data. No source, prompt, gold label or failed result was changed to improve the scores.

The real D07, D08 and D10 comparisons each bind their own question, run, draft, context, assessment, registry snapshot and dense passage list. Each sidecar is `not_assessed` / `not_assessable`, with no eligible graph result and null independent-study and unique-participant totals. This is a measured lack of assessable graph evidence, not a demonstrated improvement over dense retrieval.

The four graph queries below ran against existing explicitly illustrative fixtures. Their baseline is recorded source assertions without traversal, not vector retrieval. All results were ready, untruncated and read back exactly; all retained null independent-study/participant totals and `safe_to_sum=false`.

| Synthetic case | Nodes / edges | Observed relationships |
| --- | --- | --- |
| Multiple analyses sharing a resource | 7 / 6 | `FROM_RESOURCE` and `USES` |
| Subset overlap | 2 / 1 | `OVERLAP_ASSERTION`, relation `subset` |
| Unknown overlap | 2 / 0 | No relationship; independence remains unknown |
| Meta-analysis membership | 3 / 2 | `INCLUDES_ANALYSIS` |

Graph recovery corrected the historical result-ID/assessment-ID confusion using the immutable M10 fixture artifact, then performed fresh read-only preflight of exact assessment, historical result, template, roots, dataset and registry state. It did not create substitute fixtures. Independent review also found that the earlier offline replay ignored graph conclusions. Replay now recomputes each own-question real comparison and validates all synthetic preflights, exact requests/receipts, immutable assertions, relationships, count safeguards and saved-result readbacks. Claiming graph completion requires all seven declared cases. Forged counts, cross-question results and omitted or changed graph evidence are rejected.

The settled original journal has 193 received operations. Its SHA256 is `2b38d026e96b7f84de3c42572afa28bbc4eb255868c6dd6b5d98ca3c0fae0620`. A separate reviewed copy applies only the independent review's exact semantic fields, after binding each case/run/raw hash and original status. Raw responses, operations, gold labels, prompts and original results are unchanged. The reviewed copy SHA256 is `cab5254aba1a4214676a9fa3610e5b00c4d65ede362421b44a528557987b8af7`; the public score SHA256 is `582638228f3f5b05d8f4078cdade2034598d9f9e71eb72e90b3ca6f6dcfd56b4`. Replaying twice produced identical scores; reloading the saved reviewed copy produced them again. The graph verifier reports all 3/3 real and 4/4 synthetic cases present and verified. Public files contain sanitized metrics, provenance and diagnostic identities; private source text and raw answers remain local.

## Verification and review evidence

The following checks are completed evidence. Subset counts and repeated invocations are not additive unique-test totals.

| Check | Observed result | Evidence |
| --- | --- | --- |
| Independent evaluator/runner final review | 112 passed: 61 evaluator and 51 runner; exit 0 | `.local/m13-runner-review-final.log` |
| Root evaluator/runner check before preparation fix | 112 passed; exit 0 | `.local/m13-current-pure-proof.log` |
| Final affected helper checks, root | 611 passed; 13 existing warnings; exit 0 in 1.21 s | `.local/m13-final-affected-root.log` |
| Final affected helper checks, independent | 611 passed; 13 existing warnings; exit 0 in 1.29 s | `.superpowers/sdd/2026-11-04-m13/final-review.md` |
| Graph recorder independent rereview | 410 passed; 13 existing warnings; exit 0 | `.superpowers/sdd/2026-11-04-m13/final-review.md` |
| Final source and unrelated-state check | Original 85 spans/artifacts unchanged; unrelated index checkpoint unchanged; zero mutations | `.local/m13-final-source-proof.json` |
| Final CLI replay | Exit 0; parsed output equals public scores | `.local/m13-replay-final.json` |
| Final actual graph and deterministic replay | 3 real + 4 synthetic verified; graph exit 0; repeated replay and readback passed | `.local/m13-graph-continuation.log`, public evidence |
| H08 recorder independent affected checks | 372 passed; 13 existing warnings; exit 0 | `.superpowers/sdd/2026-11-04-m13/h08-recorder-review.md` |
| H08 fresh read-only runtime parity | Passed; zero mutations and provider calls | `.local/m13-h08-runtime-proof.json` |
| Preparation request-shape fix, root / independent affected checks | 115 passed in each run; exit 0 | `.local/m13-proxy-fix-root-proof.log`, `.local/m13-runner-proxy-review-final2.log` |
| Targeted indexing affected checks | 359 passed, including 20 new targeted cases; exit 0 | `.local/m13-targeted-affected.log` |
| Synthetic contradiction/table affected checks | 115 passed, including 2 named cases; exit 0 | `.local/m13-adversarial-affected.log` |
| Independent metric oracle | 300 deterministic synthetic cases agreed with brute-force matching/coverage | Core/dataset review |
| Actual read-only wire/source compatibility | 85 source spans, 46 baseline chunks and one historical search/context matched | `.local/m13-readonly-wire-proof.json` |
| Web tests | 287 passed, no failures or skips | `.local/m13-web-tests.log` |
| Typecheck and production build | Passed | `.local/m13-web-typecheck.log`, `.local/m13-web-build.log` |
| HTTP availability | Five pages and `/api/ready` returned 200 | `.local/m13-runtime-http.json` |
| First full backend run | 1,847 passed, 1 failed; exit 1, retained as a failed run | `.local/m13-backend-integrated.log` |
| Full backend baseline before later helper corrections | 1,857 passed; 13 existing warnings; exit 0 in 598.78 s | `.local/m13-backend-final.log` |

The first full run collected an earlier version of a settled-cost test fixture while runner corrections were underway. The fixture omitted the canonical settled-estimate fields; the current fixture supplies them and retains the same zero-uncertainty expectation. Independent review accepted this correction, and the subsequent full suite passed 1,857 tests. This does not convert the earlier failed full run into a pass. The 1,857-pass full suite covers the unchanged production, core evaluator and adversarial implementation before later proxy/H08/graph helper corrections; it was not rerun against the final helper bytes. The final affected pure suite passed 611 checks against those helper corrections. Independent graph rereview passed 410 checks before the author's last test-only additions. These scopes are complementary, not additive test totals. The 13 existing upstream LangSmith deprecation warnings remain disclosed.

Independent component reviews closed the following material findings; the H08 recorder correction was reviewed after its actual failed observation:

- Evaluator reads could block on special files or follow unsafe links. Bounded, stable regular-file reads now use no-follow/nonblocking descriptors, including the freeze file.
- Context scoring could accept a selection excluded by the reranker or exceeding two chunks per document. Both scorer and runner now require the correct ordered subset and document cap.
- Partial retrieval failures could discard known calls and cost. Saved partial evidence now preserves known work, separates uncertainty and exposes incomplete accounting; incomplete generation usage is not silently treated as zero.
- Replay did not fully bind submitted requests, and continuation could reuse a stale budget check. Replay now binds exact frozen request/receipt identities; each new operation checks current headroom while retaining original accounting snapshots.
- Actual SQL and HTTP `created_at` strings used equivalent `+00:00` and `Z` forms. Only timezone-aware timestamp equivalence is accepted for that field; all other frozen values remain exact.

The synthetic conflict tests exercise canonical parsing, chunking, retrieval, M11 evidence handling and brief export gates with explicitly labeled provider doubles. Opposing source reports stay partial and visible. Restricted table numbers are rejected, and selecting only a favorable claim cannot erase the original unresolved conflict to obtain a verified export. The doubles supply the conflict; these tests do not measure a live model's ability to discover it. Targeted processors retain existing locks, source checks and budget logic while leaving unrelated queued jobs untouched.

## Release gates and limitations

| PRD gate | Target | Current disposition |
| --- | --- | --- |
| Scope and citation identity/location | 100%; zero forbidden scope leakage | All 60 retrieval rows passed source/filter binding checks; H08 invalid support citation identity was rejected before publication; 31 completed cases have passing machine location checks; H08 remains null, and 33 independently checked locations include unresolved proposals |
| Passage recall | Macro recall at 10 at least 0.85 | Provisional reranked recall: 500/75 = 1.0000; 300/50 = 0.8484848, below target; human gold labels absent |
| Count and no-answer integrity | Zero invented counts; designated cases abstain or narrow scope | All 32 cases agent-reviewed; no unsafe endorsed counts observed; 11 completeness failures plus H08 retained |
| Human citation support and faithfulness | At least 95%, with denominators and disagreements | Not assessed; no human judgments supplied |
| Human usefulness | Median at least 4/5 on answerable questions | Not assessed |
| Warm-data latency | Retrieval p95 at most 3 s; paper answer p95 at most 30 s | Serial retrieval p95 exceeds 3 s; workflow p95 25.251 s is conditional on 31 mixed completed runs, with only 29 first-pass completions; no general latency gate claimed |
| Cost visibility and deterministic replay | Honest partial/unknown usage and reproducible bindings | All recorded cost retained, unknown infrastructure dollars explicit; deterministic replay including all graph evidence passed |
| Fresh-user walkthrough | Answerable/no-answer review, overlap inspection and brief export | Not performed |

The browser inventory is empty, and native Chrome and Safari both return `cgWindowNotFound`. Visual, keyboard, narrow-screen, hydration and browser-download checks remain untested. HTTP and controller checks do not substitute for them or for a fresh user. No agent has submitted a real human attestation.

Release remains explicitly withheld under PRD M13's acceptance rule. The evaluation evidence and final report are agent-verified after independent review; human approval remains absent. Human label, support, faithfulness and usefulness gates cannot be satisfied by agent review, synthetic fixtures or machine citation checks. A successful source lookup or one supported answer would not establish general scientific accuracy or cohort independence.

## Reproduce and inspect

Use the existing private local configuration and the setup in [README](../README.md). The frozen dataset, both configuration files and original local source artifacts are required; no secret belongs in this report or in tracked results. Keep continuous ingestion/review workers stopped during evaluation. The runner processes only its explicitly owned snapshots and run IDs.

This live helper pins the original source/version/snapshot IDs in this configured local workspace. Its private preparation, raw journals and original artifacts are ignored by Git. A fresh clone alone cannot execute the benchmark or replay its actual results; deterministic offline replay requires those saved local files. The fresh-user setup and walkthrough have not been performed, so this is not evidence of setup without hidden prerequisites.

The first failed journal remains immutable history and must not be continued. Explicit nonpaid resolution allowed the separately journaled second attempt. Confirmed continuation later recorded H08's original failure and completed the declared graph checks without resampling held-out answers. All original observations and intermediate failed snapshots are retained.

From the repository root, replay the original settled observations using the saved private preparation. This performs no provider request or journal write; its semantic judgments remain the original unreviewed fields:

```sh
PYTHONPATH=services/api:scripts services/api/.venv/bin/python scripts/m13_live.py \
  --phase replay --benchmark evals \
  --output .local/m13-live-20261104-attempt2.json \
  --preparation .local/m13-preparation-20261104.json
```

Replay the separately saved reviewed copy to reproduce the published scores, including the exact independent agent judgments:

```sh
PYTHONPATH=services/api:scripts services/api/.venv/bin/python scripts/m13_live.py \
  --phase replay --benchmark evals \
  --output .local/m13-reviewed-20261104.json \
  --preparation .local/m13-preparation-20261104.json
```

Compare parsed JSON output with [the saved scores](../evals/results/m13-scores.v1.json); whitespace formatting differs. The runner must match the recorded code hashes, and the ignored preparation and raw journals must be present. The tracked score file alone cannot replay scientific observations. Existing reports are inspection-only without `--continue-confirmed`; no continuation or new paid evaluation is needed to inspect these results. Any future post-measurement correction must retain the freeze/results and explain invalidation; rerunning held-out questions cannot be presented as untouched validation.

For the existing local app, open [Question](http://127.0.0.1:3000/question), [the saved M11 review](http://127.0.0.1:3000/evidence?run=d7a442ab-8b64-4b91-ba93-fa5df6f4636f), or [the saved M12 brief](http://127.0.0.1:3000/brief?brief=ed89fa35-c92b-4b01-9a59-3aa81f8da76b). Those are prior milestone examples, not M13 benchmark results. The [brief walkthrough](m12-walkthrough.md) explains source inspection, revision checks and labeled exports.
