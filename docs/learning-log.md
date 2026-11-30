# Learning log

## M00 — Establish the contract before building

Date: October 30, 2026. Learner understanding was subsequently confirmed with “confirmed undertsanding - move to M01”. Course anchors below come from [PRD learning anchors and references](PRD.md#learning-anchors-used-below); the course deck was not independently re-reviewed in this milestone.

### Which Week 2 concept did this exercise?

- **W2-A, context engineering and RAG:** RAG means retrieval-augmented generation. First find relevant passages in an allowed collection, then give them to the model as context for an answer. Choosing the collection and its limits is part of designing the answer.
- **W2-G, components and project documentation:** A written contract gives each later component a clear job. LangChain supplies reusable document/retrieval components; LangGraph will coordinate steps and state. M00 defines the agreement without implementing either.
- **W2-H, evaluation:** Write representative questions and expected behavior before tuning. Otherwise it is easy to keep changing the system until one favorite example looks good, without noticing failures elsewhere.

### What changed in the observed output?

We now have decisions, a candidate reading list, ten draft research questions, and an explicit progress record. There is still no app output, retrieval result, generated research brief, or measured quality score.

The embedding model and generation model have separate roles: an embedding is a list of numbers used to find related text; a generation model writes an answer from supplied evidence. Finding similar text does not prove that the text supports a claim.

### Which failure or trade-off did the checks reveal?

Publicly readable papers do not all have the same reuse rights. A shortlist also does not establish which papers share participants. We must keep these unknowns visible rather than fill them with guesses.

At M00, the user confirmed model access, but this workspace had no secure project API connection. A documented feature and account confirmation cannot substitute for an observed answer from that model. M05 later established embedding access; it does not exercise the selected generation model. The small grounding test remains unrun.

Concrete example from our [evaluation plan](evaluation-plan.md): Q07 asks whether publications reuse cohorts. If no selected passage establishes overlap or disjointness, the careful answer is “overlap not assessed.” Counting the papers does not solve the question. This describes expected behavior, not a finding about HSD17B13.

A bounded collection makes claims easier to check, but can miss relevant research. “Not supported by these sources” means something different from “false” or “no evidence anywhere.”

### What evidence justifies moving on?

The document checks are recorded in [progress](progress.md). They establish that the plan follows the contract; they cannot establish that retrieval or generation works. The model test remains unrun. After being told this limitation, the user explicitly confirmed understanding and directed M01 progression; this exception is recorded in decisions D08 without claiming a model-test pass.

### Questions and learning gate

Resolved factual clarification: the user reports API access and availability of `gpt-5.4-mini`. This is not confirmation of understanding or approval of M01.

Questions for the walkthrough:

1. Why might the app correctly say “insufficient evidence”?
2. Why do five papers not necessarily mean five independent studies?
3. What is the difference between finding a passage and checking that it supports an answer?

These are discussion prompts, not a quiz the learner must pass. No conceptual questions were received before the user confirmed understanding and authorized M01. The M00 model execution check remains open.

## M01 — Follow one request through the system

Date: October 30, 2026. Local implementation, live LangSmith traces, and agent-operated Chrome button checks verified. The user subsequently accepted the check and directed progression with “the check passd- move to next milestone”.

### Which Week 2 concept did this exercise?

**W2-F, production blueprint:** Separate the page, API, storage, and diagnostics so we can see where a request fails. **W2-G, observability and testing:** Keep evidence of what happened, test failure behavior, and document the limits of those tests.

| Term | Plain meaning | What M01 provides |
| --- | --- | --- |
| Application record | A saved result the app can read later | PostgreSQL keeps the request ID, outcome, time, and trace-delivery status |
| Log | A short event message | A safe local line records a request's ID and outcome without its raw data |
| Trace | A connected record of the work done for one request | The optional LangSmith root run uses a trace ID linked to the request ID |
| Span | One operation within a trace | M01 has one root span. Child spans for later retrieval/generation stages are not implemented |

A trace and a database row serve different purposes. Turning cloud tracing off must not prevent saving a diagnostic result. A generated trace ID does not prove a cloud trace exists.

### What changed in the observed output?

The project now serves one page at `http://127.0.0.1:3000`. A success action travels through Next.js to FastAPI, saves a PostgreSQL row, and reads it back. A controlled failure follows the same path and saves a failed record with its own IDs. Real HTTP checks confirmed both outcomes and confirmed the records survived a server/database restart.

Health means the API process is running. Readiness also checks whether the required database table is usable. In a real database outage, health stayed successful while readiness and diagnostic requests reported unavailable.

### Which failure or trade-off did the checks reveal?

The database returned a timestamp using a different timezone offset from the original API response. Although the time was the same, exact read-back checks failed. UTC normalization fixed the mismatch and a regression test now protects it.

Review found that a successful cloud send followed by a failed database status update could leave a misleading “disabled” label. We now store “pending” until the outcome is saved, and write a safe audit event before that update. Unknown delivery remains unknown.

Cloud tracing is useful but adds network dependence. The adapter has bounded calls and preserves local records during a simulated tracing outage. It sends only allowlisted IDs/statuses/constants; a real-SDK fake-transport test showed the nested fake-secret marker was absent from outbound payloads. This test does not prove cloud visibility.

After the user configured the existing LangSmith connection, the first live request exposed a missing ordering field that our simulated service had accepted. We added the required field and a regression test, then read back both real completed traces. This shows why unit tests and live integration checks serve different purposes: a simulation tests our rules, while the live check also tests the service's actual requirements. The returned traces contained neither the configured key nor the fake-secret marker.

The browser check found another gap: earlier scripted requests omitted the Origin header that identifies the page making a request. Next.js renamed the local address internally, so our address comparison rejected a real button click. We fixed the comparison, tested it with Next.js's actual request object, and included the header in the smoke command. Both buttons then worked in Chrome. A successful scripted request does not automatically prove the browser experience works.

### What evidence justifies moving on?

There are 18 passing backend tests, 11 passing proxy tests, a successful TypeScript check and production build, and passing real local smoke/restart/outage checks. The required-live smoke command with browser-style headers exits 0. The agent clicked both buttons in Chrome and verified the resulting cloud traces. [Sanitized execution evidence](m01-verification.json) contains saved request IDs and links to completed cloud traces for both scripted and browser checks.

The learner reported “cant open page”. The agent opened the page in Chrome and completed both button checks after fixing the origin comparison. The user then confirmed the check passed and explicitly directed M02; the actual wording and interpretation are recorded in progress.

### Walkthrough and questions

Open the page, run each button, and compare their IDs. Both should say “Saved and read back”; one says succeeded and the other expected failure. With the configured cloud connection enabled, trace delivery should say submitted. The live smoke check goes a step further by retrieving each cloud trace and comparing it with the saved record.

Why save a failure? A saved failed record lets us investigate the request later, even if a cloud diagnostic service is unavailable. Why test a missing database separately? A process can be alive while unable to do useful work.

The reported page problem was resolved and the user accepted the walkthrough. No further conceptual questions were received before the instruction to move to M02.

## M02 — Separate the interface from the evidence work

Date: October 30–31, 2026. M02-r2 implementation and required browser checks pass; the learner subsequently confirmed understanding and approved M03.

### Which Week 2 concept did this exercise?

**W2-A, context engineering:** A selected collection and explicit question set the boundaries of a later answer. **W2-G, components and state:** Different parts have different jobs; moving between screens is not the same as retrieving evidence or generating an answer.

| Action | What does the work? | M02 behavior |
| --- | --- | --- |
| Select documents, edit gene/disease, open a drawer | Ordinary application state | Works locally with labeled fixtures |
| Find relevant passages in actual papers | Retrieval | Not implemented |
| Write an answer using those passages | Generation | Not implemented; the draft is teaching text |
| Check that passages support each claim and citations resolve | Verification | Not implemented; draft stays unverified |
| Edit the illustrative draft | Ordinary application state | Changes text while preserving illustrative/draft labels and blocked export |

### What changed in the observed output?

Four routes now expose the planned workflow, using three synthetic document records and example finding placeholders. A source drawer displays its fixture ID, version, section, and original teaching passage. Selecting three documents means three documents, not three independent studies. HSD17B13 and metabolic liver disease are editable starting values.

### Which failure or trade-off did the checks reveal?

Changing a question without clearing the old answer would make the interface misleading. The reducer tests require scope and source-selection changes to clear existing evidence and drafts. A refresh also resets this in-memory walkthrough; durable research state belongs to later milestones.

Review found that a long unbroken question or identifier could overflow a narrow layout. Wrapping/shrinking rules were added. A 108-character question then wrapped within the Question, Evidence, and Brief screens at 390 px.

Actual browser testing found that the native dialog could send Tab focus outside the drawer. An initial boundary fix worked in Chrome; Safari's preference to skip buttons revealed another case. The final handler explicitly cycles its two controls. In the rebuilt Safari view, Tab and Shift+Tab stayed inside, Escape closed the drawer, and focus returned to its exact source opener. The return button was reachable at the bottom of the narrow drawer. This is why a passing build cannot substitute for keyboard interaction checks.

Chrome's control connection later returned stale observations. Safari supplied the remaining narrow-width and recovery checks. No final Chrome retest of the last focus adjustment is claimed; the desktop flow had already passed, and the final focus behavior was directly verified in Safari.

### What evidence justifies moving on?

19 web tests, TypeScript, production build, route checks, contrast calculations, and independent review pass. Native browser checks completed the four-screen journey at 1440 px in Chrome and 390 px in Safari. Empty selection blocked review; changing a question removed the old evidence and draft; simulated empty/loading/error recovery worked; draft edits preserved illustrative status and disabled export. [M02 verification](m02-verification.json) records the methods and limits. This supports the M02 review handoff, not automatic M03 progression.

Concrete example: choose the three example documents, keep HSD17B13 as the gene, and preview evidence. The result demonstrates source selection and a drawer; it supplies no biomedical finding. In a later real run, retrieval must locate passages, generation must use them, and verification must check support before a brief can be treated as verified.

### Walkthrough and learning gate

At desktop and narrow widths, follow Library → Question → Evidence Workspace → Brief. Open a source with the keyboard, close it with Escape, and confirm focus returns. Inspect the empty/loading/error previews; edit the question and check that the old result disappears. Export remains unavailable for every illustrative draft.

Learner questions: none received before progression. The user wrote “i understand M02 - continue to M03”; the actual approval is recorded in progress.

## M03 — Preserve a paper before asking it questions

M03 exercises **W2-F**, the ingestion side of the production blueprint, and **W2-G**, components, durable state, traces and testing. Ingestion happens when a source arrives; it is separate from the later query path that searches for an answer.

A **loader** brings source content into a consistent document shape. A **parser** interprets its structure: title, abstract, sections, paragraphs and tables. In this implementation, the LangChain loader uses parser helpers to produce those units. Neither step decides whether a scientific claim is true.

A **document** means the paper. A **file** is one set of bytes representing it. The same paper may have XML, PDF, or an abstract-only representation. A SHA-256 fingerprint detects exact repeated bytes; publication identifiers help recognize the paper across representations. That is why uploading a file twice should not create two studies, or even two copies of the same content.

An **immutable version** is a saved revision that later work cannot silently rewrite. A **source span** is a passage plus its location in a specific extracted-text artifact. Its character offsets act like bookmarks. We retain the raw passage separately from normalized text, so cleaning whitespace does not destroy the original comparison target. These spans are not the token-sized search chunks planned for M04.

For example, the first paper has DOI `10.1007/s12072-021-10200-y`. Its HSD17B13 results are under the publisher's section identifier `Sec11`; the XML provides paragraph identifiers. The drawer can display the extracted text and those locators without inventing PDF page numbers or generating an interpretation. [Original section](https://pmc.ncbi.nlm.nih.gov/articles/PMC8382644/#Sec11).

A **job** records progress independently of the web page. If a worker stops after downloading, its replacement can use the saved artifact. A retry does not need to create another paper. The trace summarizes the stages and their timings using safe IDs; the local database and artifact store retain the actual source records.

The review checks exposed useful failures: an earlier quarantine could incorrectly satisfy a duplicate request; a submitted identifier could look verified without independent lookup; and nested tables or omitted footnotes could hide important context. Regression checks protect these boundaries. Ingestion mistakes can become answer mistakes later, even if the answer-writing model behaves perfectly.

Rights, coverage, and parsing quality are separate questions. Publicly readable does not automatically mean reusable. An abstract is not the full methods/results. A readable table is not necessarily safe for quantitative extraction. M03 records these limits before the source can enter any later answer workflow.

The final Safari walkthrough exposed a small accessibility bug: a mouse click did not always focus its source button, so closing the drawer could return to the page instead. Focusing the opener before opening fixed both entry points; the rebuilt browser check confirmed the result. Desktop/narrow source inspection, version switching, job lookup, search recovery and keyboard controls passed. This reinforces why an API test cannot prove that a human interaction works.

See [progress](progress.md) and the M03 verification record for observed checks. At the original M03 handoff, learner approval was pending. The later explicit instruction to move to M04 is recorded in progress.

### M03 question: why did pasting a paper link do nothing?

The original manual form accepted a direct source URL; it did not look up an article page and fill the other fields. The learner chose a paper-link workflow and clarified that this should happen automatically. The new form does three separate jobs: **lookup** finds catalog details and available license evidence; **acquisition** obtains a permitted source file after review; **parsing** turns that file into readable passages. Finding a title does not mean that the whole paper was downloaded.

DOI identifies the publication, PMID its PubMed citation, and PMCID its article in PMC. Multiple identifiers can point to the same paper. A file hash identifies exact bytes, which is why a DOI-link import and a PubMed-link import can reuse the same acquired content. License metadata describes stated terms; missing evidence stays unknown and the user still reviews it.

The form waits 600 ms after typing stops before looking up the link. This is called **debouncing**: it avoids a network request for every keystroke. Changing the link cancels the old request and invalidates its preview so a slow response cannot fill the new paper with the old paper's details. Tests cover these races, and native Safari confirmed real paste-to-autofill behavior.

Review caught two integration cases: citation-only imports also need to retain the detected rights snapshot, and abstract-only XML can still contain useful license evidence. Regression tests now preserve that evidence without claiming full-text acquisition. This connects W2-F's ingestion reliability with W2-G's state, components and verification.

## M04 — Inspect chunks before searching them

**Which Week 2 concept did this exercise?** W2-B: Chunking and ChunkViz. A chunk is a smaller passage that a future search can return. A token is a model text unit, not a character or always a whole word. The local tokenizer measures the exact emitted text. Recursive splitting tries paragraphs, then sentences, then words, and only then individual Unicode code points; it stays within a contiguous section.

**What changed in the observed output?** Library now compares a saved chunk with its highlighted original source excerpts. The default is at most 500 tokens with at most 75 repeated from the previous chunk in the same section. P06 produces 46 chunks. Its first/middle/final Discussion chunks contain 403/337/499 tokens with 0/75/75 overlap. A short Genotyping section contains 66 tokens; it is not padded to 500. Its prepared input contains 107 tokens after adding title/section context. No embedding is created.

**Which failure or trade-off did the checks reveal?** Smaller chunks are more specific but can divide an explanation. Larger chunks keep more context but can carry unrelated material. More overlap repeats context and increases the amount of text eventually embedded/stored. Our illustrative 300/50, 500/75, 800/100 settings produce 19/13/10 chunks, yet none joins a claim and qualification separated by 1,991 tokens. Preserving every character does not guarantee that a future returned chunk contains every necessary qualification. The [measured comparison](m04-boundary-evaluation.md) makes no retrieval-quality or billed-cost claim.

Review also showed why provenance needs two checks: every chunk must match its source, and every included source passage must be represented somewhere. Checking only the first condition can miss dropped text. Nested tables exposed another failure: visually plausible flattened rows can have wrong relationships. They now require review, and linked captions/footnotes remain quantitatively restricted. The safe-table fixture repeats its actual header, including units, without inventing a contiguous source location.

**What evidence justifies moving on?** 209 backend and 70 web tests, TypeScript/build, live exact-source reconstruction, immutable configuration reuse/comparison, and native Safari desktop/narrow/keyboard checks pass. Independent review fixes were rechecked. This supports the M04 learner handoff; it does not replace understanding or authorize M05.

**Concrete source-linked example:** P06 Discussion chunk 29 maps back to source version `261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b` and its saved paragraph IDs. [The original paper](https://pmc.ncbi.nlm.nih.gov/articles/PMC8382644/) supplies the source; [verification](m04-verification.json) records exact chunk IDs and checks. This verifies passage identity, not the truth of the paper's conclusions.

**Walkthrough and learning gate:** Follow [M04 walkthrough](m04-walkthrough.md). Explain why 337 is valid under a 500-token limit, why overlap cannot guarantee complete meaning, and why changed settings create a new immutable set. At the original handoff, learner review and progression were pending. After the walkthrough the user wrote **“done - lets move to the next milestone”**. This is recorded as acceptance and explicit M05 authorization; no separate verbatim conceptual-understanding statement is invented.

## M05 — Retrieve related passages

**Week 2 concept:** W2-C, the retrieve side that runs for a question. The embedding model turns text into 1,536 numbers; Pinecone searches comparable vectors; PostgreSQL supplies the actual source passage. A new question needs an embedding unless cached. Preparing unchanged document embeddings once avoids repeating that work.

**Observed output:** The real Question panel selects saved chunk sets, prepares a frozen dense-only snapshot, and displays source-linked passages with usage and stage details. The live P06 check prepared 46 chunks. Both the exact-topic question and its paraphrase returned 40 passages; every returned text matched its canonical saved chunk and selected source scope. Repeating the selection and query reused their saved records. The complete trace rerun read back indexing and both search roots, each with five children.

**What the top passages taught us:** Both questions placed a direct HSD17B13 Results passage at rank 3. The exact question ranked a mixed HSD17B13/PNPLA3 Discussion passage first and Genotyping second. The paraphrase ranked the same Discussion passage first and PNPLA3-heavy Discussion second. The search found useful material, but background, headings and related genes also ranked highly. This small inspection is not a benchmark, and no scientific claim is validated by those ranks.

**Trade-offs and failures:** Similarity is a matching signal, not confidence or scientific support. Exact source identity is necessary but cannot establish a claim's truth. Review exposed malformed vectors, float32 storage differences, stale results after revocation, crash-window accounting loss, blank configuration handling and misleading cached-accounting presentation. Regression checks cover these boundaries. The first live verification stopped at its trace check; a later complete read-back passed. The earlier failure cause is unproven.

The original work used four embedding calls and 10,093 input tokens, estimated at USD 0.00020186 for embeddings alone. Cached screens show that original usage; replaying the saved searches made no new embedding calls. Pinecone/storage and other service costs remain outside this partial total. The learner explicitly approved the separate compatible index and bounded test in an existing paid Pinecone project; no plan or subscription changed.

**Learner question:** “where can i find pinecone index name”. Answer: open Pinecone console, select the project and index, and use its short name in `PINECONE_INDEX_NAME`. The `.pinecone.io` host is a different value. On Create index, the user chooses the name. Credentials remain local.

**Evidence and gate:** Final backend checks passed 388 tests with 13 existing warnings; 91 web tests and TypeScript passed. Native Safari desktop cached-search, source-inspection and keyboard checks passed. The final production build and 390-pixel Safari checks also passed; evidence is recorded in [progress](progress.md). Follow the [M05 walkthrough](m05-walkthrough.md), explain why the useful result was not necessarily ranked first, and ask questions. The M00 generation-model smoke test remains unrun. M06 understanding confirmation and authorization have not been received; generation remains unavailable.

## M06 — Combine word and meaning search

**Week 2 concepts:** W2-D (search by words) and W2-E (hybrid retrieval). Lexical search protects exact terms such as rs72613567. Dense search can connect differently worded concepts. Filters decide which passages are eligible; rankings decide which eligible passages come first. Both branches must see the same allowed set.

**Rank fusion:** Cosine and PostgreSQL scores use different scales. RRF combines positions instead: at k60, a passage ranked first and second receives 1/61 + 1/62. Missing from one branch means zero from that branch. The candidate limit (top-k) controls list size; the RRF k controls how strongly position changes the vote. Neither measures scientific confidence.

**Review lesson:** Distinct rank pairs can be mathematically tied yet differ by one floating-point unit. Exact rational ordering fixes the reproducibility issue; decimals remain suitable for display. Restrictive unknown metadata is excluded unless explicitly included. Known mismatches and full-text boundaries are never relaxed.

**Observed evidence:** 555 backend tests passed, followed by 2 focused trace-helper tests; 120 web tests, TypeScript and production build passed. The live 46-chunk check returned 45 exact-ID and 44 paraphrase candidates. Year 2021/full-text retained the source; From 2022 returned zero without relaxing scope. All returned text, scope and fusion scores were verified; 35 cloud records passed read-back. The bounded check used cached query vectors and added zero embedding calls. Chrome desktop, keyboard, source and 390-pixel preview checks passed, with the numeric-entry limitation recorded in the walkthrough.

**What changed in the output:** The direct HSD17B13 Results passage moved from dense rank 3 to fused rank 11 (exact-ID) and 10 (paraphrase). More candidates did not mean better leading results. Keyword/administrative material and other-gene sections also ranked high. Read passages and their source boundaries; retrieval scores do not establish scientific support. The [walkthrough](m06-walkthrough.md) compares all three lists.

**Failure lesson:** The first live attempt hit a LangSmith 429 during trace read-back. Retrieval had succeeded. One bounded batch replaced repeated root/child lookups; focused tests and the complete rerun passed. A submitted trace is not the same as a verified trace.

**Review lesson:** Local audits must use an explicit safe projection too; omitting content only from cloud traces was insufficient. A regression exposed duplicated passages in local audit checkpoints, which are now separated from the normal canonical result cache. Independent review confirmed the fix.

**Learner gate:** The user reported M05 works and explicitly directed M06. M06 understanding confirmation and M07 authorization have not been received. See the [walkthrough](m06-walkthrough.md); ask questions before deciding whether to move on.

## Reusable milestone reflection template

- Milestone and deliverable revision:
- Which Week 2 concept did this exercise?
- What changed in the observed output?
- Which failure or trade-off did the checks reveal?
- What evidence justifies moving on?
- One source-linked example or sanitized trace reference, when applicable:
- Learner questions and answers:
- User confirmation of understanding:
- Exact next-milestone approval message and time, or “not given”:

Leave this template unfilled for future milestones until they are authorized and performed.

## M07 explanation — autonomous batch

Reranking asks a more focused relevance model to reorder the passages already retrieved. It cannot recover a source that was absent from its 30 candidates. Context selection then decides which of those passages fit the evidence budget and document-diversity limit. These are three different decisions: finding candidates, ordering them, and selecting what later extraction will see.

A higher relevance score does not establish a stronger study or a true scientific claim. Exact source boundaries and original ranks remain inspectable. If the reranker cannot complete, the app can keep the original fused order, but it must disclose that fallback and leave rerank scores unavailable. Costs shown on a cached result describe the original operation.

This explanation is recorded for later learning review; no learner understanding or human approval is claimed. Live observations and final acceptance remain in the milestone verification record.

M07 observed: exact query moved two Discussion chunks from fused25/29 to selected rerank1/2; the direct Results chunk ranked5 and was excluded by the two-per-document cap. The paraphrase selected different text. This illustrates that a reranker can change focus without proving faithfulness or scientific strength. The final context is inspectable source material; M08 must independently validate any assertion it generates from that material.

## M08 explanation — agent-verified

Retrieval finds text that may be relevant. A draft makes assertions about that text. Citation checking must establish the saved source identity, the exact quoted location, the numerical relationship, and whether the wording follows from the quote. A real DOI alone checks none of the last three. Machine support is still distinct from expert review.

The current design extracts evidence first, drafts only from those records, then asks a separate bounded support checker. Unknown or unsupported claims stay unresolved. A single repair can change wording or citations within the same evidence, but every changed verification input needs new checks. Numeric wording is deliberately conservative: matching a number somewhere in a passage is insufficient if it belongs to a different allele, group or model. Counts and independence remain unavailable until a reviewed stored basis exists.

The limited live evaluation exposed why exact citations alone are insufficient. Every quoted excerpt in the second attempt matched its canonical source, but “Another study” invented a relationship between analyses described within the same study. A separate model checker accepted that wording. Deterministic identity guards and manual source-context review therefore remain necessary. Failed attempts are preserved and are not counted as passing evaluations.

A further actual draft inserted a specific rs identifier absent from its cited quote, even while listing that missing connection as a limitation. The model support checker missed it. M08 therefore supports only claim wording that appears verbatim in every cited quotation; paraphrases remain unresolved, and semantic checks still assess negation and context. This is a deliberately narrower capability. The real unanswerable question abstained with zero claims.

Final M08 acceptance used a question the selected text actually answers. The one supported statement names the PNPLA3 model, with its fibrosis-prediction context attached and an inspectable exact citation. The more specific original variant question stayed insufficient. This is the distinction between a source-faithful draft and a comprehensive answer: a bounded context can be too limited, and the correct response is then uncertainty. All six actual drafts and their costs are retained in the evidence record; no human scientific approval is claimed.

## M09 explanation — agent-verified

Two papers can describe one investigation, while one paper can report several analyses. Counting search results therefore cannot establish how many studies or independent participant groups exist. The registry records those identities and the cited reasons for linking them. A count stores the exact member IDs and revision it used.

In the illustrative historical correction, two reports first map to one study; a later correction maps them to two. The earlier assessment still shows its original one-study basis. This preserves what the run knew instead of silently rewriting history. Neither version establishes unique participants or independent studies: those remain unknown without sufficient overlap evidence.

The actual source draft has a proposed study/link and an agent-only uncertain review. Its identified-study count stays0, with unresolved records disclosed; no human approval is invented. Exact count-summary IDs constrain count statements separately from scientific claim support. Native M09 UI was unavailable, while actual local scenario/HTTP checks and automated contracts passed. No learner understanding or human approval is claimed.

## M10 explanation — agent-verified

Similarity search finds passages whose wording or meaning may be relevant. Relationship traversal follows specific saved links: this report describes that study, this analysis uses that cohort, or this cited source says one sample is a subset of another. Every edge needs its own provenance; a graph does not turn a plausible guess into evidence.

In the synthetic demonstration, three analyses share a cohort resource. That fact does not tell us whether they used the same participants. A separate cited subset relationship is visible, while an unreviewed disjointness proposal is excluded. Two other records have no documented overlap link; their overlap stays unknown. Meta-analysis membership also does not establish independence.

Each query preserves its exact registry snapshot and graph result. A later identity correction does not rewrite old history. Stopping Neo4j clears current readiness and fresh results; an explicitly opened old result remains labeled historical. Independent studies and unique participants therefore remain unassessed even when the graph is available. Actual local integration checks passed; native M09/M10 UI checks could not run. No human approval or understanding is claimed.


## M13 explanation — measured evaluation, release withheld

Retrieval evaluation asks whether the right source passages were found. Generation evaluation asks whether the answer follows from those passages and answers the question. A source-faithful fragment can still be incomplete or irrelevant. Exact citation locations establish where text came from; they do not establish that every interpretation is scientifically supported. Human citation support, faithfulness and usefulness therefore remain separate, unperformed gates.

The frozen one-paper comparison found baseline reranked passage recall of 1.0, while the smaller-chunk alternative reached 0.8484848. Selected-context recall was lower than baseline top-ten recall because the final context admits at most two chunks from a document. These provisional diagnostics do not establish broad scientific quality or justify tuning against the held-out wording. Eleven observed answers were incomplete, and one workflow safely rejected a changed citation identity. All observations and costs remain in the results.

One impressive demonstration cannot expose all these failure paths. The evaluation keeps no-answer cases, filters, unknown overlap, failed executions, repeat definitions and sample sizes visible. Thirty-one completed workflows permit a descriptive percentile for that mixed population; the 29 completed first-pass questions do not meet the declared minimum of 30. Neither number is a human usefulness score or permission to release. No learner understanding or human approval is inferred.

## M14 explanation — protocol and evidence boundaries

An MCP handshake establishes how the client and service communicate. Tool discovery describes permitted inputs and outputs. Neither proves that a particular target–disease claim is scientifically supported. The adapter checks the current tool contracts against reviewed schemas and sends only fixed parameterized queries, so provider descriptions cannot instruct it to invent a query or contact another endpoint.

Entity resolution is another boundary. The diagnostic binds HSD17B13 to an identifier returned by the service and explicitly selects EFO_1001248, whose source label is “non-alcoholic fatty liver.” That selection is narrower than the app's broad metabolic-liver-disease topic. Preserving both labels makes the choice inspectable; it does not assert clinical equivalence or human scientific approval.

Completeness describes the retrieved scope. Twenty records with a remaining page cursor are a partial sample, even if every request succeeded. A timeout is also different from a successful empty result. Local audit intent can exist before any network request: if the deadline expires then, replay preserves the intent and timeout without inventing an HTTP response or charging a tool call. Finalization checks also prevent already validated records from being published as complete after deadline expiry.

A saved field's JSON pointer and hashes show exactly where its value came from. Offline replay repeats the same validation without contacting the service. These checks establish provenance and reproducibility, not causality, participant independence, publication coverage or scientific correctness. Open Targets records remain separate from the paper workflow; external-answer enrichment and reconciliation belong to M15 and are outside this authorized batch. See the [M14 walkthrough](m14-walkthrough.md) for the actual acceptance observation and source-field example.


Observed M14 example: the actual bounded query returned twenty of 232 provider records and a remaining cursor, so the result is explicitly partial. The first retained record's `score` is `1`, verified at `/result/structuredContent/data/target/evidences/rows/0/score` in the saved raw SSE response. This is a provider-defined score, not a 100% probability or twenty independent studies. Five tool calls and eight HTTP requests differ because handshake, notification and discovery also use HTTP. Zero model calls does not imply a known zero service price; provider dollar cost remains unknown.


## M15 explanation — context is not another study

A second database can point to the same paper. The live Open Targets comparison matched PMID 34076851 to the paper already in the selected corpus. It did not add another document, study, cohort or participant. Proposed registry links without human attestation still do not establish a study identity.

The live result contained 20 of 232 records and a continuation cursor. Checking the actual response rows and cursor is necessary: hashing a wrongly labeled “complete” projection would merely preserve that mistake. The independent checker now compares both provenance fields and raw pagination.

External failure and absent evidence are different. The deliberately disconnected MCP case kept the real paper review available, with external context labeled unavailable. Separately, the Brief verifier rejected verified export when original run context remained unresolved, even though the selected paper claim passed its machine checks. Human judgment is still needed for scientific completeness and usefulness.

## M16 reflection — final engineering checks in progress

**Which Week 2 concept did this exercise?** W2-F observability, W2-H evidence/relationship evaluation and W2-I AI-assisted implementation. A complete research loop needs more than a plausible answer: the source, retrieved passage, claim, citation check and export must retain the same provenance, including when a source is later withdrawn.

**What changed in the observed output?** The approved Library, Question, Evidence and Brief layout now presents the real saved workflow. Source removal has an explicit confirmation and shows immediate withdrawal separately from background cleanup. In the saved enriched example, the cloud trace read-back found all 22 completed records, including `query_open_targets`, with empty question/passage bodies and validated operational metadata. The [verification record](m16-verification.json) names the trace and limits of that check.

**Which failure or trade-off did the checks reveal?** A source can disappear from the interface while a late worker republishes its content or an older accounting row still retains a passage. Cleanup must prevent those writes and verify the intended storage owner. Conversely, deleting dependent registry history too broadly can damage an older Brief supported by an independent paper. The removal review exposed both sides. Native M15 Safari checks also found focus and narrow-layout issues that automated controller checks missed. The frozen benchmark's incomplete answers and latency shortfalls remain visible in the [measured trade-offs](m16-tradeoffs.md).

**What evidence justifies moving on?** Only the checks actually recorded in [M16 verification](m16-verification.json) justify engineering progress. The full backend and web suites, clean installation/build and independent code review passed on November 22. Final Library/metadata visual and keyboard checks passed in Safari on November 24, including combined filters, required-field validation and cancellation, without saving a correction. The fresh live walkthrough remains blocked at public-source acquisition; the unchanged acquisition preflight failed again on November 24, before paid calls. Scientific release is withheld: the user explicitly kept scientific validation pending, the review worksheet is blank, and no fresh-user acceptance or learner understanding is inferred from automated checks. The [demo](m16-demo.md) explains the observed workflow without submitting another research run.

## November 22 — Corrections, withdrawal and reproducible checks

A source file, its metadata and a prepared corpus are different records. A metadata correction creates a new revision and makes older results stale; it must not rewrite the old file or erase the record of what an earlier review used. Reimporting a file must not undo a checked correction. Source withdrawal has a different purpose: prevent further use and clean up managed copies while retaining only the permitted audit basis.

Finalization matters even when evidence disappears mid-run. The worker still needs to record a safe failure and release unused budget without restoring erased text. The regression tests exercise both withdrawal before a queued draft starts and cleanup before an active review finishes.

The clean-checkout helpers now live with the project. Their execution journal precedes each external action, and an existing attempt is inspected rather than silently repeated. A completed request with zero citations does not prove the citation walkthrough worked; the report records denominators and still performs disposable-source cleanup. These are engineering checks, separate from the human evidence judgments left pending.

The final PRD audit also found that Library's old indexing marker was a placeholder. Current readiness must check the whole prepared snapshot, its versions and metadata, and its index configuration. The last successfully indexed version is separate historical evidence. An older list response must not overwrite a metadata correction and falsely restore an indexed label; the controller now cancels that response before updating the row.
