# M00 decisions

Revision: M00-r1. Recorded: October 30, 2026 (America/New_York). Authority: [PRD v1.1](PRD.md) and the user's M00-only instruction. Existing PRD content is unchanged.

## D00 — Scope and working agreement

Build an inspectable research brief from a bounded, curated public-paper collection. Show supporting passages, uncertainty, and possible cohort reuse. The learner must understand each milestone before approving the next one.

M00 creates documents only. At its handoff, no app scaffold, packages, databases, cloud resources, paid-service setup, deployment, or publication existed. The user subsequently authorized M01; see D08. Passing a check never authorizes another milestone by itself.

Excluded product behavior includes clinical advice, individual risk prediction, private patient data, automatic meta-analysis, exhaustive-literature claims, and interpreting genetic association as proven treatment benefit. Mem0, ElevenLabs, voice, and persistent cross-session memory remain deferred.

## D01 — Configurable research scope

The user explicitly requested **HSD17B13 as the first test case and configurable gene and disease**. This clarifies the PRD's initial focus; it does not authorize a multi-topic interface in M00.

| Planned setting | Initial value | Rule |
| --- | --- | --- |
| Gene / target | HSD17B13 | Replaceable per research scope; resolve identifiers before using them as confirmed filters |
| Disease / phenotype | Metabolic liver disease, initially broad | User-refinable; preserve source wording and store normalized mappings separately |
| Selected literature | Reviewed, eligible versions from the candidate manifest | Changing topic does not automatically make existing sources relevant |
| External enrichment | Off | Public papers first; Open Targets only in its authorized later milestone |

Do not silently equate steatosis, steatohepatitis, fibrosis, cirrhosis, or historical disease labels. Broad questions need a breadth limitation. Topic mentions are search hints until confirmed as restrictive scope. No ontology identifier is invented in M00.

## D02 — Fixed stack preserved

These are future implementation requirements, not services installed today.

| Responsibility | PRD choice |
| --- | --- |
| Screens | Library, Question, Evidence Workspace, Brief; ivory, black, coral |
| Frontend | Next.js + React; TypeScript proposed |
| Backend | FastAPI + Python |
| RAG components | LangChain |
| Stateful workflow | LangGraph |
| Embeddings | OpenAI `text-embedding-3-small`, exactly 1536 dimensions |
| Dense retrieval | Pinecone; externally generated dense vectors; cosine similarity |
| Lexical retrieval and authoritative records | PostgreSQL full-text search; this baseline is not BM25 |
| Retrieval sequence | Shared metadata filters → dense/lexical search → reciprocal rank fusion (RRF) → reranking |
| Relationships | Neo4j projection for studies, analyses, cohorts, and overlap |
| Observability | LangSmith from M01, with sanitized traces |
| Chunking baseline | Structure-aware recursive splitting; 500-token maximum text budget and 75-token overlap target within sections; configurable and evaluated |

Proposed defaults retained: one local user/workspace, loopback services, local PostgreSQL and Neo4j, local permitted artifacts, PostgreSQL-backed queue/outbox, and Markdown plus JSON brief exports. Pinecone remains the intended managed dense index. Nothing is provisioned by this decision.

## D03 — Generation model selection

**Selected configurable model: `gpt-5.4-mini`. Status: selected; grounded-answer smoke test pending.** This model writes/extracts answers. The embedding model above turns text into search vectors; it does not write the brief.

Selection criteria: account access, structured outputs, behavior on a small source-bound test, cost, and a reproducible model identifier. A larger model is not automatically better for this learning exercise; measure behavior before considering a change.

| Criterion | Evidence / result |
| --- | --- |
| Current official documentation | Opened October 30, 2026: [GPT-5.4 mini model page](https://developers.openai.com/api/docs/models/gpt-5.4-mini) |
| Account availability | User stated “I have API access; I can provide model availability details”, then “Yes, gpt-5.4-mini is available”. User-reported confirmation; no authenticated API probe performed |
| Structured-output capability | Official page lists support. [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs) explains schema adherence; correct shape does not guarantee correct facts |
| Standard token prices observed | USD 0.75 / million input tokens; USD 4.50 / million output tokens; cached-input discount not assumed |
| Versioning | Selected alias is recorded exactly. Official page lists `gpt-5.4-mini-2026-03-17`; access to that exact snapshot is not yet confirmed. Pin a verified snapshot before reproducible live evaluations; record any change |
| Grounded-answer behavior | Not measured. The exact small test is in [evaluation plan](evaluation-plan.md#model-selection-smoke-test); no success is claimed |
| Secure execution access in this workspace | No `OPENAI_API_KEY` environment variable or project `.env` files were present when checked. Browser access for an existing Playground session was also unavailable. This does not contradict the user's account access. No secret values were read or printed |

Reason for the choice: documented structured output and modest token prices suit a small, bounded trial, and the user confirms access. Biomedical faithfulness and latency remain unproven. No automatic model upgrade or paid fallback is allowed. The selected model's own live test, not this assistant's example answer, must resolve the remaining selection check.

For comparison of roles, the fixed embedding model has a documented default output of 1536 dimensions ([embedding guide](https://developers.openai.com/api/docs/guides/embeddings)). Its listed standard input price is USD 0.02 / million tokens ([model page](https://developers.openai.com/api/docs/models/text-embedding-3-small)). Recheck rates before live use.

## D04 — Provisional budget profile

Profile name: `learning-local-v1`; USD; planning only. These are the PRD Section 12.3 proposed limits, not a purchase authorization or an implemented spending guard.

| Control | Proposed limit |
| --- | --- |
| Estimated marginal provider cost | USD 0.25 per evidence run |
| Daily variable usage admission | USD 5.00 per workspace; fixed infrastructure excluded |
| Embedding-job review | Explicit operator action for jobs estimated above USD 1.00 |
| Evidence context | At most 6,000 evidence tokens; reserve separately for instructions and output |
| Output | At most 2,000 tokens per generative/support call; account for reasoning tokens where billable |
| Generation/support calls | At most five: extraction, draft, support check, optional repair, optional recheck |
| Total workflow deadline | 120 seconds; proposed target, not measured latency |
| Concurrency / retries | Two active review runs, one ingestion worker; at most two retries for eligible transient reads within the deadline |

Illustrative cost arithmetic, not measured usage: a call with 8,000 input and 2,000 billable output tokens costs `8,000 × 0.75 / 1,000,000 + 2,000 × 4.50 / 1,000,000 = USD 0.015`. Five such calls would cost USD 0.075 in model tokens alone. Actual inputs and billable output can differ.

Pinecone retrieval/storage/reranking and LangSmith account costs are not verified; total operating cost is **unknown**. Embeddings are separate usage. Do not present the example as a complete run cost or invoice ceiling. Future admission controls must reserve estimates, reconcile usage, account for concurrent jobs and ambiguous timeouts, and stop when required rates are missing. M00 made no project generation/embedding calls and created no provider resources; ordinary assistant/chat usage is outside this project estimate.

## D05 — Corpus and evidence boundaries

Start with the five real candidates in [source manifest](source-manifest.md), within the PRD's 5–10-document workload target. Candidate selection is a starting reading list, not evidence of completeness. Scientific evidence judgments, corpus admission, and ingestion have not occurred.

Public access and permission to reuse are separate fields. Unknown rights require review before acquisition/processing. Abstract-only evidence must remain visibly limited. Track publication/correction/retraction checks separately; “not checked” never means “no retraction”.

Keep real-paper metadata separate from invented teaching fixtures. Every synthetic example must say **“Illustrative — not research evidence.”** No fabricated scientific findings, sample sizes, effect estimates, study identities, or overlap assertions are entered in M00.

Document count, study count, cohort count, and independent participant count are different. Unknown study/participant counts stay unknown; no participant totals are summed. A missing overlap relationship is not evidence of independence.

## D06 — Design assets and later decisions

Only the PRD was present at project inspection. The four approved screen images, exact colors, fonts, and spacing were not available. Preserve the named screens and ivory/black/coral direction; do not claim pixel matching. Exact visual details remain for M02, using supplied references or explicitly provisional choices.

Dependency versions belong to M01; no packages are selected or installed here. Reranker provider is provisionally Pinecone-hosted; exact model, rates, and limits belong to M07. Open Targets is deferred until M14. Those future decision checkpoints do not authorize their implementation.

## D07 — Open M00 item and progression

The PRD Section 1.2 calls for a small grounded-answer test as part of model selection. It did not run at M00 because no project API connection was configured. M05 later established embedding access, but the selected generation-model test remains unrun. Keep M00 `in_progress` until this test has evidence, or until the user explicitly changes that requirement. Do not silently treat the M08 live evaluation as a replacement.

At the M00 handoff, the plan was to wait for required checks and explicit progression approval. The user's subsequent M01 instruction is recorded in D08 and [progress](progress.md). The model test remains unrun; its result is not changed by that approval.

## D08 — Explicit M01 progression with an open M00 test

The user then wrote **“confirmed undertsanding - move to M01”**, after the handoff explained that the selected-model test was still pending. Recorded October 30, 2026 at 22:48:04 America/New_York (observation time, not an inferred send time).

Builder's interpretation: follow this later explicit instruction to begin M01 while retaining the M00 grounding test as an open requirement. This is a recorded progression exception, not a fabricated test pass or a claim the user explicitly waived model validation. M01 makes no generation calls. Resolve the M00 test before treating research generation as validated.

M01 authority covers its smallest local application slice. It does not authorize M02, paid subscriptions, deployment, or publication. M00's prohibition on application code applied to M00; the subsequent M01 instruction authorizes the PRD's M01 code.

## D09 — M01 implementation choices

- **Tooling:** Use installed npm workspaces and `package-lock.json`, plus uv and `services/api/uv.lock`. The PRD's repository tree is proposed; npm instead of pnpm is a routine tooling choice, with no stack substitution. Direct dependency versions and resolved transitive versions are locked.
- **Runtimes checked:** Node 25.9.0, npm 11.12.1, Python 3.14.6, uv 0.12.23; macOS Apple Silicon. No extra Python version was needed.
- **PostgreSQL:** Homebrew PostgreSQL 18.6 binaries, a separate project `.local/postgres` cluster, port 55432 on 127.0.0.1, SCRAM password authentication, Unix socket disabled. Generated local credentials stay in ignored/private `.env`; no login/system service enabled. The helper refuses to overwrite existing configuration or reset an existing database.
- **Scope:** Diagnostic records and endpoints are separate from future evidence runs. No scientific-data schema, ingestion, RAG components, vector/graph services, generation, or four-screen shell is scaffolded.
- **Topic:** `RESEARCH_GENE` / `RESEARCH_DISEASE` are validated backend settings with HSD17B13 / metabolic liver disease defaults. They are configurable but not yet used to generate or filter evidence.
- **Privacy:** Fixed same-origin proxy; loopback-only upstream; no browser provider keys; safe response allowlists; raw nested diagnostics omitted before LangSmith. Disable raw URL access logging in the documented API launch command.
- **Browser origin:** M01 serves HTTP on port 3000. The proxy permits only `127.0.0.1:3000` / `localhost:3000` Hosts and requires any supplied Origin to match that Host exactly. Use the original Host because NextRequest normalizes loopback names internally; never use forwarded headers to authorize an origin. Smoke requests now include the browser's Origin header. Native Chrome confirmed both buttons work after this correction.
- **Tracing:** Explicit `LANGSMITH_ENABLED` application gate; disabled by default. Low-level SDK calls do not obey its usual tracing environment toggle. Only the US endpoint is configured in this slice. Existing-account credentials must be entered locally; no cloud account/subscription was created.
- **Truthful delivery:** Persist `pending` before enabled trace calls, then `submitted` or `failed`. `submitted` needs cloud read-back for verification. A failed database status write retains pending and records a safe local outcome; it must not imply that no cloud egress occurred.
- **Live trace verification:** The user configured the existing LangSmith credential locally. On October 30, 2026 at 23:07 America/New_York, both completed root traces were read back with matching request IDs and no configured key or fake-secret marker. The initial HTTP 400 revealed that root runs require `dotted_order` whenever `trace_id` is supplied; create and completion now use the same UTC timestamp-plus-run-ID value. See [verification evidence](m01-verification.json).
- **Timestamps:** Require timezone-aware values and normalize all wire timestamps to UTC; PostgreSQL's local session offset must not change the logical response.
- **Appearance:** One restrained diagnostic page uses provisional ivory/black/coral values. These are not claimed as approved design tokens; M02's missing-reference decision remains open.
- **Git:** Initialize a local repository on `codex/m01` in the existing project folder, since none existed. No remote, push, or merge.

Official implementation references consulted October 30, 2026: [Next.js installation](https://nextjs.org/docs/app/getting-started/installation), [Next.js TypeScript](https://nextjs.org/docs/app/api-reference/config/typescript), [FastAPI server](https://fastapi.tiangolo.com/deployment/manually/), [Psycopg installation](https://www.psycopg.org/psycopg3/docs/basic/install.html), [LangSmith manual tracing](https://docs.langchain.com/langsmith/annotate-code), [masking controls](https://docs.langchain.com/langsmith/mask-inputs-outputs), [run creation](https://reference.langchain.com/python/langsmith/client/Client/create_run), and [run completion](https://reference.langchain.com/python/langsmith/client/Client/update_run). Package registries supplied current pins; exact LangSmith 0.14.16 source and captured HTTP payloads were also inspected. These references do not prove this account's live cloud integration works.

## D10 — M02 local illustrative shell

The user accepted the M01 check and directed the next milestone with “the check passd- move to next milestone”; observed October 30, 2026 at 23:50:05 America/New_York. M02 alone is authorized. The existing PRD is the design contract; [design reference](design-reference.md) records builder-selected provisional tokens because the original images remain unavailable.

Use the installed React/Next.js versions, a typed pure reducer, in-memory route-shared state, and native dialog. No added dependencies, server schema, provider calls, or new paid resources. A separate `codex/m02` branch in the existing project preserves the learner's local setup. M01 remains at `/diagnostics` outside primary navigation.

All examples use `demo-` IDs and exact illustrative labels. They assert no biological association, numerical effect, participant count, or independence. Editing scope invalidates the preview; editing a brief preserves its immutable illustrative provenance, draft status, and blocked export. No real export path is implemented. Gene/disease inputs configure this local preview; the backend environment settings remain separate until real workflow integration.

Desktop/narrow-width and actual keyboard acceptance were completed October 31, 2026 using native Chrome (1440 px flow) and Safari (390 px flow and final focus regression). Initially unavailable browser windows and later stale Chrome observations were tooling limitations, not inferred application passes. Script-free QA pages in ignored `.local/qa-preview` supplied fixed-size iframes; they are temporary loopback-only testing aids, not another product screen or deployed service.

The source drawer explicitly cycles its two buttons on every Tab/Shift+Tab. This fixes the observed browser-toolbar escape and accommodates Safari's preference to skip buttons; Escape and return-to-opener focus remain intact. No new dependency is needed. The final handler was checked in Safari; Chrome's earlier boundary-only revision was checked before its control connection stalled.

The user subsequently wrote “i understand M02 - continue to M03”. M02 is approved; M03 alone is authorized.

## D11 — M03 permitted source ingestion

The approved PRD defines this milestone. HSD17B13/metabolic liver disease remain configurable starting values. The first source is P06, Paternostro et al. (2021), DOI `10.1007/s12072-021-10200-y`, selected because its publisher and Europe PMC XML explicitly record CC BY 4.0. The original five candidates are not silently treated as acquired. See [source notes](m03-source-notes.md) for attribution, bounded publication-status checks, and limitations.

Use the existing PostgreSQL and ignored local `data/artifacts` store, plus one local worker. New direct dependencies are pinned: `langchain-core==1.7.3`, `defusedxml==0.7.1`, `pypdf==6.21.4`, and `python-multipart==0.0.32`. LangChain loaders produce structural documents; JATS XML is preferred for the first paper, while readable PDF is supported. No OCR, model calls, new cloud resources, or paid setup are added.

The worker acquires, parses, and publishes immutable versions. A database advisory lock permits one worker; process death releases ownership, and a replacement resumes durable checkpoints. At most three attempts are allowed, with explicit retry for eligible failures. Completed source publication is not rolled back by a tracing outage. A crash after publication but before trace delivery can leave `pending`; telemetry is not automatically replayed in M03. Local job events remain available for inspection.

SHA-256 identifies exact artifact bytes; DOI/PMID/PMCID or an explicit canonical URL help associate document identity. A generic acquisition URL is not assumed to be a unique paper identity. Submitted and extracted metadata remain separate. Conflicts and uncertain rights require review; quarantined results cannot satisfy a successful repeat import. Abstract-only or identifier-only input cannot downgrade an already acquired full-text version. Identity labels describe recorded source identity, never scientific validation.

The original XML/PDF, extracted text, normalized text, structured parse, metadata revision and source spans have separate immutable records. Offsets refer to the exact extracted-text artifact; normalization never rewrites its raw passage. XML sections/paragraph IDs are used where available. Page numbers are not invented. Tables retain structure and warnings; complex tables are excluded from quantitative extraction. Linked supplements are recorded but not fetched.

Intake requires public-content confirmation and recorded reuse evidence before acquiring text. URL acquisition uses an exact HTTPS host allowlist, public-IP validation and pinned connections, bounded redirects/time/bytes, and verified certificates. Parsing runs in a separate process with resource bounds and no provider credentials. This is a trusted local workspace, not an externally hosted authenticated service.

The real Library and its source drawer use persistent UUID records. The M02 examples remain in a separately labeled disclosure, with `demo-` IDs and blocked export. Real papers do not yet enter Question, Evidence, or Brief. Indexing stays `not_started`. M04 chunking is described in D12; retrieval/generation have not begun.

### M03 paper-link refinement

The learner selected paper links and clarified that pasting must automatically fill fields, including available license evidence. Add a 600 ms automatic lookup, explicit progress/errors, editable citation title/authors/year, and detected identifiers/rights tied to the selected source. Manual direct-file/PDF/abstract/identifier intake remains secondary. Citation-only saving is explicit.

Recognized identifiers are resolved through fixed Europe PMC endpoints using bounded HTTPS requests (12 seconds each for metadata and candidate XML, no redirects, 2 MB/8 MB limits). Submitted links are not crawled. The lookup stores a workspace-scoped immutable snapshot expiring after 30 minutes; imports validate its identity/source/rights binding. The acquired XML still determines actual text coverage and observed rights. Known license evidence is retained even if no full-text body exists. Unknown permission is never filled with a guessed license, and confirmation checkboxes start unchecked.

Lookup snapshot provenance stays with the import job and any newly published version. Exact-content reuse preserves the existing immutable version instead of rewriting it with a new lookup. Lookup does not independently establish correction/retraction status. No paid service, model call or new credential is required, and gene/disease scope remains configurable.

## D12 — M04 source-preserving chunk snapshots

The learner explicitly directed M04. The approved baseline is 500 actual body tokens with up to 75 overlap inside a contiguous section. Use pinned `tiktoken==0.14.0` and `cl100k_base`, the encoding documented for the planned embedding model. [Official embedding guide](https://developers.openai.com/api/docs/guides/embeddings), [pinned tokenizer source](https://github.com/openai/tiktoken/blob/0.14.0/tiktoken/core.py).

A small custom recursive splitter carries Unicode code-point offsets directly through paragraph/sentence/word/character boundaries. Exact final strings are counted, including overlap; source locations are not rediscovered with substring search. Generated separators are explicitly separate from quotations. The title/section-plus-body input has its own count/hash and an 8,191-token limit. Tokenization is local after the public vocabulary is cached; no embedding or model request is made.

The new parser `m04-parser-v1` records explicit leading table headers and marks nested tables complex. Existing source versions remain unchanged. Safe table chunks contain complete rows and repeat known headers; repeated headers must fit the overlap budget as well as the total chunk budget. Unknown, complex, oversized or ambiguous structures require review. Caption/footnote chunks keep the parent table identity and any quantitative restriction. These conservative choices are recorded in the configuration policy and [design](superpowers/specs/2026-10-31-m04-design.md).

PostgreSQL stores immutable chunk sets and chunks, scoped to workspace/document/version. Same source/settings reuse the full snapshot; new settings create a separate snapshot. Verify artifact hashes, source ranges, complete included-span coverage, chunk reconstruction and actual counts before atomic publication. The preview uses fixed local routes and validates response identity, configuration, pagination and Unicode source excerpts. Source sets are not retrieval-ready corpus snapshots; indexing remains `not_started`.

The initial boundary comparison is limited to text coverage, boundary behavior and repetition. It does not establish retrieval quality or optimal parameters. M04 awaits learner review; M05 requires explicit understanding confirmation and approval. Gene/disease remain configurable and are not used to hardcode the splitter.


## D13 — M05 dense-only passage diagnostics

The learner said “done - lets move to the next milestone” after the M04 checks. Treat this as acceptance and explicit M05 authorization, without inventing a separate verbatim understanding statement. No M06 authorization. The pre-change explanation and approved PRD define the design; [spec](superpowers/specs/2026-10-31-m05-design.md) and [plan](superpowers/plans/2026-10-31-m05.md) record implementation decisions.

Use one fixed OpenAI embedding configuration: text-embedding-3-small, explicit 1536 dimensions, cosine Pinecone index, normalization m05-input-v1 (line endings and outer trim). Preserve M04 original text/input/hashes. Cache by workspace/normalized-input/config; validate finite nonboolean, nonzero vectors at all boundaries. Canonical source text stays in PostgreSQL/artifacts; Pinecone receives vectors and bounded metadata. Generation, lexical retrieval and hybrid readiness remain unavailable.

Freeze source versions, metadata revisions, chunk sets and embedding/index generation. Each snapshot gets a trusted workspace/generation namespace. Reconcile expected IDs, exact metadata, finite dimensions, float32-compatible values and namespace count before dense_ready. Current safety eligibility and canonical membership are revalidated for every new/cached search and ready snapshot status/list refresh. A newly ineligible snapshot returns `revoked` without rewriting its frozen membership. Changed settings do not replace older snapshots or index entries. One workspace operation is serialized, a deliberately stricter bound than the provisional two-review-run limit.

Use bounded httpx 0.28.1 REST adapters (already locked transitively, now an explicit runtime dependency). Pinecone API 2026-07 uses schema.fields._values for a classic dense index; managed AWS us-east-1 OnDemand uses the selected classic-index configuration. This configuration alone does not establish the account plan or its quota. Validation does not create an index. An explicit operator setup command can create one. The learner later approved `human-genetics-m05-dense` in the existing paid project for the bounded acceptance test; the original incompatible index, plan and subscription were preserved. No automatic creation or upgrade occurs. The strict regional validation may reject otherwise compatible indexes elsewhere; preserve this disclosed limit for this learning setup.

OpenAI input rate is versioned at USD 0.02/million tokens, checked 2026-10-31; Pinecone/storage costs remain unknown and totals partial. Reserve embedding cost before calls; daily USD 5, query USD 0.25, indexing USD 1 admission thresholds. M05 additionally caps selections at 20 documents / 5,000 chunks / 500,000 tokens, query 2,000 characters / 1,000 tokens. Uncertain embedding charges remain reserved; embeddings are never automatically retried. Explicit indexing attempts max 3; completed cached vectors survive retries. Whole-operation targets are 120 seconds indexing / 30 seconds search; requests are bounded, with a documented single blocking-I/O overrun possibility. Search proxy/controller limits are 65 seconds / 70 seconds.

Root and stage cloud traces allowlist IDs, fixed configuration, counts, usage and timing. Full questions/passages/provider bodies are excluded; local audit persists independently. Cached result screens identify the original search's accounting rather than implying those calls were made again. Review corrected transport stream/decompression/error bounds, revocation races and real-versus-illustrative screen labeling.

The learner explicitly approved **“Approve this existing-plan setup and test”** after the separate compatible index, 46-chunk/two-question exercise and possible usage/storage charges were explained. This is an exception for the existing paid project, not a plan change, new subscription or M06 authorization. The earlier question about finding an index name was answered by distinguishing its short name from its host address.

The live exercise passed: 46 reconciled chunks, 40 canonically matched scoped candidates for each question, snapshot/query reuse and completed read-back of all three root traces with five children each. Original embedding work totalled four calls and 10,093 tokens, estimated at USD 0.00020186 for embeddings only. The final replay was cached; displayed usage belongs to the original operations. The first verification stopped at its trace check; the later complete rerun passed, and the earlier cause is unproven.

Manual inspection found useful direct HSD17B13 Results text at rank 3 for both questions, with mixed Discussion, genotyping or PNPLA3-heavy material above it. This establishes a bounded relevance observation, not scientific support or retrieval quality across a benchmark. Desktop Safari search/source/keyboard checks passed. Final build and 390-pixel Safari checks also passed, as recorded in [progress](progress.md); the M00 generation-model gap and explicit M06 approval gate remain.

Primary references checked 2026-10-31: [OpenAI embeddings/price](https://developers.openai.com/api/docs/models/text-embedding-3-small), [API](https://developers.openai.com/api/reference/resources/embeddings/methods/create), [Pinecone 2026-07 migration](https://docs.pinecone.io/guides/index-data/adopt-the-documents-api), [index creation](https://docs.pinecone.io/guides/index-data/create-an-index), [target by name/host](https://docs.pinecone.io/guides/manage-data/target-an-index).


## D14 — M06 shared-scope hybrid retrieval

The learner said “works- move to next milestone” after M05. This authorizes M06 only. The design reuses the existing dense snapshot through an immutable hybrid wrapper, adds a local PostgreSQL lexical projection, and independently reconciles both before `ready`. M05's `dense_ready` diagnostic remains unchanged. No new dependency, index, service, reranker or generation adapter is added.

Use weighted English title/section/body vectors, a simple-configuration vector and complete exact identifiers. Rank deterministically by distinct exact-identifier count, English `ts_rank_cd`, simple rank, then chunk ID. This PostgreSQL baseline is not BM25. Shared validated filters resolve an exact eligible chunk-ID set in SQL; independently compare that set with canonical metadata, then pass the same IDs to Pinecone before ranking. Unknown reviewed metadata is not inferred from paper text.

RRF uses equal weights, one-based ranks, default k60, branch limits40 and combined limit80. Configurable bounds are documented in the design. A review demonstrated that mathematically equal rank pairs can differ by one floating-point unit; use exact rational comparison internally and serialize ordinary decimal scores. The browser checks the same arithmetic using bounded integer cross-products.

Hybrid query reservations share the existing daily ledger and USD0.25 query threshold. Preparation reads the existing Pinecone records and cached vectors without embeddings or upserts. The live acceptance is bounded to the existing 46 chunks and two cached question vectors, with three logical Pinecone queries plus reconciliation reads. The explicit M06 progression authorizes this necessary use of the existing service. The original prohibition was paid-service setup; no new paid resource, plan or subscription is created. Arbitrary re-embedding remains outside this check.

The learner checkout stays on a dedicated local milestone branch to preserve existing artifacts and private configuration. The approved PRD plus explicit progression supplies the design authorization; routine builder choices are recorded in the spec. Disjoint implementation tasks run in parallel, while database tests run serially. These choices cost local rework if wrong; nothing is pushed, deployed, or merged automatically.


M06 final evidence (November 1): 555 full backend tests plus 2 later focused trace-helper checks, 120 web tests, typecheck/build, all scoped reviews and bounded live/browser checks passed. The local audit now has a strict safe projection separate from result content. Shared uncertain embedding reservations also block accidental resends across M05 and M06. Exact HGVS parsing, full-text response validation and late-status invalidation were corrected under regression tests.

The initial LangSmith read-back hit HTTP 429. The acceptance helper now reads its 35 expected records in one batch and fails without immediate application retries; the complete live rerun passed. Original nonempty searches reported one Pinecone read unit each; cached replay reports those original units. The preflight ledger was already 6 calls / 17,797 tokens and remained unchanged. The earlier M05 four-call exercise remains a historical observation, not the current ledger total.

Manual review found the direct target Results passage fell from dense rank 3 to fused ranks 11/10. This baseline admits title/keyword and administrative matches, so no relevance improvement is claimed. Keep the approved M06 settings for this lesson and record the limitation; do not silently expand into M07. The learner has not yet confirmed M06 understanding or authorized M07. The local branch is preserved without push, merge or deployment.

## D15 — Temporary through-M10 authority and resolved M00 check

The November 1, 2026 user instruction explicitly replaces individual milestone explanation/understanding/approval gates for this batch with autonomous sequential implementation and verification through M10. It does not authorize M11, deployment, publication, stack changes or deferred features. Earlier restricted-authority statements remain historical. Status for this work is agent-verified, not human-approved. Existing local checkout/private setup is preserved on `codex/through-m10` from `ebc9420`.

M00's distinct two-case selected-model smoke now ran on the configured account using the documented snapshot `gpt-5.4-mini-2026-03-17`. Both answers met the source-bound criteria; actual token cost estimate USD 0.00064125. The original checker false rejection and saved-output revalidation are retained in `m00-verification.json` and `evaluation-plan.md`. The selected generation model is now pinned to that verified snapshot; no model upgrade or paid fallback occurred. Later generation admission must include the M00 local reservation/report in addition to the embedding ledger. The approved run/day limits remain USD0.25/USD5. Fixed service charges remain excluded and total costs partial.

Official model and strict-output references rechecked November 1, 2026: https://developers.openai.com/api/docs/models/gpt-5.4-mini and https://developers.openai.com/api/docs/guides/structured-outputs .

## D16 — M07 bounded rerank and inspectable context

Pin Pinecone bge-reranker-v2-m3/API2026-07/truncateNONE, verified November1 at USD0.002/request. Preserve30 fused canonical candidates, accept up to10 returned indices, select up to8 intact chunks/max2 per document/6000 actual evidence tokens. Provider text never becomes evidence. Selection/ranks are revalidated on saved reads against current eligible canonical scope. Fallback retains fused order and null rerank scores with warning. No automatic retry; ambiguous calls keep their reservation. Shared daily admission includes embeddings, context and M00 generation costs.

A reviewer required local stage history independent of LangSmith. Context audits now persist safe IDs/configuration/counts/usage/stage status and times, before egress and after completion/failure; no question/source/provider error in audit. Old prepatch contexts are preserved without fabricated backfill. Actual development calls cost USD0.006 with no new embeddings. Scores establish relevance only; exact target Results ranked5 and was excluded by document diversity budget. Keep the agreed bound and disclose the outcome.

## D17 — M08 source-grounded draft verification

Use the pinned M00 model for bounded extraction, draft, independent support, and at most one repair/recheck (fivecallsmaximum), with durable reservations/history and shared budgets. Server-owned IDs and canonical selected mappings determine citations and metadata; source text is untrusted data. Local background tasks are intentionally pre-LangGraph; restart never silently repeats paid stages.

Live failures showed that a separate model checker can accept invented study relationships and a variant identifier absent from the quote. M08 therefore supports only verbatim claim wording within every attached quote, and its semantic checker sees only the complete already selected mapping regions to assess negation/qualifiers. Paraphrases and identity/count assertions without curated basis remain unresolved. Old supported classifications that fail current checks are blocked from display; stored revisions are not changed. This narrower capability is explicit in the UI.

The original specific-variant/fibrosis positive-case assumption exceeded the selected Discussion evidence. Preserve the failed cases; use a declared narrow answerable development question for the source-grounded positive check and retain the actual pediatric-treatment abstention. No held-out evaluation or benchmark claim follows. Final evidence/tests/manual reviews are in m08-verification.json. User batch authorization replaces the original per-milestone approval gate throughM10 only.

## D18 — M09 immutable identity and count provenance

PostgreSQL is authoritative for stable study, analysis, cohort, cohort-use and relationship identities. Explicit reviews append revisions; dataset locking and expected revisions prevent silent stale edits. Counts use scoped ID sets from an immutable registry snapshot, never search rows, sample-size arithmetic or absent overlap edges. Real eligible identities require explicit local human attestation; agent assessment does not impersonate a human or enter identified-study totals. The UI labels human attestation as unauthenticated and not expert approval.

Old drafts retain unassessed creation provenance. New draft admission atomically pins its registry snapshot/count sidecar and hash; explicit later reassessment is a distinct artifact. Corpus snapshot IDs and registry snapshot IDs are separate. Fixed illustrative datasets use synthetic cited propositions and a fixture actor, isolated from research. The separate count validator accepts only exact server-rendered statements with their exact summary IDs; M08 scientific count claims remain unresolved and M12 export remains deferred.

Read-only registry GET never writes registry history or calls providers. It preserves inherited source-withdrawal invalidation of retrieval eligibility/caches. Aggregate capacities200 records/assertions/reviews prevent unbounded views; a write beyond capacity is rejected before mutation. Native M09 checks were unavailable and are explicitly untested under the user's tools-allow exception; HTTP/automated checks are not presented as visual verification.

## D19 — M10 derived graph, immutable queries and honest availability

PostgreSQL remains authoritative. A revisioned transactional outbox builds snapshot-isolated Neo4j projections from scoped, reviewed records and all their cited assertions. Exact actual node/edge rows and source eligibility are rechecked before readiness; a graph's own metadata hash is insufficient. Explicit preparation starts one bounded local worker; advisory ownership and a three-attempt lifetime budget support interrupted recovery without M11 orchestration.

The three fixed templates are parameterized, at most two hops,100 nodes and200 edges. Shared resources, membership and paths never create new scientific overlap assertions. Every result retains null independent-study/participant totals, safe_to_sum:false and unassessed global overlap. Positive demonstration edges use only isolated synthetic fixtures. Real human review is an explicit user action, not performed by the agent.

Explicit queries save immutable PostgreSQL sidecars with exact basis, bounds, graph rows and source/review provenance. Keyed repeats return that artifact; history can be inspected during graph outage, visibly separate from current readiness. Stale basis and truncation remain explicit. History is limited to200 query artifacts per assessment and20 displayed summaries, with exact-ID access and an omission warning.

Use the fixed-stack official local Neo4j Community2026.10.1 and Python driver6.4.1. Private project credentials/data are retained, auth stays enabled, only loopback ports are enabled, and usage/Bolt/Fleet telemetry/discovery are disabled. No hosted service, system service, deployment or publication. The helper is macOS-specific and refuses ambiguous process ownership or symlinks. Its memory settings bound heap/page cache, not total RSS or disk.

Application operations have a cooperative30-second budget across bounded SQL/locks/driver calls; the web shares one35-second deadline across body and proxy. This is not hard real-time cancellation of arbitrary runtime stalls. Native UI remained unavailable after the production restart, so actual HTTP/Bolt and automated UI contracts are recorded separately from untested visual/keyboard/hydration checks. The user's tools-allow exception applies; no human approval or learner understanding is inferred. Stop after M10.

## D20 — Expanded autonomous authorization through M14

On November 3, 2026 the user explicitly authorized the remaining milestones through M14 without individual permission pauses and required review after every milestone. This replaces the historical M10 stop and approval gates for this batch only. Proceed M11→M12→M13→M14 after each required verification/review; stop before M15. Preserve fixed stack, source/count/citation safeguards, approved variable budgets, private local state and synthetic labeling. No human approval, publication or deployment is inferred.

Keep the existing project checkout and private assets per D14, on new local branch codex/through-m14 from bcc9941. Read-only baseline audit confirms M11 is first incomplete; actual saved draft/registry/graph readbacks pass. Native Chrome is available again on November3, allowing actual UI checks in this batch; prior November1 unavailable checks remain historical, not retroactively passed. Optional fresh-user/human-scientific evaluation must be labeled unperformed when no human supplies it; agent review cannot impersonate that evidence.

## D21 — M12 conservative brief verification and local artifacts

A brief preserves the exact M11 run and original study/count basis. Editing creates an immutable revision with draft status. M12 rechecks canonical sources/counts and exact previously supported claim wording; it does not perform fresh semantic review or spend additional provider budget. New wording and nonempty notes remain unresolved until a new source review supports them. Unchecked model-generated limitations/conflicts/questions/claim-or-evidence notes also block verified export, except exact trusted server notices. Citation rationale is not exported as scientific evidence. This conservative restriction is explicit in controls, docs and artifact limitations.

All eight sections, references and counts are server-rendered. Original included-context counts retain that scope; separately compute selected evidence and cited-document counts without implying independent studies/participants. Human review is explicit local attestation bound to an exact passed revision/check; agents do not submit it for real research. Its free-form reason is not unchecked verified narrative.

Export Markdown and JSON locally with exact immutable provenance/checksums. Keep Markdown deterministic for the same revision/mode/check basis so separately requested manifests match it. PostgreSQL stores export payloads; no new stack component, PDF export, publication or deployment. Complete source dependency locks and proactive removal purge protect saved revisions/review notes/export content; old downloaded copies outside the application cannot be recalled.

An explicit resolve-or-retire operation repairs ambiguous brief saves without persisting scientific prose in browser storage. The original idempotency-key lock serializes its committed identity receipt or a permanent key tombstone; late original requests cannot publish after retirement. An absent read-only lookup alone cannot safely authorize a replacement. Resolution never submits a new scientific operation or restores withdrawn content. No real M12 operation preceded the added body-digest field; historical development keys without it fail closed.

## D22 — M13 frozen provisional evaluation and withheld release

Evaluate the only ready original P06 source/parser version at500/75 and300/50 with fixed provider/ranking/context settings. Preserve newer source versions and unrelated pending indexing. A targeted index processor is the minimal production change; evaluation scripts reuse canonical APIs and budgets. Freeze20development/10held-out questions, exact source relevance intervals and metric definitions before measuring. Original M00questions and known prior demonstrations remain development material; held-out wording does not imply unseen biology or independent papers.

No human gold labels or fresh-user assessment have been supplied. Agent-curated and independently agent-reviewed labels remain provisional diagnostics, and the paper MVP release is explicitly withheld under PRD13/M13. Measure all four rankings from the same60retrieval/context executions; run all30questions once through baseline M11 plus two declared development repetitions. Cache/empty/status groups, partial costs, failure denominators and sample sizes remain explicit. Do not claim human citation support, faithfulness, usefulness, independence, or a latency percentile from an undersized group. Preserve0.25USD/run and5USD/day, with an additional2USD incremental batch stop. No new provider/model, external publication, deployment or M15work.


M13 outcome: retain the 500/75 default. Baseline reranked passage recall is 1.0 and selected-context recall is 0.8636364; the alternative reranked recall is 0.8484848, below the unchanged 0.85 target. These one-paper provisional values do not justify a general superiority claim. Preserve all 32 generation observations: 31 completed, one safely failed citation-identity verification, and eleven agent-observed completeness failures. No held-out resampling or scientific tuning occurred. Release remains withheld for measured quality/latency limitations and unperformed human/fresh-user gates. The 31 completed mixed workflow observations permit descriptive conditional latency statistics; the 29 completed first-pass questions do not meet the declared percentile minimum.


## D23 — M14 operator-only MCP diagnostic

Use the existing Python/httpx stack and an opt-in local command to verify the official HTTPS data MCP. Keep endpoint, protocol and three used tool/schema contracts fixed and versioned; changed contracts stop for review. A product route/UI adds no required M14 capability and is deferred with workflow integration to M15. The operator command preserves local wire artifacts, field locators and completeness, while paper answers/briefs/counts remain unchanged and enrichment remains disabled. Local diagnostic audit does not claim a cloud workflow stage.

Choose the explicitly returned phenotype EFO_1001248, source label “non-alcoholic fatty liver,” for this diagnostic. It is not silently equated with the broader project disease label or treated as human scientific mapping approval. Bound calls at six, evidence pages at two and rows at ten per page (twenty total), below the PRD maxima. Unknown service pricing remains unknown. Page-one evidence must survive a page-two failure as partial. Do not infer a data release from server version; retain only supplied release fields. User authorization covers these routine choices and stops before M15.


M14 verification confirms the production adapter and operator CLI against the official data endpoint: one fresh run used five tool calls and eight HTTP requests and retained twenty of 232 evidence records with an explicit two-page cap. Scope remained HSD17B13 / EFO_1001248, supplied data release `{year:"26", month:"09", iteration:null}`. Separate offline replay and a raw SSE score-field inspection passed. These observations establish a bounded contract diagnostic, not exhaustive coverage or scientific validity.

The deadline is a ninety-second aggregate admission/network/finalization budget. Received-receipt persistence, projection and cleanup are not asynchronously interrupted; finalization expiry preserves validated rows as partial/unavailable, and cleanup may outlast the deadline. A submitted-but-unsent intent remains a local rejection without an invented HTTP response or tool count. Replay validates exact JSON types/hashes, finalization proof state/counters and the expected local workspace. No new dependency, API/UI/database/workflow change, deployment, cloud diagnostic trace or enrichment was added. M13 release remains withheld and the authorized batch stops before M15.


## D24 — Final milestones and separate scientific acceptance

On November 19 the user authorized completion through M16 after approving the four-screen design, then explicitly kept scientific validation pending. The configured checkout remains on a local branch; no deployment or publication is implied. M15 optional context uses an immutable separate source basis and cannot change paper counts. The exact phenotype label and partial coverage remain visible. New generation can produce different draft-only limitations even with the same question; retain those outcomes rather than rerun until a preferred answer appears.

The existing Next.js dependency was minimally patched to 16.4.5 after its security advisory blocked the build. No new dependency or service was introduced. A sleeping laptop caused correct absolute-deadline failures in nine tests; only those tests were rerun awake, with the original evidence retained. Test fixtures and production clocks were not weakened.

M16 includes a supported source-withdrawal and cleanup operation because SQL-only removed-state fixtures did not satisfy the PRD's Library removal requirement or direct-source withholding. Cleanup status must distinguish immediate ineligibility from verified storage deletion and shared retention. Existing user sources and frozen evaluation data are outside disposable acceptance cleanup.

## November 22 — Finish the PRD engineering gaps

The user asked to check readiness and then instructed “complete it.” Continue the approved M15–M16 work in the configured `codex/through-m16` checkout; no new service or deployment is implied. Keep the earlier explicit choice to leave scientific validation pending.

Add the PRD's missing append-only metadata correction path and structured variant/study-type filters. Preserve historical request hashes when the new filters are inactive. A correction invalidates current use of affected snapshots without physically erasing saved provenance; an actual source withdrawal retains its separate purge semantics. Distinct-byte reimports must preserve an explicit corrected head instead of silently resetting publication notices or annotations.

The later approved four-screen design places exact source selection in Question. Update the PRD to describe that placement rather than introducing a second independent selection state in Library. Human scientific scores, fresh-user acceptance and final human acceptance are not inferred from technical completion. The frozen one-paper evaluation and its completeness/latency shortfalls remain unchanged.

Move clean setup, artifact audit and isolated end-to-end acceptance helpers into `scripts/`. Keep live raw reports in ignored owner-only files. Require explicit execution, bounded existing budgets and no automatic replay of an uncertain provider operation. Record actual citation denominators; a zero-citation result cannot certify the citation walkthrough, even if cleanup succeeds.

Complete the original Library filters for publication year, source type and human/nonhuman/unknown population. Apply them with search and import status before pagination. Replace the placeholder indexing label with recorded readiness for the whole current snapshot, and retain the last successfully indexed version separately. Do not rewrite immutable chunk-set creation provenance to display a current status. Source selection continues to use prepared snapshots in Question; no collection classifications are inferred from a page of documents.
