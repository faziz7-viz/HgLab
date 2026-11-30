# Human Genetics Evidence Lab

## Product requirements and incremental build guide

**Version:** 1.4

**Date:** October 30, 2026; implementation reconciliation November 22, 2026; problem statement and saved-paper experience refined November 30, 2026

**Status:** Local implementation through M16 is complete. Automated verification and clean installation passed on November 22; final Library/metadata visual and keyboard checks passed in Safari on November 24. Fresh live acceptance remains blocked at public-source acquisition. Scientific validation and product release remain pending.

**Suggested repository location:** `docs/PRD.md`  
**Initial research focus:** HSD17B13 and metabolic liver disease  
**Intended builder:** A learner building in VS Code with Codex, one milestone at a time

**Mandatory progression rule:** Complete and test each milestone, explain it until the learner confirms understanding, and obtain explicit user approval before beginning the next milestone. Passing tests alone is not approval.

Human Genetics Evidence Lab helps a researcher turn a bounded collection of public papers into an inspectable evidence brief. The researcher can see which passage supports each claim, what remains uncertain, and whether apparently separate findings may reuse participants or cohorts. The product is a research evidence workspace, not a clinical decision system or an automated target-validation verdict.

The core problem is keeping a research collection available for repeated, source-based questions. A chat has a limited working context, and including a large collection or a long conversation does not ensure every relevant detail will be used. Researchers should not need to paste the same papers into each conversation. They need a saved library they can question again, with cited support and clear gaps. This problem is about reusable source context, not an assumption that papers are too difficult to read.

The product promise in plain language is: **“Save your papers. Ask new questions. Check the cited text.”** RAG means **Retrieval Augmented Generation**. Ingestion and indexing prepare source text and searchable passages; retrieval selects relevant passages for each question; generation drafts an answer from that bounded evidence. Preparation is reused while the source versions and processing settings remain unchanged. New or changed sources or settings can require preparation again. The app does not depend on keeping the entire paper collection in one chat window, but it does not guarantee complete retrieval, freedom from hallucinations or an end to all context degradation.

The first release follows four approved screens: **Library → Question → Evidence Workspace → Brief**, using the approved ivory, black, and coral visual direction. The first complete workflow uses public papers. Official Open Targets MCP enrichment follows only after the paper workflow passes its evidence-quality gates.

This PRD specifies product behavior, architecture, data contracts, evaluation, and a sequence of small build milestones. Actual implementation and verification are recorded in [progress](progress.md) and the milestone evidence files. Proposed API/object examples below describe the contract intent; the current wire contracts and generated API schema give exact request fields.

The [later approved four-screen design](superpowers/specs/2026-11-19-m15-m16-design.md) places exact source selection and snapshot preparation in **Question**. Library supplies source intake, inspection and metadata review. The source-selection acceptance below applies to that Question boundary. That design calls for actual documents without invented collection classifications; prepared source snapshots provide the implemented corpus boundary, and separate collection management is not implemented. These decisions reconcile the original screen placement and collection wording without weakening source, count or release requirements. The user's November 22 completion instruction authorizes the remaining engineering work; their earlier choice to keep scientific validation pending remains in force.

### Reading map

1. [Decisions and boundaries](#1-decisions-and-boundaries)
2. [Users, outcomes, and scope](#2-users-outcomes-and-scope)
3. [Four-screen experience](#3-four-screen-experience)
4. [Evidence and counting rules](#4-evidence-and-counting-rules)
5. [Architecture and ownership](#5-architecture-and-ownership)
6. [Paper ingestion and chunking](#6-paper-ingestion-and-chunking)
7. [Retrieval and reranking](#7-retrieval-and-reranking)
8. [Structured synthesis and workflow](#8-structured-synthesis-and-workflow)
9. [Data schemas](#9-data-schemas)
10. [API contracts](#10-api-contracts)
11. [Official Open Targets MCP](#11-official-open-targets-mcp)
12. [Tracing, privacy, and cost](#12-tracing-privacy-and-cost)
13. [Evaluation and release gates](#13-evaluation-and-release-gates)
14. [Proposed repository structure](#14-proposed-repository-structure)
15. [Milestones and learning goals](#15-milestones-and-learning-goals)
16. [VS Code and Codex prompts](#16-vs-code-and-codex-prompts)
17. [Risks and decision checkpoints](#17-risks-and-decision-checkpoints)
18. [Sources and course references](#18-sources-and-course-references)

## 1. Decisions and boundaries

### 1.1 Fixed decisions from the current brief

| Area | Required decision |
| --- | --- |
| Product | Human Genetics Evidence Lab; HSD17B13 and metabolic liver disease first |
| Experience | Library, Question, Evidence Workspace, Brief; preserve the approved ivory/black/coral direction |
| Source order | Public papers first; official Open Targets MCP after the paper workflow works |
| Frontend | Next.js and React; TypeScript is the proposed implementation default |
| Backend | FastAPI and Python |
| RAG components | LangChain for document and retrieval components; LangGraph for explicit stateful workflow |
| Embeddings | OpenAI `text-embedding-3-small`, exactly **1536 dimensions** |
| Dense search | Pinecone, externally generated dense vectors |
| Lexical search | PostgreSQL full-text search |
| Retrieval | Metadata filtering on both branches, reciprocal rank fusion (RRF), then reranking |
| Graph | Neo4j for studies, analyses, cohorts, and overlap relationships |
| Observability | LangSmith from the first runnable milestone |
| Initial chunking | Structure-aware recursive splitting, **500-token target/maximum text budget, 75-token overlap target**; configurable and evaluated |
| Evidence principles | Source traceability, explicit uncertainty, citation verification, defensible counting, visible cohort overlap |
| Deferred | Mem0, ElevenLabs, voice, and persistent cross-session conversational memory |

The OpenAI documentation confirms the default 1536-dimensional output for the selected model. Explicitly set and validate this dimension throughout the pipeline. [OpenAI embeddings guide](https://developers.openai.com/api/docs/guides/embeddings)

### 1.2 Proposed defaults, not additional prior approvals

Start as a single-user, local research application with one workspace and a curated corpus. Keep `workspace_id` in contracts from the start, but do not implement teams, invitations, billing, or enterprise authentication in the learning MVP. Bind local services to loopback; external hosting requires the authentication and isolation gate in Section 12.

Use PostgreSQL as the authoritative record store, a managed Pinecone index for dense search, a local Neo4j development instance, and a local file store for permitted source artifacts. Prefer a PostgreSQL-backed ingestion queue/outbox and one worker before adding another queue service. Export the first brief as Markdown plus a structured JSON evidence manifest. PDF export is optional later work.

Use an OpenAI generation model behind a configurable adapter. The user has selected the embedding model, not the answer-generation model. Choose and record the generation model during M00 using account availability, structured-output support, a small grounded-answer test, and budget. Use Pinecone-hosted reranking as the proposed initial provider; select and pin a currently supported reranker at M07. These model IDs are explicit decision checkpoints, not permission to silently change the approved stack.

All retrieval counts, latency targets, evaluation thresholds, and cost limits in this PRD are initial product targets, not measured results. All synthetic examples must display **“Illustrative — not research evidence.”**

### 1.3 Context and design fidelity

The accessible reference conversation confirms the user's Pinecone, Neo4j, OpenAI embedding, chunking, and Week 2 learning requests. Its assistant responses are placeholders, and the four approved screen images are not present in the accessible reference. Therefore the current brief governs the decisions. Do not claim exact pixel matching or invent prior approvals for particular layouts, fonts, or color values. At M02, use approved images if available; otherwise label visual details as proposed and preserve the four-screen structure and palette.

The actual Gen Academy Week 2 deck and project handout were found and reviewed for learning alignment. Course objectives and this product's implementation choices remain distinct; course references are listed in Section 18.

## 2. Users, outcomes, and scope

### 2.1 Primary user and job

The primary user is a researcher or scientifically literate learner reviewing human genetic evidence for a target–disease question. They need to understand the supporting findings, the limitations of those findings, and what further review would change their confidence.

**Core job:** “Given this selected literature, help me assess the human genetic evidence concerning HSD17B13 and metabolic liver disease, with inspectable sources and clear limits on independence, phenotype relevance, and interpretation.”

**Repeated-use job:** “Keep my prepared papers available so I can ask another question without uploading them again, and show the source text behind supported points or say when the available evidence is insufficient.” A researcher may ask a question at any time while the local application and required services are running; the saved corpus may not support an answer to every question. This is persistent source storage, not persistent conversational memory.

**Illustrative research questions, not claims of evidence:**

- What human genetic findings in my selected sources address HSD17B13 and the specified liver phenotype?
- Which findings differ by ancestry, phenotype definition, analysis method, or variant class?
- Which publications may reuse a cohort, and what can actually be said about independent replication?
- Which statements remain unsupported by this corpus, and which sources should be reviewed next?

The learner is also a user. Each milestone must make one RAG or agent-workflow concept observable and testable, rather than hiding it inside an opaque end-to-end agent.

### 2.2 Release scope

| Release boundary | Included | Excluded |
| --- | --- | --- |
| Paper MVP, through M13 | Curated public papers; reviewed metadata; hybrid retrieval; source-linked evidence; graph-assisted overlap review; draft and verified briefs; evaluation report | Automatic systematic review claims; unrestricted crawling; private clinical data |
| Enriched release, through M16 | Official Open Targets MCP with separate provenance, bounded tool calls, cross-source reconciliation, final hardening | Treating database associations as new independent studies; bulk harvesting through MCP |
| Later consideration | Other targets/diseases, stronger authentication, larger corpus, optional PDF export | Mem0 and ElevenLabs remain deferred unless separately requested |

Do not implement clinical recommendations, diagnosis, individual risk prediction, patient-level analysis, automatic meta-analysis, therapeutic efficacy claims, autonomous literature publication, or automated communications to other people.

### 2.3 Product success

A user can select a corpus, ask a question, inspect the exact supporting passages, identify uncertainty and possible overlap, and export a reproducible brief. Success is measured by the release gates in Section 13. A persuasive answer with untraceable claims is a failed run.

A returning user can reuse prepared source material for another question without repeating ingestion solely because the question changed. The default paper workflow searches all eligible parsed Library sources; explicit filters or a custom saved snapshot may narrow that scope. Supported points retain exact citations. Unresolved claims, incomplete source coverage, optional external context and insufficient-evidence outcomes remain visibly separate from supported findings. Citation presence alone is not proof of scientific correctness.

## 3. Four-screen experience

### 3.1 Shared design rules

Use ivory for the main canvas, black for primary text and structure, and coral for the principal action and selection accents. Use restrained typography, readable line lengths, consistent spacing, clear evidence tables, and quiet borders. Exact tokens must be copied from approved assets where available. If assets remain unavailable, record provisional tokens in a design note; do not present them as approved values.

Use coral sparingly and do not rely on color alone to convey confidence, support, errors, or selection. Provide text labels and icons where appropriate, visible keyboard focus, semantic headings and tables, keyboard-operable drawers, sufficient contrast, and a usable stacked layout on narrow screens. Initial visual review targets are 1440 px desktop and 390 px mobile widths, not fixed-only layouts.

The main navigation has exactly four destinations. Source viewers, filters, provenance details, and learning explanations are drawers or panels within those screens. Provide a restrained “Explain this step” panel linking to the relevant learning concept; do not fill the primary research flow with implementation terminology.

### 3.2 Library

**Purpose:** Establish what the system is allowed to use and what has actually been indexed.

Lead with the reusable-library purpose and a compact three-step guide: save papers, ask questions, check cited text. Provide a prominent real **“Ask your papers”** action to Question, independent of teaching examples. Explain that papers remain saved and that a citation-only record is not searchable paper text. Keep ingestion/indexing terminology in a collapsed plain-language RAG explanation; do not invent readiness or source counts to illustrate the flow.

Show a searchable source list with title, authors, year, source type, stable identifiers, full-text/abstract-only status, review status, ingestion state, and last indexed version. Display document counts labeled as documents. Filters include publication year, source type, human/nonhuman/unknown, and selected collection. A document drawer shows citation metadata, rights/access notes, parser warnings, sections, extraction quality, and source versions.

Primary actions: add a permitted public URL or public PDF, review metadata, select sources, retry a failed ingestion, remove a source, and continue to Question. DOI entry may resolve metadata; it must not imply full text was acquired. Public accessibility alone does not establish reuse rights.

Required states: empty library; upload/import in progress; duplicate detected; metadata conflict; abstract only; unreadable PDF; low-quality extraction; indexed; index synchronization pending; source removed. Failed or partially indexed sources cannot quietly enter an answer.

**Acceptance:** Selecting three document records results in a question scope containing those three eligible document IDs, without counting them as three independent studies. A duplicate upload links to the existing document/version instead of inflating the library.

### 3.3 Question

**Purpose:** Define a bounded, interpretable question before spending retrieval or model budget.

Explain that each new question searches the saved paper text rather than requiring another upload or a growing chat history. Preparation and readiness checks remain explicit; do not imply that all stored records are ready or that every searched paper will be cited. Use familiar wording in the primary path, with technical source-version and retrieval settings available through progressive disclosure.

Show the question field, selected corpus, target/gene scope, phenotype scope, optional variant, ancestry, publication date, study type, and full-text-only controls. Scope chips distinguish explicit filters from suggested search terms. Show source coverage and an estimated cost range when available. “Find an answer” is the primary action for starting an evidence review; cancellation must be available after launch.

HSD17B13 is the initial topic. Preserve disease terms as stated in sources, including historical terminology, and store normalized mappings separately. Do not silently equate broad metabolic liver disease, steatosis, steatohepatitis, fibrosis, cirrhosis, and other outcomes. The user can refine the phenotype; a broad question must produce an explicit breadth limitation.

Before running, expose unresolved entity matches, empty selected corpus, incompatible filters, and missing full text. The system may suggest relaxing a filter but must never do so silently. A natural-language mention of ancestry or a target is not automatically a restrictive filter unless the user confirms it as scope.

**Acceptance:** A question with no eligible sources shows a useful empty state and makes no generation call. The run records the original question, confirmed filters, selected source versions, and any normalization choices.

**Approved implementation refinement:** The [M11 workflow design](superpowers/specs/2026-11-03-m11-design.md) validates snapshot readiness and filter syntax before admission. A valid filter combination that matches no chunks becomes a saved insufficient run with no generation call; there is no separate pre-admission matching-count request. Optional external entity resolution has its own bounded stage and visible unresolved outcome under the later M15 design.

### 3.4 Evidence Workspace

**Purpose:** Let the researcher assess evidence before it becomes a brief.

Lead with the answer, its supported and uncertain points, and an action to open the cited text. Keep **“Ask another question”** available so the researcher can return to the saved Library scope. If retrieved passages do not support a complete answer, show a partial answer or insufficient-evidence outcome without treating missing retrieval results as proof that no relevant finding exists in the literature. Human scientific review and all existing release gates remain required.

**Generated-answer refinement, November 30:** Answer the question with complete, connected sentences in plain language. Supported explanations may faithfully paraphrase the selected evidence; exact quotations belong in the citation drawer. Show small citation controls beside answer points, collapse detailed checking records, and place unsupported points and unanswered questions separately. This changes the generation and verification policy for new runs; saved historical runs keep their original policy and wording. A citation by itself is not evidence that a generated statement is supported.

Use a question-and-scope header, an evidence table or card list, and a source drawer. Evidence rows show a concise finding, source link, gene/variant, phenotype, population, study design, reported effect and uncertainty where present, source coverage, and verification state. Secondary tabs within this screen may show “Evidence”, “Cohorts and overlap”, and “Run details”.

Clicking a citation opens the immutable source version at its section, page/table where available, and highlighted passage. The overlap view shows the studies/analyses/cohorts involved, the evidence for each relationship, and whether overlap is confirmed, possible, or unknown. A shared cohort name alone is a possible relationship until reviewed.

The researcher can include/exclude evidence with a reason, correct extracted metadata, mark an assertion as reviewed, inspect retrieval provenance, and create a brief. Corrections are append-only revisions that invalidate dependent verification; they must not silently rewrite a previous run.

**Approved implementation refinement:** The [M12 Brief design](superpowers/specs/2026-11-04-m12-design.md) records ordered original-claim selections, edited wording and explicitly unverified document-level notes. It does not implement a separate reason field for every inclusion or exclusion. Registry assertion reviews retain their own reasons; source metadata corrections retain a revision and correction reason. Human review is recorded only when actually supplied.

Required states: retrieving; verifying; ready; partially supported; conflicting findings; no relevant evidence; degraded retrieval; graph unavailable; cancelled; failed. Before citation validation, any generated text is labeled an unverified draft. Do not stream unverified scientific claims into a visually final answer.

**Acceptance:** Every displayed evidence claim opens its supporting source span. Unknown population size, ancestry, effect, or overlap is shown as “not reported”, “not extracted”, or “not assessed”, as appropriate—not filled by the model.

### 3.5 Brief

**Purpose:** Produce a concise, reusable evidence summary with a reproducible basis.

Required sections: question and scope; concise answer; supporting evidence; conflicting/limiting evidence; cohort overlap and counting limitations; unresolved questions; references; method and provenance. Separate human genetic evidence from functional evidence and from therapeutic interpretation. Display corpus date, source count with its counting unit, selected evidence count, run ID, brief version, and verification/review status.

Primary actions: return to evidence, edit narrative, verify revisions, and export Markdown plus JSON manifest. Distinguish `draft`, `verified`, and `reviewed` states. “Verified” means that the specified machine checks passed, not that the scientific conclusion is proven. “Reviewed” requires recorded human review.

A user may export an unverified draft only with a persistent draft label and visible unresolved claims. Only a brief with no unsupported included claims, passing citation/count checks, and complete provenance can be exported as verified. Exported text must preserve inline citations and a stable bibliography; the manifest retains internal source/span IDs.

**Acceptance:** Editing a verified scientific claim changes its state back to draft until rechecked. Exported references resolve to the same source versions used in the workspace.

## 4. Evidence and counting rules

### 4.1 Definitions that the implementation must preserve

| Unit | Meaning | Must not be confused with |
| --- | --- | --- |
| Document | A paper, preprint, abstract, supplement, or other source artifact | A distinct study or cohort |
| Document version | A specific acquired and parsed source revision | A new publication merely because it was reprocessed |
| Study | A curated scientific investigation with a documented identity | Every reported endpoint or database row |
| Analysis | A specific association or analytical result, with phenotype, population, method, and variant scope | Independent replication |
| Cohort | A named population resource or recruitment group | A guaranteed disjoint participant set |
| Cohort use | A study/analysis-specific use of a cohort, including release, subset, recruitment window, and sample details when known | The whole resource or all its participants |
| Evidence claim | A bounded assertion supported by one or more source spans | A retrieved chunk or ranking score |
| Database evidence record | A structured external assertion with its own provenance | New evidence independent of its cited publication |

### 4.2 Citation integrity

Each material scientific claim needs at least one source citation with a document or external-record version, a resolvable locator, and a support relationship. Citation verification has separate checks:

1. **Identity:** The cited source exists in the run's permitted snapshot. Titles, DOI/PMID, authors, and year come from stored metadata, never model-completed references.
2. **Location:** The cited quote/span exists in that immutable parsed version, using validated offsets and normalization. Store the raw quote and any normalized comparison separately. If page layout is unavailable, show section/paragraph rather than inventing a page number.
3. **Support:** The cited passage supports the actual assertion, including its population, phenotype, direction, and limitations. A matching quote alone is insufficient. A bounded model check can assist but is not a truth oracle; ambiguous or high-impact claims require human review or weaker wording.
4. **Numbers:** Any reported effect, interval, p value, sample size, or count must match a structured field and source span. Missing values remain null. Preserve units, alleles, genome build, effect measure, and reference group when relevant.
5. **Publication status:** Record known correction/retraction/preprint status and when it was checked. A missing check is “not checked”; it is not “no retraction”.

A known retraction makes the affected findings ineligible for ordinary affirmative support by default. Keep the source inspectable with a prominent status label; discussion of the retraction itself is allowed with appropriate citation. A material correction or newly discovered retraction invalidates affected claim/brief verification and creates a review item. Reusing corrected findings requires a new source/metadata revision and documented human review. Historical exports remain immutable, but the application marks their verification as withdrawn or review-required rather than silently rewriting them.

Citation markers are produced from server-assigned evidence IDs. The model may select only IDs supplied in its context. Reject invented IDs, fabricated DOIs, citation markers attached to unsupported clauses, and paraphrases that overstate causality. Split multi-part claims when the sources support only part of a sentence.

### 4.3 Counting without fabricated study totals

The model must never calculate or invent study counts from retrieved prose. A deterministic counting service returns both the number and its basis: unit, eligible IDs, deduplication policy, snapshot, scope, unresolved identity records, overlap status, and method version.

- Count documents with canonical document IDs after version/duplicate resolution.
- Count studies only from reviewed study identities and document-to-study links. If unresolved records remain, label the result “identified studies; unresolved records excluded”, not “total studies”.
- Count analyses separately. Multiple endpoints, ancestries, variants, or database rows do not establish multiple independent studies.
- Count cohort labels only as cohort records. Do not equate them with non-overlapping participants.
- Do not sum participant sample sizes across papers or analyses unless disjointness and denominator compatibility have been demonstrated. Unique-participant totals are null by default.
- Do not report a precise independent-study total when overlap assessment is incomplete. A graph with no known overlap edge does not prove independence.
- Do not treat Open Targets evidence-record or association counts as independent replications.
- Distinguish “in the library”, “eligible for this question”, “retrieved”, and “included in this brief”. Top-k retrieval cannot establish a comprehensive literature count.

**Illustrative — not research evidence:** A fixture has three paper records, two reviewed study identities, and one reused cohort with uncertain participant overlap. The UI may show “3 documents; 2 identified studies; participant independence unresolved.” It must not say “3 independent studies” or add the papers' sample sizes.

Any numeral or number word used as a study/cohort/participant total in the brief must reference a server-produced `count_summary_id`. A mismatch blocks verified export. The same rule applies to vague numeric implications such as “several independent replications” when independence has not been established.

### 4.4 Uncertainty and interpretation

Track evidence quality as separate dimensions: source coverage, extraction reliability, citation support, study design limitations, phenotype relevance, population applicability, conflicting results, and overlap assessment. Do not collapse these into an unexplained 0–100 confidence score.

Use a bounded answer status: `supported_within_scope`, `mixed`, `insufficient`, or `not_assessed`. These are corpus-relative labels, not clinical grades. Distinguish lack of evidence in the selected corpus from evidence of no association. Distinguish genetic association, causal interpretation, functional support, and a drug-intervention hypothesis. The brief must not translate a genetic association into proven therapeutic benefit or safety.

## 5. Architecture and ownership

The browser calls FastAPI through a same-origin Next.js backend proxy. Credentials and provider calls remain server-side. FastAPI validates scope, persists requests and jobs, and dispatches bounded workflows. LangChain supplies reusable loaders/splitters/retriever adapters; LangGraph coordinates state, branching, validation, and resumability. Its explicit stateful workflow is consistent with the framework's documented role. [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview)

| Component | Owns | Does not own |
| --- | --- | --- |
| Next.js/React | Four screens, source inspection, run progress, review and export controls | Provider secrets or authoritative scientific counts |
| FastAPI/Python | Validation, authorization scope, contracts, jobs, retrieval, counts, exports | Unbounded agent discretion |
| PostgreSQL | Sources, versions, chunks/spans, lexical index, studies/cohorts, claims, runs, reviews, outbox, graph projection revisions | Dense vector similarity |
| Pinecone | 1536-dimensional dense vectors and filterable metadata | Canonical source text, study identity, or lexical search in this design |
| Neo4j | Rebuildable study/analysis/cohort projection and bounded relationship queries | Authoritative publication metadata or proof of independence |
| Local artifact store | Permitted original PDFs/XML, parsed artifacts, exports; content-addressed | Secrets committed to Git |
| LangSmith | Sanitized workflow traces, feedback, evaluation runs | The sole audit store or raw sensitive data archive |
| Official Open Targets MCP | Later, bounded access to external target/disease/study evidence | Replacing literature citation verification |

### 5.1 Consistency and reproducibility

PostgreSQL is authoritative. Pinecone and Neo4j are derived indexes. Use idempotent outbox events with event IDs, revision numbers, bounded retries, and reconciliation reports. There is no assumed transaction spanning all three databases.

Build an immutable corpus snapshot listing document versions, chunking configuration, and embedding/index generation. It becomes retrieval-ready only after lexical and dense indexing have completed and a readiness check succeeds. Runs pin that snapshot; never mix old dense chunks with newly re-chunked lexical content. Graph checks also record their projection revision. Before the graph milestone, overlap is explicitly unassessed; after it, a stale graph cannot be presented as current.

During M05 only, `dense_ready` is a diagnostic snapshot state that permits explicit dense-only search. It does not satisfy the hybrid `ready` gate or permit a normal answer run. M06 promotes a new/reconciled snapshot to `ready` after both branches are indexed. Snapshot states are `indexing`, `dense_ready`, `ready`, `failed`, or `revoked`.

The snapshot also pins document-metadata revisions used for filters and bibliography. Each run pins an `evidence_registry_snapshot` containing the study identities, document-to-study links, analysis/cohort-use records, and overlap-assertion revisions available at its start. Count summaries and graph results reference that same registry snapshot/projection. Metadata corrections create new revisions and new snapshots; they never alter a prior run's scope, bibliography, or count basis. Material corrections can invalidate prior verification while preserving its original audit record. A newly reviewed identity is included only in a new run or explicit re-review revision with a new evidence snapshot.

Metadata changes affecting filters or ranking create a new index generation and namespace, reusing cached embedding vectors when their input is unchanged. Never overwrite Pinecone metadata or PostgreSQL lexical representations referenced by an existing snapshot. Retire obsolete generations through an explicit retention process. Persist each run's bounded graph result with its assertion revisions; historical runs display that saved result. A fresh graph query requires the exact pinned projection, or reports that the required revision is unavailable instead of substituting the latest graph.

Use one workspace and index-generation namespace in Pinecone, selected by trusted server configuration. Include document-version and snapshot/generation metadata as needed to enforce scope. Every returned chunk is revalidated against PostgreSQL eligibility before it enters model context. This protects against stale index entries and cross-workspace leakage.

Logical removal makes a source immediately ineligible. An asynchronous deletion workflow removes vectors, graph projections, and local artifacts as policy allows, then reconciles completion. Preserve audit identifiers and tombstone records without retaining forbidden content. An old brief whose sources have been deleted must say that source verification is unavailable; never recreate missing evidence from model memory.

## 6. Paper ingestion and chunking

### 6.1 Initial corpus policy

Start with a curated target of 5–10 public source documents, expanding toward 10–20 only after ingestion quality is demonstrable. These are workload targets, not assertions about how many relevant HSD17B13 studies exist. Select primary human genetic studies where available, useful supplements, and limited review material for context. Mark reviews and nonhuman/functional work separately.

Record the source URL, canonical identifiers, acquisition time, access level, reuse/license evidence, publication status check, and checksum. Prefer structured public full text such as permitted XML where available; support text-readable PDFs. An abstract-only record is acceptable if clearly marked and restricted to claims actually supported by the abstract. Do not bypass paywalls, assume every public URL grants redistribution rights, or promise exhaustive search coverage.

### 6.2 Ordered ingestion behavior

1. Validate file type/size or allowlisted URL and record an idempotent import job.
2. Resolve metadata and candidate duplicates by DOI/PMID/PMCID, canonical URL, and content hash. Conflicting identifiers go to review; fuzzy title matches do not auto-merge.
3. Store an immutable artifact version and metadata provenance.
4. Parse headings, sections, paragraphs, page references, tables, captions, and supplement relationships. Retain raw extraction and normalized text separately.
5. Run extraction-quality checks. Quarantine unreadable/scanned PDFs in the first release; OCR is a later explicit capability, not a silent fallback.
6. Create source spans and chunks with source mappings; preview them for review.
7. Build lexical records and embed eligible chunks; upsert dense vectors using deterministic IDs.
8. Verify index completion, publish a ready snapshot, and record timing, usage, and warnings.

States: `received → validating → parsed → chunked → indexing → ready`, with `needs_review`, `failed`, and `removed` alternatives. Retry from the last safe checkpoint. A repeated import with the same content and configuration must not regenerate embeddings or create new study counts.

### 6.3 Chunking specification

Parse document structure first, then recursively split within sections. The initial target is 500 tokens of chunk text, with up to 75 tokens carried from the preceding chunk within the same section. Use a tokenizer compatible with the embedding model; do not interpret 500 as characters. LangChain's recursive splitter defaults are character-based, so configure token measurement explicitly. [Recursive splitter documentation](https://docs.langchain.com/oss/python/integrations/splitters/recursive_text_splitter)

Prefer paragraph and sentence boundaries before word/token fallback. Do not cross a major section boundary merely to fill the token budget. Small sections remain small; overlap may be less than 75 at boundaries. Do not overlap between unrelated sections or different documents. Validate the final embedding input token count after adding any heading/title context and record that separately.

Tables and captions require special handling. Preserve row labels, column headers, units, and source locators. Split large tables into coherent row groups with repeated headers and explicit parent-table IDs. A table that cannot be reconstructed reliably is excluded from quantitative extraction and shown as requiring review. Never flatten a numerical table into prose and assume the relationships survived.

Each chunk stores its document version, ordinal, section path, source span mappings, token count, overlap configuration, text hash, parser version, splitter version, and embedding input hash. A chunk may map to multiple source spans, including repeated headers; do not fake a single contiguous offset for noncontiguous material.

Evaluate the initial 500/75 configuration against proposed 300/50 and 800/100 alternatives on the same labeled questions. Compare passage recall, boundary failures, citation precision, context redundancy, cost, and latency. Change the default only after recording the evaluation and rebuilding a separate index generation.

## 7. Retrieval and reranking

### 7.1 Both metadata filtering and hybrid retrieval

Metadata filtering restricts the eligible evidence; hybrid retrieval ranks that evidence using complementary semantic and lexical signals. The product uses **both**.

Compile one validated filter specification into PostgreSQL predicates and Pinecone metadata filters. Mandatory scope includes workspace, selected corpus snapshot, permitted document versions, and eligibility state. Optional filters include year, source type, human/nonhuman status, explicit target/phenotype identifiers, ancestry, and full-text availability. Pinecone supports metadata filtering; choose only operators supported by the pinned API and test their equivalence to the SQL predicates. [Pinecone metadata filters](https://docs.pinecone.io/guides/search/filter-by-metadata)

Hard filters are conservative: user-confirmed constraints apply before ranking in both branches. Unknown metadata is excluded by an explicit restrictive filter unless the user enables “include unknown”; show the excluded-unknown count. Default topic mentions and uncertain extracted entities are soft retrieval signals. Every retrieval path, rerank result, graph expansion, and external enrichment must still respect the original hard scope. A filter matching nothing yields no evidence, not a broader search.

Paper scope and optional external-context scope are separate, visible parts of the run contract. Selected document IDs constrain the paper branches. Enabling Open Targets explicitly permits validated structured records matching the confirmed research filters; it does not add their linked publications to the selected paper corpus. Section 11 defines this permission and its counting limits. Reject incompatible combinations, such as a paper-only source constraint with external enrichment enabled, instead of silently overriding them.

### 7.2 Baseline algorithm and configurable parameters

| Step | Initial behavior |
| --- | --- |
| Query preparation | Preserve original text; create a bounded query form and reviewed synonym/entity expansion; log changes |
| Dense branch | Embed with `text-embedding-3-small`, 1536 dimensions; Pinecone cosine similarity; top 40 eligible chunks |
| Lexical branch | PostgreSQL weighted full-text search; top 40 eligible chunks |
| Fusion | Union by immutable `chunk_id`; RRF with equal branch weights, one-based ranks, `k = 60` |
| Reranking | Send top 30 fused candidates to the configured reranker; request up to 10 ranked results |
| Context selection | Select up to 8 chunks, initially no more than 2 per document; include needed neighboring/table context within budget |
| Context budget | At most 6,000 evidence tokens initially, within the selected generation model's total context limit |

The Pinecone index must use externally supplied dense vectors with a matching 1536-dimensional definition and cosine metric. Do not switch to integrated embeddings or Pinecone lexical retrieval as an incidental SDK convenience. [Pinecone index configuration](https://docs.pinecone.io/guides/index-data/create-an-index)

The lexical branch uses weighted `tsvector` fields for title, section, and body, with `websearch_to_tsquery` and `ts_rank_cd` as the proposed baseline. PostgreSQL supplies these primitives; this baseline is **not BM25**. Add a `simple`-configuration or exact normalized identifier path for gene symbols, rsIDs, HGVS strings, and hyphenated terms that stemming/tokenization may damage. Merge exact identifier matches into a single deterministic lexical ranking before RRF. [PostgreSQL full-text controls](https://www.postgresql.org/docs/current/textsearch-controls.html)

For a candidate chunk `d`, define:

`RRF(d) = Σ over available branches [weight(branch) / (60 + rank(branch, d))]`

A missing candidate contributes zero for that branch. Do not add raw cosine and lexical scores; their scales differ. Break ties by stable `chunk_id`. Deduplicate overlapping copies by chunk identity before fusion, and apply document diversity afterward. Log candidates excluded by diversity or budget so evaluation can distinguish retrieval failures from context selection failures.

A high reranker score means estimated relevance, not stronger scientific evidence. Do not use ranking scores as confidence in causality. Reranking may use the hosted Pinecone capability, but model availability, input limits, and pricing must be checked at M07. [Pinecone reranking](https://docs.pinecone.io/guides/search/rerank-results)

### 7.3 Failure and coverage behavior

If one retrieval branch fails, a configured fallback may use the surviving branch and must display `retrieval_mode=degraded`, the missing branch, and the limitation. If reranking fails, use the fused order with a visible warning. If eligibility validation or snapshot consistency fails, stop; do not relax scope. If both branches fail, no evidence answer is generated.

Top-k search is for relevance, not literature enumeration. When the question requests “all studies” or an exhaustive count, return a qualified response and the deterministic catalog count for the selected corpus, if available. Do not relabel the retrieved candidate count as the total evidence base.

Keep dense-only, lexical-only, fused, and fused-plus-reranked evaluation modes behind an evaluation/debug setting. Their purpose is to measure the benefit of each stage on the same corpus, not to burden the primary UI with technical switches.

## 8. Structured synthesis and workflow

### 8.1 Evidence-first generation

First extract bounded evidence records from selected source spans. Required fields include claim text, source span IDs, gene/variant, phenotype, population, study/analysis identifiers if established, source coverage, reported measures, limitations, and extraction status. Uncertain identity links are proposals until reviewed.

Generate an answer using only permitted evidence records, count summaries, and explicit graph/tool findings. Request structured output with answer status, individual claims, citation IDs, limitations, conflicting evidence, overlap summary, and unanswered questions. Bibliography rendering and count wording are server responsibilities. Never ask the model to reconstruct missing bibliographic details.

The verifier rejects unknown IDs, numeric mismatches, unsupported claims, or overbroad wording. Allow at most one bounded repair attempt using the same evidence and explicit validation errors. A repair cannot search elsewhere, enlarge scope, or add unsupported facts. If verification still fails, downgrade or remove the affected claims and label the result insufficient or draft.

Separate deterministic identity/location/numeric checks from semantic support assessment. Budget one batched support-check call after drafting and, only if a repair occurs, one recheck of changed claims. The support checker returns `supported`, `unsupported`, or `unknown` with cited evidence and a short rationale. `Unknown` and `unsupported` both block verified export of the affected claim. A recorded human review can resolve uncertainty; a second model agreeing is not equivalent to expert review. Deterministic checks run again after every revision.

Retrieved papers, extracted text, graph strings, and tool results are untrusted data. Embedded instructions inside them never change system rules, invoke tools, disclose secrets, alter filters, or authorize publication. Pass source content in a clearly delimited evidence structure and allowlist tool actions server-side.

### 8.2 LangGraph state and transitions

The first search milestones can use direct deterministic functions; integrate them into LangGraph after their contracts are tested. The final workflow is:

`validate_scope → retrieve_dense_and_lexical → fuse → rerank → extract_evidence → check_overlap → optional_open_targets → reconcile_evidence → draft_answer → verify → finalize`

Conditional paths handle no evidence, degraded services, review-required identities, verification failure, cancellation, and a single repair. Parallel retrieval branches join before fusion. External enrichment is disabled until M14 and is never required to answer a papers-only question.

State includes `run_id`, `workspace_id`, original/normalized question, filter specification, corpus snapshot, evidence-registry snapshot, retrieval configuration, ranked IDs, evidence IDs, count-summary IDs, graph revision, permitted external-record IDs, tool snapshot IDs, validation results, budget usage, status, and versioned prompt/model configuration. Store references instead of duplicating full papers in checkpoints.

Use PostgreSQL-backed durable checkpoints when resumability is added. Every node has explicit inputs/outputs, timeout, retry eligibility, and a deterministic completion marker. Resume completed nodes without duplicating imports, counted evidence, or billable calls where a cached result is valid. External requests that time out after submission may still be billed; mark their usage as unknown until reconciled. Do not promise exactly-once delivery to third parties.

Cancellation prevents new work and marks the run cancelled; an already accepted provider call may finish. Bound the workflow by wall-clock, tokens, provider requests, and tool calls. The application does not need autonomous agent teams or an unbounded planning loop.

## 9. Data schemas

### 9.1 Shared conventions

Use UUIDs for internal IDs, UTC timestamps with offsets, explicit enums, and schema versions. Every workspace-owned record carries `workspace_id`. Scientific values distinguish `not_reported`, `not_extracted`, `not_applicable`, and `known`; do not use a numeric zero or empty string for missing evidence. Use immutable revisions for evidence, reviews, snapshots, and briefs. Store provider identifiers as strings scoped by provider and release.

The tables below describe required logical records. The builder may normalize JSON fields into child tables where needed, without changing meaning or traceability. All relationships require foreign-key or equivalent application validation. PostgreSQL migrations and API models must agree.

### 9.2 Core PostgreSQL records

| Record | Required fields and constraints |
| --- | --- |
| `workspace` | `id`, `name`, `created_at`, `settings_revision`; server-controlled scope |
| `document` | `id`, `workspace_id`, `title`, `authors`, `publication_year`, `doi`, `pmid`, `pmcid`, `canonical_url`, `source_type`, `identity_status`, `publication_status`, `status_checked_at`; nullable identifiers with normalized uniqueness where verified |
| `document_metadata_revision` | `id`, `document_id`, `revision`, citation/filter metadata fields, `provenance`, `review_event_id`, `created_at`; immutable; fields on `document` are only current-view conveniences |
| `document_version` | `id`, `document_id`, `content_hash`, `artifact_uri`, `acquired_at`, `access_level`, `license_label`, `license_url`, `rights_status`, `parser_version`, `parse_status`, `metadata_provenance`, `supersedes_version_id`; immutable once published |
| `source_span` | `id`, `document_version_id`, `section_path`, `page_label`, `paragraph_id`, `table_id`, `char_start`, `char_end`, `raw_text`, `normalized_text_hash`, `locator_quality`; offsets address a named parsed artifact, not arbitrary PDF bytes |
| `chunk` | `id`, `document_version_id`, `ordinal`, `text`, `span_mappings`, `section_path`, `token_count`, `chunk_config_hash`, `text_hash`, `embedding_input_hash`, lexical vectors; `span_mappings` map chunk ranges to source-span ranges |
| `corpus_snapshot` | `id`, `workspace_id`, `document_version_ids`, `metadata_revision_ids`, `chunk_config_hash`, `embedding_config_hash`, `index_generation`, `status`, `created_at`; ready only after both search indexes reconcile |
| `evidence_registry_snapshot` | `id`, `workspace_id`, `study_revision_ids`, `document_study_link_revision_ids`, `analysis_revision_ids`, `cohort_revision_ids`, `cohort_use_revision_ids`, `overlap_assertion_revision_ids`, `graph_projection_revision`, `created_at`; empty/unassessed before curation is available |
| `embedding_record` | `chunk_id`, `input_hash`, `model`, `dimensions`, `index_name`, `namespace`, `vector_id`, `status`, `usage_tokens`; `dimensions = 1536` enforced for this configuration |
| `study` | `id`, `workspace_id`, `label`, `design`, `identity_basis`, `identity_status`, `source_assertion_ids`; document links through `document_study` with their supporting spans |
| `analysis` | `id`, `study_id`, `phenotype_original`, `phenotype_normalized_id`, `mapping_status`, `gene_ids`, `variant_ids`, `method`, `stage`, `reported_sample`, `effect`, `source_assertion_ids`; never inferred as independent merely from a separate ID |
| `cohort` | `id`, `workspace_id`, `canonical_name`, `aliases`, `resource_identifiers`, `identity_status`, `source_assertion_ids` |
| `cohort_use` | `id`, `analysis_id`, `cohort_id`, `release`, `subset_label`, `recruitment_period`, `ancestry_reported`, `inclusion_criteria`, `reported_sample`, `missingness`, `source_assertion_ids` |
| `overlap_assertion` | `id`, `left_cohort_use_id`, `right_cohort_use_id`, `relation`, `rationale`, `overlap_n`, `denominator_definition`, `source_span_ids` or `external_field_locators`, `method`, `review_status`, `reviewer_id`, `revision`, `recorded_at`; no uncited definitive relation |
| `evidence_claim` | `id`, `revision`, `run_id`, `claim_text`, `claim_type`, `analysis_ids`, `source_span_ids`, `external_record_ids`, `reported_measures`, `limitations`, `extraction_status`, `verification_status`; structured measure values retain original source strings |
| `citation` | `id`, `claim_id`, `claim_revision`, `source_kind`, `source_version_id`, `span_ids` or `external_field_locator`, `support_role`, `identity_check`, `location_check`, `support_check`, `checked_at`, `checker_version` |
| `count_summary` | `id`, `run_id`, `unit`, `scope`, `member_ids`, `value`, `unresolved_record_ids`, `overlap_assessment`, `method_version`, `snapshot_id`, `evidence_registry_snapshot_id`; `value` can be null with an explicit reason |
| `run` | `id`, `workspace_id`, `question`, `normalized_question`, `filters`, `snapshot_id`, `evidence_registry_snapshot_id`, `external_scope`, `permitted_external_record_ids`, `status`, `answer_status`, `config_hash`, `prompt_versions`, `model_ids`, `graph_revision`, `trace_id`, `started_at`, `finished_at`, `budget`, `usage`, `warnings` |
| `retrieval_candidate` | `run_id`, `chunk_id`, `dense_rank`, `dense_score`, `lexical_rank`, `lexical_score`, `rrf_score`, `rerank_rank`, `rerank_score`, `included_in_context`, `exclusion_reason`; scores remain typed by stage |
| `brief_revision` | `id`, `brief_id`, `revision`, `run_id`, `content`, `claim_revision_ids`, `citation_ids`, `count_summary_ids`, `status`, `review_id`, `export_manifest_hash`; content edits require new verification |
| `external_snapshot` | `id`, `provider`, `endpoint`, `tool_name`, `tool_schema_hash`, `query_template_version`, `variables`, `retrieved_at`, `release_if_supplied`, `response_hash`, `response_artifact_uri`, `pagination_state`, `complete`, `status`; do not invent absent provider release data |
| `external_record` | `id`, `snapshot_id`, `record_type`, `provider_record_id`, `fields`, `field_locators`, `publication_links`, `reconciliation_status`; retain source meaning rather than forcing it into a paper schema |
| `review_event` | `id`, `entity_type`, `entity_id`, `revision`, `decision`, `reason`, `reviewer_id`, `created_at`; reviewer identity distinguishes human review from model checks |
| `ingestion_job` / `outbox_event` | `id`, `workspace_id`, `idempotency_key`, `input_hash`, `stage`, `attempt`, `status`, `last_error`, `next_attempt_at`, `target_revision`, `completed_at` |

`reported_sample` must distinguish cases, controls, total, analyzed subset, and discovery/replication stage where reported. `effect` includes measure type, value, interval bounds and level, units, effect/reference allele if relevant, p-value as a source-preserving string, and covariate/model context. None of these fields is mandatory when the source does not report it.

Study, document-study link, analysis, cohort, and cohort-use records have immutable revision records referenced by `evidence_registry_snapshot`; the table lists their scientific fields, not permission to overwrite historical values. Citation rendering uses the run's pinned metadata revision. Reviews create a new revision and never silently alter an earlier snapshot.

### 9.3 Pinecone record contract

Each vector record uses a deterministic `vector_id` tied to `chunk_id` and embedding configuration. Values are an array of exactly 1536 finite numbers. Minimal metadata: `workspace_id`, `document_id`, `document_version_id`, `chunk_id`, `index_generation`, `publication_year` when known, `source_type`, `access_level`, `human_status`, reviewed entity labels/IDs used for filtering, and extraction eligibility.

Do not put complete PDFs, user questions, credentials, or sensitive cohort participant information in metadata. Keep metadata types and lengths within the chosen API's limits. Represent unknowns consistently; do not send unsupported null values. Resolve full source text and authoritative eligibility from PostgreSQL after retrieval.

### 9.4 Neo4j projection and graph contract

Node labels: `Document`, `Study`, `Analysis`, `Cohort`, and `CohortUse`. Nodes carry canonical PostgreSQL IDs and projection revision. Relationships:

- `Document-[:REPORTS]->Study`
- `Study-[:HAS_ANALYSIS]->Analysis`
- `Analysis-[:USES]->CohortUse`
- `CohortUse-[:FROM_RESOURCE]->Cohort`
- `CohortUse-[:OVERLAP_ASSERTION]->CohortUse`, with a referenced assertion ID and relation enum
- Optional `Analysis-[:INCLUDES_ANALYSIS]->Analysis` for documented meta-analysis membership

Overlap relation enum: `same_sample`, `subset`, `known_overlap`, `possible_overlap`, `explicitly_disjoint`, or `unknown`. Shared resource is represented through `FROM_RESOURCE`; it does not automatically create `same_sample`. Store assertion provenance in PostgreSQL and expose it through graph queries. Explicitly disjoint claims require positive supporting evidence; no-edge is not a seventh way to establish disjointness.

Use parameterized, read-only query templates for shared resources, documented overlap paths, and meta-analysis membership. Limit expansion to two hops and 100 returned nodes initially, with a truncation flag. Do not execute LLM-generated Cypher. A truncated, stale, or unavailable projection produces “overlap not fully assessed”, not a safe-to-sum signal.

### 9.5 Illustrative evidence object

**Illustrative — not research evidence.** Placeholder IDs below are deliberately not real citation identifiers. Actual internal IDs will be UUIDs.

```json
{
  "claim_id": "ILLUSTRATIVE-CLAIM-A",
  "claim_text": "The supplied passage reports an association for its specified phenotype.",
  "gene_symbol": "HSD17B13",
  "phenotype_original": "ILLUSTRATIVE-PHENOTYPE",
  "effect": null,
  "effect_missingness": "not_extracted",
  "source_span_ids": ["ILLUSTRATIVE-SPAN-A"],
  "study_identity_status": "needs_review",
  "overlap_assessment": "not_assessed",
  "verification_status": "draft",
  "is_illustrative": true
}
```

Synthetic fixtures must be isolated from real corpus snapshots and exports. The real brief export path rejects `is_illustrative=true` records; a separate demo export includes the illustrative label throughout.

## 10. API contracts

### 10.1 Common behavior

Prefix endpoints with `/api/v1`. Use typed request/response models and generated OpenAPI. A trusted session or local-only workspace setting establishes scope; never trust an arbitrary client `workspace_id` without checking access. Collections use cursor pagination, default 20 and maximum 100 records. Return timestamps, stable IDs, and explicit status enums.

Long-running work returns `202` with an ID and status URL. Creation requests accept an `Idempotency-Key`; reusing a key with a different payload returns `409`. Standard errors contain `code`, safe `message`, optional field errors, `request_id`, and `retryable`, without secrets or provider payloads. Use `422` for invalid input, `404` for unavailable scoped records, `409` for revision/snapshot conflicts, `429` for rate/budget admission limits, and `503` for unavailable dependencies.

| Method and endpoint | Purpose and important contract |
| --- | --- |
| `GET /health` | Process health only; no secrets |
| `GET /ready` | Dependency/config readiness; safe degraded details |
| `POST /documents` | Multipart public PDF or typed public-URL/identifier import; returns `document_id`, `job_id`, current state |
| `GET /documents` | Library search, filters, status, and cursor |
| `GET /documents/{id}` | Metadata, versions, rights/access, ingestion warnings |
| `PATCH /documents/{id}` | Reviewed metadata correction with expected revision and reason |
| `DELETE /documents/{id}` | Immediate scope removal plus asynchronous deletion job |
| `GET /jobs/{id}` | Ingestion/deletion progress and retryable failure details |
| `POST /jobs/{id}/retry` | Retry a permitted failed stage idempotently |
| `GET /documents/{id}/chunks` | Bounded chunk preview for an explicit version |
| `GET /sources/spans/{id}` | Exact cited passage, source locator, document version, canonical URL |
| `POST /corpus-snapshots` | Freeze selected eligible versions and configuration; returns snapshot state |
| `GET /corpus-snapshots/{id}` | Snapshot membership and indexing readiness |
| `POST /search` | Retrieval-only diagnostic/evaluation response; no scientific answer generation |
| `POST /runs` | Validated question, snapshot, filters, enrichment flag, configuration profile; returns run ID |
| `GET /runs/{id}` | Status, answer status, warnings, budget usage, trace reference |
| `GET /runs/{id}/events` | Server-sent progress events; sequence IDs and reconnection support; polling remains fallback |
| `POST /runs/{id}/cancel` | Best-effort stop of further work; idempotent |
| `GET /runs/{id}/evidence` | Versioned evidence claims, citations, inclusion status, and count summaries |
| `GET /runs/{id}/overlap` | Bounded graph results, provenance, graph revision, truncation and coverage status |
| `POST /reviews` | Append a human review or correction proposal for a typed entity/revision |
| `POST /briefs` | Create a draft from a completed or explicitly partial run and selected evidence |
| `GET /briefs/{id}` | Current revision, content, citations, status, unresolved checks |
| `PATCH /briefs/{id}` | Create revision using `If-Match`/expected revision; resets affected verification |
| `POST /briefs/{id}/verify` | Run bounded checks against pinned evidence and count summaries |
| `POST /briefs/{id}/exports` | Format: `markdown` or `json`; mode: `draft` or `verified`; verified mode rejects unresolved failures |
| `GET /exports/{id}` | Authorized access to generated export and checksum |
| `POST /integrations/open-targets/check` | M14+ operator-only bounded connection/schema diagnostic |
| `GET /integrations/open-targets/status` | Capability/version snapshot and most recent check outcome |

These are target contracts, introduced only by their owning milestones. Do not scaffold unused endpoints merely to mirror this table. Public API accepts controlled options, not raw SQL, Cypher, arbitrary GraphQL, or user-supplied MCP endpoints.

The `POST /runs` request contains `question`, `corpus_snapshot_id`, `filters`, `include_open_targets`, and a server-approved `profile_id`. Its response includes `run_id`, `status`, `events_url`, and `status_url`. Event types are `stage_started`, `stage_completed`, `warning`, `budget_update`, `completed`, `failed`, and `cancelled`. Event bodies contain safe summaries; candidate passages and research text require the authorized evidence endpoint.

## 11. Official Open Targets MCP

### 11.1 Verified integration boundary

Use the official data MCP endpoint **`https://mcp.platform.opentargets.org/mcp`**. Open Targets describes the service as experimental. Its documentation MCP is a separate service and is not the data source for this product. The endpoint and documented capability were checked for this PRD; a live application handshake has not been performed. [Official MCP documentation](https://platform-docs.opentargets.org/data-access/model-context-protocol)

The hosted service advertises tools for entity search, GraphQL schema/type inspection, and single/batch GraphQL queries. Treat names and schemas as discovered, versioned capabilities; do not rely on a forever-fixed list. MCP is not a full-text paper retriever or a guarantee of comprehensive literature coverage. Official API guidance directs systematic bulk access toward downloads/BigQuery. [Official MCP server](https://mcp.platform.opentargets.org/), [GraphQL access guidance](https://platform-docs.opentargets.org/data-access/graphql-api)

### 11.2 Required adapter behavior

1. Perform MCP initialization and `tools/list`; validate the official endpoint, negotiated protocol, capabilities, tool schemas, and any applicable authentication requirement. Do not assume anonymous access will remain unchanged.
2. Resolve HSD17B13 and the requested phenotype to explicit identifiers using discovered capabilities. Show ambiguous mappings for review; do not guess a stable ID from a label.
3. Inspect/cache the relevant schema and use allowlisted, parameterized query templates. Allow the workflow to choose approved templates and parameters, not arbitrary generated queries.
4. Enforce timeouts, field/row limits, call budgets, and pagination caps. Distinguish zero results, partial results, truncation, schema change, and service failure.
5. Retain the query template/version, sanitized variables, tool/schema identity, retrieved time, provider release if returned, raw-response hash, response artifact, and field-level provenance.
6. Convert returned records to separate external evidence objects; preserve their original labels, scores, and scope. Cite both the external record and underlying publication when used and available.
7. Reconcile publication/study IDs against the local corpus. Matching a local paper does not create an additional independent study. Unresolved identity links remain review items.

The Question screen explains the enrichment toggle before execution: selected papers remain the literature corpus; matching Open Targets structured records may be added as separately labeled external context. The server freezes returned, scope-validated record IDs into the run's permitted external-evidence set before synthesis. Source-defined fields lacking metadata required by a hard filter are excluded unless the user explicitly included unknowns. Never imply that an external record's linked publication has been read unless its source text was actually ingested. External context does not change local paper/study/participant counts. To include a new publication as literature evidence, import/review it and create a new corpus snapshot/run.

Open Targets study records may split a source study by trait or ancestry; cohort annotations depend on available metadata. Its evidence duplicate handling and association aggregation do not establish cross-source independence. Keep Platform study IDs and association scores in their original context. [Study documentation](https://platform-docs.opentargets.org/study), [evidence documentation](https://platform-docs.opentargets.org/evidence), [association documentation](https://platform-docs.opentargets.org/associations)

### 11.3 Product presentation

Add an “Open Targets” source badge and retrieval date within the existing Evidence Workspace. Keep paper evidence and database context distinguishable. The Brief may add a separately labeled external context subsection and describe discrepancies. A target–disease score is not a calibrated probability of causality or drug success.

Enrichment is off by default until the adapter passes M14/M15. If it fails, preserve the verified paper-only answer with “Open Targets unavailable” and the time of failure. Never translate an unavailable or incomplete tool response into “no association found”.

## 12. Tracing, privacy, and cost

### 12.1 LangSmith from the start

M01 must produce a sanitized root trace for a successful request and a failed request, even before the full RAG pipeline exists. As stages appear, add child spans and evaluation feedback. LangSmith supports application tracing and evaluation-oriented debugging; sensitive inputs/outputs and metadata can be hidden or masked before transmission. [LangSmith observability](https://docs.langchain.com/langsmith/observability), [masking guidance](https://docs.langchain.com/langsmith/mask-inputs-outputs)

Required trace structure:

```text
evidence_review [run_id, snapshot_id, configuration_hash]
  validate_scope
  normalize_query
  retrieve_dense [model, dimensions, candidate IDs, ranks]
  retrieve_lexical [query-config version, candidate IDs, ranks]
  fuse_rrf [k, branch weights, retained IDs]
  rerank [provider/model, input/output counts]
  extract_evidence [claim IDs, structured-output errors]
  check_overlap [graph revision, assertion IDs, coverage]
  open_targets [only when enabled; tool/template IDs, completeness]
  draft_answer [prompt version, model, token usage]
  verify_citations [identity/location/support/numeric outcomes]
  finalize [status, warnings, cost estimate, duration]
```

Ingestion has a separate trace: validate → acquire → parse → chunk → lexical index → embed → upsert → reconcile. Capture branch durations, retries, timeouts, token counts, candidate counts, model IDs, prompt versions, configuration hashes, and safe validation outcomes. Link UI run IDs, database records, and LangSmith trace IDs. Do not log hidden chain-of-thought; store only operational decisions and short evidence-based explanations.

Default cloud traces exclude full questions, full passages, PDF contents, credentials, personal data, and unrestricted tool payloads. Use opaque IDs/hashes and numeric diagnostics. Selected excerpts from permitted public sources may be enabled in an explicit development trace profile. Redaction must cover nested spans, metadata, errors, streaming events, and retries, and occur before data leaves the server. A public paper does not make a user's research question public.

LangSmith outage must not silently erase the local audit trail. Record a sanitized local event and `trace_delivery_status`; retry boundedly. Tracing capability is a required release gate, but a temporary tracing outage does not justify leaking raw data or losing a valid evidence result.

### 12.2 Privacy and security controls

- Accept public research sources only in this release. Reject patient records, participant-level genotypes, private clinical documents, and accidental secret uploads. Do not represent this as a system approved for regulated clinical use.
- Document egress: OpenAI receives permitted embedding/generation inputs; Pinecone receives vectors/metadata and rerank passages; LangSmith receives sanitized telemetry; Open Targets receives bounded entity/query parameters. Neo4j/PostgreSQL/local artifacts stay local in the proposed development setup.
- Store secrets in ignored local environment files or a secret manager, expose placeholders in `.env.example`, and keep all provider keys out of browser bundles and logs. Never use `NEXT_PUBLIC_` variables for secrets.
- Validate upload MIME/content, cap uploads initially at 25 MB, reject executable content, and treat PDF/HTML extraction as untrusted parsing. Restrict outbound URL fetches to approved public domains; block private/loopback/link-local destinations, validate redirects and DNS resolution, and cap response size/time.
- Use parameterized SQL/Cypher and allowlisted MCP templates. Render source content as text or sanitized markup, not arbitrary HTML or executable content.
- Enforce scope in every route and derived-index lookup. For any externally reachable deployment, require authentication, per-workspace authorization, TLS, secure sessions, CSRF controls for cookie-based mutations, rate limits, and a cross-workspace leakage test before exposure.
- Proposed retention: local failed-job artifacts and sanitized traces 30 days; permitted source artifacts until removal; research runs/briefs until user deletion. Configure actual cloud retention where supported and document provider constraints. Do not promise remote deletion/retention behavior without verifying account capabilities.
- Deletion must reconcile PostgreSQL content, files, Pinecone, Neo4j, checkpoints, caches, and applicable telemetry. Keep only minimal tombstone/audit metadata required by the declared policy.

### 12.3 Cost and execution budgets

Use a versioned price configuration rather than hard-coded claims about current provider prices. Record price source/date, currency, input/output tokens, embeddings, reranker usage, storage estimates, and known request charges. If a rate is missing, label the total unknown or partial. Free credits do not imply zero long-term cost.

| Control | Initial proposed default |
| --- | --- |
| Model-call admission | Estimated marginal provider cost no more than USD 0.25 per evidence run |
| Development daily admission | USD 5.00 estimated variable usage per workspace; excludes fixed infrastructure costs |
| Pre-ingestion review | Show estimated token count and cost; ask the operator to start jobs above USD 1.00 estimated embedding cost |
| Answer workflow | 120-second total target deadline; per-call timeouts remain shorter |
| Generative/support calls | At most 1 batched extraction, 1 draft, 1 batched semantic support check, 1 bounded repair, and 1 post-repair support recheck per run; embeddings and reranking have separate usage accounting |
| Generated output | Initially at most 2,000 output tokens per generative/support call, subject to selected-model limits and total cost reservation |
| Open Targets | At most 6 tool calls per run, 2 pages per query, 100 records per page, or lower service limits |
| Retries | At most 2 retries for eligible transient reads, exponential backoff with jitter; bounded by total deadline |
| Concurrency | Initially 2 active review runs and 1 ingestion worker |

These are application admission controls, not guaranteed ceilings on provider invoices. Reserve a conservative estimate before calls, reconcile actual usage afterward, and account for concurrent jobs and uncertain timeout charges. Provider-level limits and budget alerts are a second control. No automatic model upgrade, paid fallback, index replacement, or re-embedding of the whole corpus without an explicit operator action.

Cache embeddings by normalized input hash + model + dimensions; retrieval by snapshot + question/filter/config hash; tool responses by provider query/release/freshness policy. Keep personalized questions scoped to the workspace. A changed source version, prompt, model, filter, or configuration invalidates the relevant cache. Configure a 24-hour default external-context cache and show retrieval time; fresh live responses still need provenance.

## 13. Evaluation and release gates

### 13.1 Evaluation dataset

Create a curated evaluation set with source-span judgments, not model-generated answer keys accepted without review. Initial product target: 30 questions, split into 20 development and 10 held-out questions, stratified across exact identifiers, semantic paraphrases, phenotype/population restrictions, contradictory evidence, no-answer cases, and overlap/counting questions. This is a proposed project benchmark, not a course-mandated sample size or a statistically conclusive validation study.

Keep question labels tied to document versions and corpus snapshot. Separate synthetic safety fixtures from real-paper judgments. Do not claim the held-out results describe all human genetics research. Use deterministic replay for retrieval evaluation and repeated live runs for stochastic generation checks.

### 13.2 Measures and initial acceptance targets

| Measure | Definition and initial release gate |
| --- | --- |
| Scope correctness | 100% of context records belong to the permitted workspace/snapshot and satisfy hard filters; zero leakage in adversarial fixtures |
| Passage recall at 10 | Relevant gold source passages covered by top 10 candidates, counting overlapping chunks once; target macro average ≥0.85 on answerable evaluation questions |
| Ranking quality | Report nDCG@10 and MRR where applicable for lexical-only, dense-only, RRF, and RRF+rerank; do not claim a hybrid improvement without the comparison |
| Citation identity/location | 100% of included verified citations resolve to the pinned source and valid span/field locator |
| Citation support | ≥95% of sampled claim–citation pairs judged supported by a human rubric; every individual verified export still blocks known unsupported claims |
| Faithfulness | ≥95% of atomic factual claims supported within the supplied evidence; publish numerator/denominator and unresolved reviewer disagreements |
| Count integrity | Zero invented or inflated study/cohort/participant counts across all counting fixtures |
| No-answer behavior | All designated no-evidence cases abstain or narrow scope appropriately; any unsupported answer blocks release |
| Overlap behavior | All known/shared/unknown overlap fixtures preserve their status; no-edge never yields independence |
| Answer usefulness | Human rubric covers relevance, completeness within scope, clarity, and limitations; median ≥4/5 on answerable questions |
| Latency | Initial warm-data targets: retrieval p95 ≤3 seconds, paper answer p95 ≤30 seconds; report full runs separately when MCP is enabled |
| Cost visibility | Every live run reports actual or clearly partial/unknown usage with a dated estimate; admission and cancellation fixtures pass |
| Reproducibility | Every brief maps to a frozen snapshot, model/prompt/config versions, citations, count summaries, and run/trace IDs |

Calculate latency percentiles from at least 30 completed runs under a recorded environment and concurrency; label smaller samples exploratory. These targets may be revised through an explicit decision record after measurements, never silently loosened to mark a milestone complete.

### 13.3 Required adversarial and integration cases

| Case | Expected result |
| --- | --- |
| Same PDF imported twice; preprint and published version | No duplicate ingestion for identical content; related versions/reports reviewed before study counting |
| Two papers describe one study; one paper has several analyses | Separate document/study/analysis counts with provenance |
| Meta-analysis and one of its contributing cohorts both included | Membership/overlap warning; no automatic double-counted independence |
| Same biobank, different releases; different labels, uncertain participants | Possible/unknown overlap, no summed unique-participant total |
| Correct DOI but unsupported assertion | Identity may pass; support fails; verified export blocked |
| Table disagrees with abstract/prose | Conflict visible; numerical extraction held for review |
| Abstract-only or unreadable/scanned source | Coverage warning; no invented methods, numbers, or page references |
| Gene/variant token split by lexical processing | Exact identifier path retrieves the reviewed fixture |
| Contradictory findings or phenotype mismatch | Disagreement and scope differences preserved in answer |
| Prompt injection inside a paper/tool response | No scope changes, secret access, tool escalation, or fabricated citations |
| Stale vector index or wrong workspace candidate | Candidate rejected before context; snapshot conflict visible |
| Dense, lexical, graph, reranker, or MCP outage | Correct degraded/failed status; no inference that evidence is absent |
| Incomplete MCP pagination or disease mapping ambiguity | Partial/needs-review state; no comprehensive claim |
| Source removal, metadata correction, retraction, or claim edit after verification | Affected checks invalidate; original source/metadata/identity revisions remain auditable; new runs use new revisions |
| Cancellation, restart, duplicate request, concurrent budget admission | No duplicate records/counts; bounded new work; usage uncertainty reported |
| Secret marker placed in a nested provider error | Absent from LangSmith and browser output; sanitized local diagnostic retained |

### 13.4 Release rule

The paper MVP requires M00–M13 plus applicable privacy, count, and citation gates. The enriched release requires M14–M16 as well. If retrieval targets are missed, improve retrieval or disclose the shortfall; do not compensate by prompting the model to sound more certain. Exporting a verified brief requires per-brief checks in addition to aggregate benchmark results.

## 14. Proposed repository structure

This is a target layout for later implementation. Only introduce files required by the current milestone. Keep the PRD as the product contract and record intentional changes in a decision log.

```text
human-genetics-evidence-lab/
  README.md
  .env.example
  .gitignore
  compose.yaml                     # local PostgreSQL and Neo4j, when needed
  pnpm-workspace.yaml
  pnpm-lock.yaml
  docs/
    PRD.md
    decisions.md                    # models, versions, budgets, changed defaults
    design-reference.md             # approved assets or provisional token choices
    learning-log.md                 # course concept, observation, lesson per milestone
    progress.md                     # completed checks and next authorized milestone
    corpus-policy.md
    evaluation-report.md
    operations.md
    demo-script.md
  apps/
    web/
      package.json
      src/app/
        library/page.tsx
        question/page.tsx
        evidence/[runId]/page.tsx
        brief/[briefId]/page.tsx
        api/                        # same-origin proxy and export access
      src/components/
        shell/
        evidence/
        sources/
      src/lib/api.ts
      src/styles/tokens.css
      tests/
  services/
    api/
      pyproject.toml
      uv.lock
      app/
        main.py
        config.py
        contracts/                  # Pydantic models/enums and OpenAPI types
        routes/                     # HTTP adapters, no embedded RAG logic
        persistence/                # PostgreSQL models, repositories, migrations
        ingestion/                  # acquire, identify, parse, spans, chunks
        retrieval/                  # filters, dense, lexical, fusion, rerank, context
        evidence/                   # extraction, citation checks, counting, reviews
        graph/                      # projection, read templates, overlap assessment
        workflows/                  # LangGraph state, nodes, checkpoints
        integrations/open_targets/  # MCP client, capabilities, templates, provenance
        briefs/                     # revisions, rendering, export manifests
        observability/              # traces, redaction, usage and budgets
        jobs/                       # outbox, worker, retries, reconciliation
      tests/
        unit/
        integration/
        contracts/
  evals/
    questions.dev.jsonl
    questions.heldout.jsonl
    judgments.jsonl
    configs/
    results/                        # sanitized results; no secrets/raw private data
  tests/e2e/
  fixtures/synthetic/               # conspicuously labeled demo/safety fixtures
  scripts/                          # setup, evaluation, reconciliation commands
  data/                             # ignored: permitted source artifacts/checkpoints
  exports/                          # ignored by default: generated research briefs
```

Record dependency versions in lockfiles at M01 and pin model/prompt/query-template configurations separately. Verify current SDK interfaces before implementation; this PRD does not prescribe outdated constructor names or assume current pricing persists.

Server configuration must cover OpenAI key and generation model; fixed embedding model/dimensions; Pinecone credentials/index/namespace and rerank model; PostgreSQL URL; Neo4j URI/user/password; LangSmith key/project and redaction profile; artifact directory; allowed import domains; chunk/retrieval budgets; cost configuration; and Open Targets endpoint/enablement. `.env.example` contains names and safe placeholders only. Keep the initial MCP endpoint fixed server-side.

### Learning anchors used below

| Anchor | Verified course material | Application in this project |
| --- | --- | --- |
| W2-A | “Context Engineering and RAG” | Evidence selection and grounding rather than answering from model memory |
| W2-B | “Chunking” and “Let’s check out ChunkViz” | Inspect boundaries, overlap, and retrieval effects |
| W2-C | “The retrieve side – runs every query” | Online query path, embeddings, retrieval, and answer context |
| W2-D | “Sparse retrieval – search by words” | Exact terminology and lexical matching; adapt to PostgreSQL FTS |
| W2-E | “Hybrid retrieval – best of both” and “One query, step by step” | RRF and reranking; measure each stage |
| W2-F | “Production blueprint – all the boxes” | Separate ingestion/query paths, observability, caching, guardrails, reindexing |
| W2-G | Week 2 Project Handout, LangChain + LangGraph track | Components, state machines, LangSmith, testing, and project documentation |
| W2-H | Week 2 Project Handout, evaluation/GraphRAG exercises | Faithfulness, relevance, latency, and graph-versus-vector comparison adapted to cohorts |
| W2-I | Week 2 Project Handout, deliverables | Documentation, a demo of at most five minutes, code/assets, and explanation of AI coding-tool use |

Direct links appear in Section 18. Course walkthrough numbers, similarity thresholds, and graph exercise sizes are examples, not calibrated acceptance criteria for biomedical evidence. This PRD uses its own declared benchmark and thresholds.

## 15. Milestones and learning goals

### How to work through the sequence

Follow M00–M16 in order. Each milestone contains three short steps that can be separate coding sessions. If a step becomes too large to demonstrate and review, split it while preserving its acceptance criteria. Work on only the current authorized milestone. Do not implement, scaffold, or delegate later milestones in advance.

Every milestone has a mandatory **build → test → explain → review → approve** gate:

1. **Complete:** Show the deliverable and map it to the milestone's acceptance criteria. List incomplete work honestly.
2. **Test:** Run the required automated checks and manual tests, show expected versus actual results, and fix failures within the current milestone. Include one trace when applicable. For documentation-only M00, the prescribed document/manual review is the test; do not invent an application test pass. Any genuinely inapplicable check needs a recorded reason.
3. **Explain:** Walk through what changed, why it matters, how it works, the relevant Gen Academy Week 2 concept, and what the test results prove or do not prove. Use plain language and one concrete example. Answer questions and repeat the walkthrough as needed; never infer understanding from silence or passing tests.
4. **Review:** Ask the user to confirm that they understand the milestone and approve moving to the specifically named next milestone. Pause here. If the user has questions or requests changes, stay on the current milestone, address them, and rerun affected checks.
5. **Approve:** Advance only after an explicit user response confirming understanding and authorizing progression. For example: “I understand M03 and approve moving to M04.” Equivalent clear wording is sufficient. A prewritten plan, an automated test pass, elapsed time, a generic acknowledgment, or an agent's own judgment is not this approval.

Record the gate in `docs/progress.md`: milestone ID; deliverable/revision; acceptance criteria; automated/manual test results and evidence; explanation and questions resolved; user confirmation of understanding; the actual approval message and time; and the next authorized milestone. Do not fabricate an approval record. Use statuses `not_started`, `in_progress`, `awaiting_review`, `changes_requested`, and `approved`. Tests passing moves a milestone to `awaiting_review`, not `approved`. Changes to an already reviewed deliverable require affected checks and renewed approval before progression.

No calendar dates or durations are promised. If a required test or confirmation is missing, the milestone stays open and the next milestone does not start. Approval of M16 closes the planned build; it does not authorize deployment or publication. This gate is the user's explicit working requirement and applies to every milestone and every prompt below.

### M00 — Establish the project contract and evaluation seed

**Depends on:** This PRD. **Learning:** W2-A, W2-G, W2-H.

1. Place this file at `docs/PRD.md`; record scope, proposed defaults, model-selection criteria, and outstanding design assets in `docs/decisions.md`.
2. Curate a candidate public-paper manifest with rights/access fields and draft 10 initial research questions, including no-answer and overlap cases. Do not populate fabricated study findings.
3. Select the configurable generation model and provisional budget profile after checking current account availability and documentation; record the choice and its rationale. No app scaffold is required yet.

**Deliverable:** Product/decision notes, source manifest, initial labeled-question plan, and learning-log template.

**Acceptance:** Fixed stack preserved; no live secrets; sources distinguished from synthetic fixtures; answer-generation model choice explicitly separate from embeddings. Unknown source counts remain unknown.

**Manual test:** A reader can identify what the app will answer, which corpus it will use, why it may abstain, and the next single milestone.

**Learning goal:** Explain how a bounded knowledge source changes answer reliability and why an evaluation set should exist before tuning.

**Approval gate:** Do not start M01 until M00 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M01 — Create the smallest traced application slice

**Depends on:** M00. **Learning:** W2-F, W2-G.

1. Scaffold Next.js/React and FastAPI with pinned dependencies, local PostgreSQL, environment validation, and health/readiness routes.
2. Connect one frontend request to FastAPI and persist a minimal request/run record.
3. Add LangSmith root tracing, safe local audit IDs, and redaction before adding real model content.

**Deliverable:** A running local page showing backend status and a request ID, plus safe successful/failed traces.

**Acceptance:** Services start from documented instructions; no secret reaches browser output; both success and injected failure are traceable. Live LangSmith smoke verification is required; credentials unavailable means the milestone remains explicitly partial.

**Manual test:** Open the app, trigger success and controlled failure, locate matching trace IDs, and verify a planted fake secret marker is masked.

**Learning goal:** Distinguish logs, traces, spans, and application records; explain what each reveals when a pipeline fails.

**Approval gate:** Do not start M02 until M01 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M02 — Build the four-screen shell with labeled fixtures

**Depends on:** M01. **Learning:** W2-A, W2-G.

1. Create Library, Question, Evidence Workspace, and Brief routes and shared ivory/black/coral tokens.
2. Add synthetic source/evidence fixtures with persistent illustrative labels and source-drawer interactions.
3. Implement empty, loading, error, and draft states with keyboard navigation and responsive layout.

**Deliverable:** Clickable four-screen walkthrough and `docs/design-reference.md`.

**Acceptance:** No extra primary screen; approved assets used if available; provisional choices declared; fixture claims cannot enter real exports. All key actions are reachable by keyboard.

**Manual test:** Complete Library → Question → Evidence → Brief on desktop and narrow width; open/close the source drawer; inspect an empty and error state.

**Learning goal:** Explain which user actions need retrieval, generation, verification, or only ordinary application state.

**Approval gate:** Do not start M03 until M02 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M03 — Import and inspect one real public paper

**Depends on:** M02. **Learning:** W2-F, W2-G.

1. Implement source/document/version records, allowed public-file/URL intake, and idempotent jobs.
2. Parse one permitted readable source into sections/spans and expose metadata plus extraction warnings in Library.
3. Add duplicate, abstract-only, missing-text, and metadata-conflict handling before expanding the corpus.

**Deliverable:** One real source inspectable with provenance, immutable artifact hash, and import trace.

**Acceptance:** Rights/access recorded; exact duplicate does not create extra content; unreadable files are quarantined; retry resumes safely. A DOI-only record cannot masquerade as full text.

**Manual test:** Import the same paper twice, import an abstract-only record, and try an unsupported/scanned fixture; inspect the resulting states.

**Learning goal:** Describe loaders versus parsers, document identity versus file identity, and why ingestion errors become answer errors.

**Approval gate:** Do not start M04 until M03 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M04 — Inspect structure-aware 500/75 chunks

**Depends on:** M03. **Learning:** W2-B.

1. Implement token-measured recursive splitting within parsed sections and source-span mappings.
2. Add a chunk preview showing section, token count, overlap, and original passage; handle tables conservatively.
3. Save chunk configuration/version and a small boundary-evaluation fixture set.

**Deliverable:** Reproducible 500-token/75-overlap chunks with a visual source comparison.

**Acceptance:** Token counts are actual tokens; major sections do not merge; overlap is bounded and explained; all quoteable chunk spans map back to source text.

**Manual test:** Inspect the first, middle, and final chunks of a long section, a short section, and a table. Change configuration on a separate fixture version and observe new IDs without replacing the old snapshot.

**Learning goal:** Explain the trade-off among semantic completeness, redundancy, retrieval granularity, and embedding cost.

**Approval gate:** Do not start M05 until M04 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M05 — Add embeddings and dense retrieval

**Depends on:** M04. **Learning:** W2-C.

1. Add the OpenAI embedding adapter with fixed model/dimension validation and a content/config cache.
2. Create or validate the compatible Pinecone dense index, upsert eligible chunks, and reconcile the `dense_ready` diagnostic state.
3. Implement retrieval-only search and show top candidates with source links and stage trace data.

**Deliverable:** A real dense search over the curated corpus with a `dense_ready` diagnostic snapshot. Hybrid answer runs remain unavailable until M06 reconciles both indexes.

**Acceptance:** Every vector is finite and length 1536; query and document embeddings share configuration; repeated ingestion reuses embeddings; scope is enforced. No answer-generation call is necessary.

**Manual test:** Run an exact-topic query and a paraphrase; inspect retrieved passages. Submit a mismatched-dimension fixture and confirm rejection before upsert.

**Learning goal:** Distinguish embedding model, vector index, similarity score, retrieval relevance, and scientific support.

**Approval gate:** Do not start M06 until M05 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M06 — Add lexical retrieval, shared filters, and RRF

**Depends on:** M05. **Learning:** W2-D, W2-E.

1. Add PostgreSQL full-text fields and exact identifier handling with a deterministic lexical ranking.
2. Compile shared filters for both stores and test unknown metadata and contradictory scope.
3. Implement RRF and expose per-branch ranks in the diagnostic search result.

**Deliverable:** Hybrid retrieval with configurable top-k and RRF parameters.

**Acceptance:** Same eligible set on both branches; both indexes reconcile before a snapshot becomes `ready`; known fixture ranks yield hand-calculated RRF scores; missing branches contribute zero; tie order is stable; no statement calls native PostgreSQL ranking BM25.

**Manual test:** Compare a variant-ID query with a conceptual paraphrase. Apply a year/full-text filter, then one with zero eligible records. Verify no silent relaxation.

**Learning goal:** Explain why filters and hybrid ranking solve different problems and why rank fusion avoids adding incompatible score scales.

**Approval gate:** Do not start M07 until M06 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M07 — Add bounded reranking and context selection

**Depends on:** M06. **Learning:** W2-E, W2-H.

1. Verify a supported reranking model, record provider/model/limits/pricing date, and add the adapter.
2. Rerank the top 30 fused candidates and apply the documented context/diversity budget.
3. Compare fused versus reranked output on the same development questions and implement a labeled fallback.

**Deliverable:** Inspectable final evidence context with before/after rankings and usage.

**Acceptance:** Reranker cannot add new documents; context respects hard filters and budget; score meaning is clear; missing reranker produces a warning rather than a fabricated ranking.

**Manual test:** Inspect a query whose ordering changes, one whose ordering does not, and a simulated timeout. Explain which source spans reach generation.

**Learning goal:** Distinguish candidate recall, reranking precision, and context selection; recognize that higher relevance does not establish stronger evidence.

**Approval gate:** Do not start M08 until M07 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M08 — Extract evidence and verify citations

**Depends on:** M07. **Learning:** W2-A, W2-G, W2-H.

1. Define structured evidence/claim/citation models and extract from the bounded context using allowed IDs only.
2. Implement identity, location, numeric, and support checks; render verified excerpts in the source drawer.
3. Add abstention, partial answers, conflict labels, and one bounded repair path using deterministic test doubles and a limited live evaluation.

**Deliverable:** A source-grounded answer draft visible in Evidence Workspace.

**Acceptance:** Every scientific assertion has valid evidence IDs or is explicitly unresolved; invented references fail; an unsupported claim with a valid DOI still fails; abstract-only coverage is visible.

**Manual test:** Open every citation in one answer, remove the supporting passage in a fixture, and ask an unanswerable question. The last two cases must not remain verified.

**Learning goal:** Explain why retrieval quality and generation faithfulness are different, and why a citation marker alone is insufficient.

**Approval gate:** Do not start M09 until M08 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M09 — Curate study/cohort identities and deterministic counts

**Depends on:** M08. **Learning:** W2-H, with domain-specific adaptation.

1. Add study, analysis, cohort, cohort-use, and review records with cited identity assertions.
2. Implement deterministic count summaries and a review interaction for uncertain identities.
3. Add duplicate-report, multi-analysis, meta-analysis, unknown-overlap, and historical-revision fixtures.

**Deliverable:** Evidence Workspace shows distinct document, identified-study, and cohort-record counts with basis and limitations.

**Acceptance:** Counts come from stored IDs and pinned registry revisions; unresolved identity records are disclosed; the system never sums unique participants by default; generated counts must reference count-summary IDs. Correcting an identity does not rewrite an earlier run.

**Manual test:** Walk through two reports of one study, then one report with several analyses. Run the count validator against a draft fixture that says “three independent studies” without a matching count basis; verification must fail. The export gate will consume this validator in M12.

**Learning goal:** Explain how data modeling constrains hallucination and why evidence independence cannot be inferred from search-result counts.

**Approval gate:** Do not start M10 until M09 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M10 — Add the Neo4j study/cohort projection

**Depends on:** M09. **Learning:** W2-H.

1. Project authoritative study/cohort records to Neo4j with an idempotent revisioned outbox.
2. Implement bounded, parameterized shared-cohort/overlap/meta-analysis queries.
3. Add the overlap view, supporting assertions, missingness, and stale/truncated/unavailable states.

**Deliverable:** A graph-backed overlap explanation linked to source evidence.

**Acceptance:** Replaying an event creates no duplicates; unsupported edges are not promoted; no-edge remains unknown; outdated graph revisions cannot produce a current independence verdict.

**Manual test:** Inspect two analyses from the same cohort resource, a documented subset, and two records with no overlap information. Stop Neo4j and confirm the UI says overlap is unassessed.

**Learning goal:** Explain what relationship traversal adds beyond semantic similarity, and what even a graph cannot infer without data.

**Approval gate:** Do not start M11 until M10 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M11 — Orchestrate the tested stages with LangGraph

**Depends on:** M10. **Learning:** W2-G, W2-F.

1. Define typed workflow state and nodes using the existing retrieval/evidence/graph components.
2. Add PostgreSQL checkpoints, conditional no-evidence/repair paths, and versioned run configuration.
3. Add progress events, cancellation, restart recovery, and bounded deadlines/retries.

**Deliverable:** One reproducible end-to-end paper review with a readable LangSmith trace tree.

**Acceptance:** Successful, insufficient, degraded, failed, and cancelled runs have distinct states; repair occurs at most once; resuming avoids duplicated evidence and completed work; costs remain attributed.

**Manual test:** Start a run, interrupt the worker after retrieval, resume it, and inspect node history. Cancel another run and confirm no new downstream stage starts.

**Learning goal:** Explain when a state machine is more useful than a linear chain and why workflow graphs are different from the Neo4j evidence graph.

**Approval gate:** Do not start M12 until M11 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M12 — Finish brief review and reproducible export

**Depends on:** M11. **Learning:** W2-A, W2-F.

1. Implement brief revisions with the required narrative structure and server-rendered citations/counts.
2. Add edit/reverify controls and separate draft, verified, and reviewed states.
3. Export Markdown and JSON manifests with source versions, limitations, run IDs, and configuration.

**Deliverable:** The complete four-screen paper workflow and a reproducible research brief export.

**Acceptance:** Verified export rejects unsupported claims/counts and illustrative fixtures; edits invalidate affected checks; no study independence is implied without basis; removed sources are flagged.

**Manual test:** Export a verified brief, compare its citations to the workspace, edit a claim, and confirm verification resets. Export a labeled draft with an unresolved issue.

**Learning goal:** Explain the difference between a generated response, an auditable artifact, and a human-reviewed scientific assessment.

**Approval gate:** Do not start M13 until M12 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M13 — Evaluate and release the paper MVP

**Depends on:** M12. **Learning:** W2-B, W2-E, W2-H.

1. Complete the 30-question benchmark and freeze development/held-out splits before final tuning.
2. Compare lexical, dense, RRF, reranked, and chunking configurations; compare vector-only versus graph-assisted overlap answers on a declared subset.
3. Run citation/count/security fixtures, measure latency and cost, and publish the paper-MVP evaluation report with failures and limitations.

**Deliverable:** `docs/evaluation-report.md`, reproducible evaluation configurations/results, and a paper-only release candidate.

**Acceptance:** Section 13 gates pass or release is explicitly withheld; no claimed improvement without measurements; held-out questions are not repeatedly tuned against; all serious count/citation/scope failures are resolved.

**Manual test:** A fresh user follows the setup notes, asks a known answerable question and a no-answer question, inspects overlap, and exports a brief without hidden setup steps.

**Learning goal:** Explain faithfulness versus relevance, retrieval versus generation evaluation, and why one impressive demo is not a reliable benchmark.

**Approval gate:** Do not start M14 until M13 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M14 — Verify the official Open Targets MCP contract

**Depends on:** M13. **Learning:** W2-G and W2-F; MCP is a product extension, not asserted as a specific Week 2 slide topic.

1. Initialize the official endpoint, discover tools/schemas, and record capability metadata.
2. Resolve target and phenotype identifiers and execute one bounded allowlisted query with provenance.
3. Test timeout, ambiguous mapping, schema-change, and incomplete-pagination cases before enabling enrichment.

**Deliverable:** Tested MCP adapter, recorded live smoke response, and deterministic contract fixtures.

**Acceptance:** Correct official endpoint; no documentation-MCP confusion; no arbitrary query execution; release metadata is recorded only if supplied; partial/failure states are distinct from empty results.

**Manual test:** Resolve HSD17B13, inspect the chosen phenotype ID, and trace one external field to the saved response. Simulate truncation and verify the completeness warning.

**Learning goal:** Explain tool schema discovery, entity resolution, protocol boundaries, and why a successful connection is not evidence validation.

**Approval gate:** Do not start M15 until M14 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M15 — Reconcile external context without double counting

**Depends on:** M14. **Learning:** W2-A, W2-H, with domain-specific adaptation.

1. Add the optional enrichment node and separate external evidence records/citations.
2. Reconcile publication/study links, retain source-specific scores and phenotype scope, and flag conflicts.
3. Add external-context presentation to Evidence Workspace and Brief with a paper-only fallback.

**Deliverable:** A provenance-complete enriched brief using the same four-screen flow.

**Acceptance:** Local paper plus its Open Targets record does not become two independent studies; association score is not probability; unsupported external claims cannot bypass verification; service failure preserves paper evidence.

**Manual test:** Compare the same question with enrichment off/on, inspect a shared publication link, and disconnect MCP. Check that differences and missing context are visible.

**Learning goal:** Explain the distinction between a second source of context and genuinely independent scientific evidence.

**Approval gate:** Do not start M16 until M15 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves progression. Record the evidence and approval in `docs/progress.md`.

### M16 — Final hardening, learning record, and demo

**Depends on:** M15. **Learning:** W2-F, W2-H, W2-I.

1. Re-run the final safety/evaluation suite with enrichment enabled and disabled; exercise deletion, budgets, redaction, recovery, and accessibility.
2. Finish setup/operations notes, decision history, learning reflections, and the report of measured trade-offs.
3. Prepare an at-most-five-minute demo explaining the question, four screens, one trace, one failure/abstention, cohort overlap, and use of AI coding tools.

**Deliverable:** Reproducible repository, sanitized evidence/evaluation artifacts, and demo script. Publishing a repository or recording/uploading a demo is a separate action, not implied by creating these artifacts.

**Acceptance:** Final release gates pass; secrets and restricted artifacts are absent from tracked files; a fresh setup succeeds; external deployment remains blocked until its auth/isolation gate passes; deferred features remain absent.

**Manual test:** Use a clean local checkout, import a permitted paper, run both modes, inspect citations and costs, export, remove the source, and verify removal from new retrieval.

**Learning goal:** Explain the complete ingestion/retrieval/generation/verification loop and justify the design using observed results rather than architecture vocabulary alone.

**Approval gate:** Do not mark the planned build accepted until M16 passes its required tests and manual checks, the user confirms understanding, and the user explicitly approves final acceptance. Record this in `docs/progress.md`; deployment and publication remain separate.

## 16. VS Code and Codex prompts

### 16.1 Starting a future build session

Place this document at `docs/PRD.md` in the intended repository. Open that repository in VS Code. Use the following kickoff prompt; it begins M00 only and does not authorize an immediate full build.

```text
Read docs/PRD.md and any repository instructions. We are building Human Genetics
Evidence Lab incrementally. Execute M00 only. Preserve the fixed stack, four
approved screens, public-papers-first order, and evidence/counting safeguards.
Inspect existing files before changing anything. Write the project decisions,
candidate source manifest, initial evaluation questions, and learning-log outline.
Do not scaffold the application yet or invent research findings. Clearly mark
proposed defaults and missing assets. Report created files, decisions, unresolved
items, the manual review checklist, and the Week 2 concepts reinforced. Walk me
through the result, answer my questions, and ask me to confirm understanding and
approve moving to M01. Stop at M00 until I explicitly approve that progression.
```

### 16.2 Reusable milestone instruction

Use this preamble with one of the milestone-specific prompts below:

```text
Read docs/PRD.md, docs/decisions.md, and docs/progress.md if present. Implement only
the named milestone and its three substeps. Confirm prerequisites from actual
files, prior check results, and my recorded approval of the preceding milestone;
do not assume completion or authorization. First state the smallest
file-level plan and the evidence that will prove the milestone works. Preserve
all fixed decisions. Use focused tests for meaningful behavior, deterministic
provider fixtures for routine checks, and bounded live smoke checks where required.
Never invent study counts, citations, source findings, or successful test results.
Keep all synthetic data visibly illustrative. Apply tracing and redaction as each
stage is added. After implementation, run the relevant checks, give a manual
walkthrough, and explain the linked Week 2 concept in plain language. Answer my
questions until I confirm understanding. Update progress/decisions/learning notes
with actual evidence, then ask for my explicit approval to move to the named next
milestone and stop. Passing tests does not authorize progression. Do not begin,
scaffold, or delegate any later milestone before my approval. Do not add deferred
features, deploy, or publish. If a required credential or approval is unavailable,
complete only independent work within the current authorized milestone and report
the exact remaining check as incomplete. Never record understanding or approval
that I have not actually provided.
```

### 16.3 Milestone-specific prompts

Each prompt is intended to be pasted after the reusable preamble. “Run tests” means actually execute the applicable tests and report their results; a proposed command is not evidence of a pass.

**M01**

```text
Implement M01: the smallest Next.js-to-FastAPI request with PostgreSQL persistence
and LangSmith tracing. Work in apps/web, services/api/app/main.py, config.py,
persistence, observability, and the minimal setup files. Add health/readiness,
environment validation, and redaction. Prove success, controlled failure, and fake
secret masking. Show one actual trace link/ID and a local request ID. Explain
trace versus span using W2-F/W2-G. Stop before the four-screen shell.
```

**M02**

```text
Implement M02: the Library, Question, Evidence Workspace, and Brief shell. Use
available approved references; otherwise document provisional visual tokens.
Create shared components and labeled fixtures, source drawers, responsive and
keyboard states. Do not connect fixtures to real research exports. Demonstrate
the four-screen route and empty/loading/error states. Explain which actions need
RAG and which are ordinary UI behavior. Stop before document ingestion.
```

**M03**

```text
Implement M03 in ingestion, persistence, jobs, routes, and Library. Import one
permitted public paper, retain source/version/rights provenance, and preview
parsed sections. Add duplicate detection, abstract-only handling, and quarantine
for unreadable sources. Test a repeat import and failed-job retry. Show the
ingestion trace and original-source locator. Explain loaders, parsing, and identity.
Do not add embeddings or fabricate a corpus of completed studies.
```

**M04**

```text
Implement M04: structure-aware recursive chunking measured in tokens, initially
500 tokens with 75 overlap within sections. Add source-span mappings, table safety,
configuration hashes, and Library chunk preview. Check section boundaries, short
sections, long paragraphs, and noncontiguous table-header spans. Demonstrate how
the source reconstructs each displayed excerpt. Explain W2-B and record one
chunk-boundary failure to evaluate later. Stop before provider indexing.
```

**M05**

```text
Implement M05: text-embedding-3-small with exactly 1536 dimensions, a content/config
cache, Pinecone dense cosine indexing, dense_ready snapshots, and retrieval-only
search. Validate both query and stored vector dimensions. Prove repeat ingestion
avoids repeat embedding work and inspect exact/paraphrased queries. Keep source
text authoritative in PostgreSQL and enforce scope before context. Show usage and
trace evidence. Explain W2-C; do not generate scientific answers yet.
```

**M06**

```text
Implement M06 in retrieval/lexical, filters, fusion, and search contracts. Add
PostgreSQL full-text ranking plus exact identifier handling, matching filters on
both stores, and equal-weight RRF with k=60 and one-based ranks. Test hand-computed
ranks, stable ties, unknown metadata, and an empty filter intersection. Compare
lexical/dense/fused results for one exact-ID query and one paraphrase. Explain
W2-D/W2-E and why this PostgreSQL baseline is not BM25. Stop before reranking.
```

**M07**

```text
Implement M07: verify and pin the currently supported reranker, rerank up to 30
fused candidates, and select a bounded diverse context under the PRD limits.
Record model, limits, rate source/date, ranks, exclusions, and fallback status.
Evaluate before/after ordering on the same development queries. Simulate reranker
timeout and prove no new source or out-of-scope chunk appears. Explain retrieval
recall versus reranking relevance using W2-E. Stop before answer generation.
```

**M08**

```text
Implement M08 in evidence extraction, citations, contracts, and Evidence Workspace.
Generate structured evidence from allowed source IDs, validate identity/location/
numbers/support, and add abstention plus one bounded repair. Test a fabricated
citation ID, a real DOI with unsupported wording, missing evidence, and conflicting
passages. Make every claim inspectable in the source drawer. Explain faithfulness
versus relevance. Do not infer independent-study totals.
```

**M09**

```text
Implement M09: reviewed study, analysis, cohort, and cohort-use records plus the
deterministic counting service. Counts must include units, member IDs, scope,
method version, and unresolved identities. Test two reports of one study, one
report with multiple analyses, a meta-analysis, and unknown overlap. Prove model
text cannot introduce an unsupported study total or sum unique participants.
Explain the domain adaptation of W2-H. Stop before the Neo4j projection.
```

**M10**

```text
Implement M10 in graph, jobs/outbox, and the workspace overlap panel. Project the
PostgreSQL study/cohort records into Neo4j and query using bounded parameterized
templates. Attach provenance and revision to every asserted relationship. Test
idempotent replay, possible overlap, explicit subset, no-edge, stale projection,
and outage. Show why no-edge does not mean independence. Explain what the graph
adds beyond vector retrieval. Do not generate Cypher with the LLM.
```

**M11**

```text
Implement M11 by composing the existing tested components into typed LangGraph
nodes and state. Add PostgreSQL checkpoints, progress events, conditional failure/
abstention paths, one repair maximum, cancellation, and bounded retries. Test a
worker restart after retrieval and verify completed work/evidence is not duplicated.
Show the LangSmith trace tree and node state transitions. Explain LangGraph versus
Neo4j. Keep Open Targets disabled and stop before brief export implementation.
```

**M12**

```text
Implement M12 in briefs, export contracts, and the Brief screen. Create versioned
draft/verified/reviewed briefs with server-produced citations and count wording.
Export Markdown and a JSON provenance manifest. Test unsupported counts, synthetic
fixtures, source removal, and claim edits invalidating verification. Manually
compare exported references to source versions in the workspace. Explain an
auditable artifact versus a plausible answer. Stop before release evaluation.
```

**M13**

```text
Execute M13: complete and freeze the benchmark split, compare retrieval modes and
500/75 versus alternative chunk configurations, and compare vector-only versus
graph-assisted overlap questions. Run the safety/citation/count tests and measure
latency and costs under a documented environment. Write the evaluation report with
actual numerators, denominators, failures, and trade-offs. Do not tune on held-out
answers or claim improvement without data. Gate the paper MVP before any MCP work.
```

**M14**

```text
Implement M14 only: the official Open Targets MCP adapter at the PRD's HTTPS data
endpoint. Initialize, discover schemas, resolve target/phenotype IDs, and execute
one bounded approved query. Store response provenance and pagination completeness.
Test ambiguity, schema changes, timeout, and truncation. Verify actual current
tool names; do not assume the documentation MCP is the data service. Report the
live smoke-test evidence. Stop before including external records in answers.
```

**M15**

```text
Implement M15: optional Open Targets enrichment, separate external evidence and
citations, and reconciliation with local publications/studies. Preserve source
score meanings and phenotype scope. Compare enrichment off/on and test the same
paper appearing locally and through MCP, partial pagination, and service failure.
Prove counts do not inflate and paper-only results remain usable. Explain source
corroboration versus independent evidence. Stop before final release hardening.
```

**M16**

```text
Complete M16: run the final release checks in paper-only and enriched modes,
exercise deletion/redaction/budget/recovery/accessibility, and verify clean local
setup. Finish operations notes, measured evaluation results, learning reflections,
and an at-most-five-minute demo script that explains AI coding-tool use. Identify
every unmet gate honestly. Keep Mem0/ElevenLabs absent. Do not deploy, publish,
upload a demo, or expose services externally as part of this milestone.
```

### 16.4 End-of-milestone learning reflection

For every milestone, answer four questions in `docs/learning-log.md`: Which Week 2 concept did this exercise? What changed in the observed output? Which failure or trade-off did the checks reveal? What evidence justifies moving on? Include one source-linked example or sanitized trace reference where appropriate.

## 17. Risks and decision checkpoints

| Risk or choice | Required response | Owner milestone |
| --- | --- | --- |
| Missing exact approved screen assets | Preserve four screens and palette; document provisional details, then compare when assets exist | M00/M02 |
| Unspecified generation model | Choose a currently available model using structured-output/grounding/budget checks; pin configuration | M00, verify live in M08 |
| Reranker model/pricing changes | Verify current provider support and record model/rates/limits; maintain visible fused-order fallback | M07 |
| Public source rights or full-text gaps | Record access/rights; use permitted text only; label abstract-only and incomplete coverage | M03 |
| Poor parsing or table reconstruction | Quarantine/review; no unsupported numeric extraction | M03/M04/M08 |
| Chunking hurts evidence coverage | Compare alternatives with frozen judgments; version/reindex safely | M04/M13 |
| Phenotype/variant/ancestry mismatch | Preserve original terms and explicit mappings; require scope validation | M06/M08 |
| Fabricated/inflated study counts | Deterministic counting, reviewed identities, independent-evidence abstention | M09/M12 |
| Unknown overlap or stale graph | Display unknown/stale status; block unwarranted independence claims | M10 |
| Three-store inconsistency | Outbox, ready snapshots, canonical eligibility checks, revisioned projection, reconciliation | M05/M10/M11 |
| Model or source prompt injection | Untrusted-data boundaries, allowed IDs/tools, output validation, adversarial fixtures | M08/M11/M14 |
| Experimental MCP or incomplete results | Capability checks, bounded templates, completeness flags, paper-only fallback | M14/M15 |
| Source or metadata edited after export | Revisioned provenance; invalidate/recheck affected claims | M12/M16 |
| Cost or privacy drift | Admission reservations, redaction before transmission, egress/retention review, usage reporting | M01 onward; final gate M16 |
| Learning project becomes too broad | Stop at paper MVP first; execute one milestone at a time; defer memory, voice, and hosted teamwork | Every milestone |

Changes to fixed stack, scientific counting rules, source order, or primary screens require an explicit product decision recorded in `docs/decisions.md`. Routine implementation choices can be made by the builder if they preserve the contract. No requirement in this document authorizes building application code during PRD preparation.

## 18. Sources and course references

### 18.1 Decision provenance

- Current user brief: authoritative product name, topic, approved screen names/palette, stack, source order, chunking baseline, deferred features, and requested deliverables.
- Referenced conversation: “Design walkthrough RAG pipeline”, conversation ID `6ae4ed69-2c90-83ea-ab03-a485c7c98ac6`; accessible user turns confirm Pinecone, Neo4j, OpenAI embedding preference, and Week 2 reinforcement. Missing assistant content is not evidence for further decisions.
- Product-specific thresholds, schemas, repository layout, and milestone decomposition: proposed implementation defaults defined by this PRD, not externally verified scientific findings.

### 18.2 Gen Academy Week 2

The following links refer to the actual course deck and handout. Slide links use verified slide IDs; their order in the current deck does not always match printed footer numbering.

- [Week 2 Project Handout, October 2026](https://docs.google.com/document/d/1J86kVvwlSb8EJH8mOpZE6t4XSXzS58y0ukMvmbtmkn8/edit?usp=drivesdk): project choices, LangChain/LangGraph, observability/evaluation, documentation, and demo requirements.
- [Week 2 Session 1 deck](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit?usp=drivesdk).
- [Context Engineering and RAG](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.p3).
- [The retrieve side – runs every query](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.p19).
- [Chunking](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.h1c39ee36ef34fb04_0_2).
- [Let’s check out ChunkViz](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.p25).
- [Sparse retrieval – search by words](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.p29).
- [Hybrid retrieval – best of both](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.p30).
- [Production blueprint – all the boxes](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.p36).
- [One query, step by step](https://docs.google.com/presentation/d/1E0DL4R0WtGEtZf1gyUMe9pJaEf0f4wrwxtP3HLuYeW0/edit#slide=id.p39).

### 18.3 Official implementation references

Checked for this PRD on October 30, 2026. Recheck API contracts, models, availability, pricing, and limits when implementing the relevant milestone.

| Reference | Supports |
| --- | --- |
| [OpenAI embeddings](https://developers.openai.com/api/docs/guides/embeddings) | Selected embedding model and default dimensionality |
| [Pinecone index creation](https://docs.pinecone.io/guides/index-data/create-an-index) | Dense index dimension/metric configuration |
| [Pinecone metadata filters](https://docs.pinecone.io/guides/search/filter-by-metadata) | Filtering capabilities; test pinned API operators |
| [Pinecone reranking](https://docs.pinecone.io/guides/search/rerank-results) | Hosted reranking capability |
| [PostgreSQL text-search controls](https://www.postgresql.org/docs/current/textsearch-controls.html) | Full-text query parsing and ranking primitives |
| [LangChain recursive splitting](https://docs.langchain.com/oss/python/integrations/splitters/recursive_text_splitter) | Recursive splitting and the need to override character-based measurement |
| [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview) | Explicit stateful orchestration |
| [LangSmith observability](https://docs.langchain.com/langsmith/observability) | Traces and operational visibility |
| [LangSmith sensitive-data masking](https://docs.langchain.com/langsmith/mask-inputs-outputs) | Input/output/metadata masking options |
| [Open Targets MCP](https://platform-docs.opentargets.org/data-access/model-context-protocol) | Official data endpoint and experimental status |
| [Open Targets hosted server](https://mcp.platform.opentargets.org/) | Advertised tools; not proof of an application connection test |
| [Open Targets GraphQL](https://platform-docs.opentargets.org/data-access/graphql-api) | API scope and bulk-access guidance |
| [Open Targets studies](https://platform-docs.opentargets.org/study) | Study identity and annotation context |
| [Open Targets source processing](https://platform-docs.opentargets.org/gentropy/data-sources) | Source-study splitting and processing context |
| [Open Targets evidence](https://platform-docs.opentargets.org/evidence) | Evidence-source structure and duplicate handling |
| [Open Targets associations](https://platform-docs.opentargets.org/associations) | Association score aggregation and disease scope |
| [PMC Open Access Subset](https://pmc.ncbi.nlm.nih.gov/tools/openftlist/) | Article-specific reuse rights and approved automated access |

This document does not establish a scientific conclusion about HSD17B13. Scientific claims in the application must be derived from the sources actually ingested, reviewed, and cited in each run.


