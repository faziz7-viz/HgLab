# M06 — Search by words and meaning together

M06 adds **hybrid retrieval**. One branch searches for words and identifiers; the other searches for related meaning. Both search the same allowed passages. Their ranked lists combine into one list for source inspection. Gene and disease remain editable, with HSD17B13 / metabolic liver disease as our first case.

Implementation and acceptance checks are complete; M06 is ready for your learning review. See [progress](progress.md) and the [verification record](m06-verification.json). No M07 work is authorized. Answer generation remains unavailable, and the M00 generation-model smoke test remains unrun.

## Try it in the app

1. Open [Question](http://127.0.0.1:3000/question). In **Prepared dense snapshot**, select the existing 46-chunk source boundary, ID beginning `75d37704`. Its source is Paternostro et al. (2021), PMC8382644.
2. You can select the already prepared **Saved hybrid snapshot** beginning `7672a950` to reuse our check. To prepare it from the dense selection, select **Prepare passage search**. This creates the local word index and checks both representations against the saved source. Wait for **ready**. It reuses the existing Pinecone index and document vectors; you do not need another index or credential.
3. Enter this exact-topic question:

   `HSD17B13 rs72613567 and severity of liver fibrosis in non-alcoholic fatty liver disease`

4. Search and inspect the passages. Expand the rank comparison to see the meaning-search rank, word-search rank and combined rank. Inspect an exact chunk against its source excerpts.
5. Replace the question with:

   `How is the HSD17B13 gene variant related to liver scarring in people with fatty liver disease?`

   Compare the leading passages. Different wording can change either branch's ordering. Decide whether the passage is useful by reading it, not by treating its score as scientific confidence.
6. Set **From year = 2021**, **Through year = 2021**, and **Full-text versions only**. Search again. Our first paper should remain eligible because it is a full-text 2021 source.
7. Change **From year = 2022** and clear **Through year**. Search again. For this one-paper snapshot, expect zero eligible documents/chunks and no passages. The app must retain the filter instead of loosening it to find something.
8. Clear the year filter and repeat the exact question with the original settings. Expect a cached result. Editing a question, filter, retrieval setting or source selection clears old results and open source inspection.
9. Under **Retrieval settings and score meaning**, inspect the defaults: 40 candidates per branch, up to 80 combined passages, RRF k = 60. These are configurable within bounds. Equal branch weights remain fixed at 1.

The source counts are **documents and chunks**, not independent studies, cohorts or participants. Current imports have no reviewed human-status, target, phenotype or ancestry annotations. Those advanced metadata filters exclude unknown records unless you explicitly include unknowns. The editable topic hints only help draft a question; they do not turn paper wording into reviewed metadata.

## Week 2: words, filters and ranks

**W2-D: search by words.** Lexical retrieval looks for matching terms. `rs72613567` is a particular variant identifier; preserving it as a complete identifier avoids confusing it with a longer or different identifier. The word branch uses PostgreSQL's weighted full-text search: title matches carry more weight than section matches, which carry more weight than body matches. A separate exact-identifier path protects scientific terms from ordinary word stemming. This implementation uses `ts_rank_cd`; it is not BM25. See [PostgreSQL's full-text controls](https://www.postgresql.org/docs/current/textsearch-controls.html).

**W2-E: combine complementary searches.** Dense retrieval can connect “liver scarring” with passages about fibrosis. Lexical retrieval can favor an exact gene or variant spelling. Neither branch is always best. Hybrid retrieval combines their candidates so useful passages have more than one route into the result list.

```mermaid
flowchart LR
    Q[Your question] --> D[Meaning search]
    Q --> L[Word and identifier search]
    F[One allowed source and filter scope] --> D
    F --> L
    D --> R[Combine ranks with RRF]
    L --> R
    R --> I[Inspect saved passages and sources]
```

**Filters decide what is allowed. Ranking decides the order.** A 2021-only filter removes a 2020 paper before either branch ranks passages. A strong similarity score cannot override that boundary. Unknown metadata is different from a known match: it is excluded by a restrictive filter unless the explicit include-unknown option permits it. A known mismatch still fails.

**Reciprocal rank fusion (RRF)** adds votes based on position in each list. At the default k = 60:

`combined score = 1 / (60 + dense rank) + 1 / (60 + lexical rank)`

A passage absent from one list gets zero from that branch. We do not add raw cosine and PostgreSQL scores because they use different scales.

| Illustrative passage | Dense rank | Lexical rank | Combined score |
| --- | --- | --- | --- |
| A | 1 | 2 | 1/61 + 1/62 ≈ 0.032522 |
| B | 2 | 1 | 1/62 + 1/61 ≈ 0.032522 |
| C | absent | 3 | 0 + 1/63 ≈ 0.015873 |

A and B tie. The stable chunk-ID order resolves the tie. Internal comparisons use exact fractions so floating-point rounding cannot change a mathematical tie. The displayed decimal is still an ordinary rounded number.

**Top-k** means how many candidates a branch may return. Forty plus forty yields at most eighty distinct passages; duplicates appear once. **RRF k** is a different setting: it controls how sharply rank position affects the vote. Increasing it flattens the difference between high and low positions. Neither parameter is a confidence threshold or a measure of study quality.

**Ready** means the frozen dense and lexical representations have both been checked. It does not mean every retrieved passage is useful or that a scientific answer has been verified. Reranking, context selection and answer generation belong to later approved milestones.

## What the checks actually showed

The final checks completed November 1, 2026 (America/New_York), using one full-text paper and its 46 saved chunks. The live smoke report was produced at `2026-11-01T03:59:47.887225+00:00`; browser/manual handoff checks continued afterward.

| Check | Observed result |
| --- | --- |
| Backend regression | 555 passed; 13 existing LangSmith deprecation warnings |
| Trace helper regressions added afterward | 2 passed; one batched read and no automatic retry after rate limiting |
| Web regression, TypeScript, production build | 120 passed; typecheck and build passed |
| Word and meaning representations | All 46 chunks reconciled before the new hybrid snapshot became ready |
| Exact-ID question / conceptual paraphrase | 45 / 44 distinct combined passages, from 40 candidates in each branch |
| Year 2021–2021 plus full-text | 1 eligible document, 46 eligible chunks, 45 passages |
| From 2022 plus full-text | 0 eligible documents/chunks, 0 passages; both branches skipped and filter retained |
| Canonical text, shared scope, fusion and cache | Every returned passage matched the saved source; scores independently recomputed; repeated requests reused saved results |
| Cloud trace read-back | 35 completed records across 5 root traces, checked in one batch; no question/passage text in trace inputs or outputs |
| Bounded acceptance embedding usage | 0 new calls; ledger stayed at its preflight 6 calls / 17,797 tokens. These totals predate the check and differ from the earlier M05 exercise totals |
| Chrome desktop / 390-pixel preview | Ready selection, both questions, filter checks, source excerpts and rank comparison passed; narrow text/table layout inspected |
| Keyboard / invalidation | Tab and Space activated search; editing question, filters, gene hint or rank setting removed old results; canonical source inspection cleared with changed scope |

The first live attempt stopped at a LangSmith HTTP 429 rate limit during trace read-back. Retrieval had already succeeded. The helper originally queried roots/children separately; it now requests all expected IDs in one batch, validates the complete returned set, and does not immediately retry a rate limit. The complete rerun passed. This was a trace-check problem, not evidence of a failed passage search.

The three nonempty original M06 searches each reported one Pinecone read unit. The final smoke and browser searches reused those cached results, whose usage fields describe the original operations. Reconciliation reads and storage costs remain outside a complete dollar total. No new index, subscription, plan or embedding request was needed for this bounded acceptance check.

### Read the rankings, not just the green checks

Manual inspection compared the three lists and opened the canonical source. The first question contains the exact variant identifier; the second asks about the same topic in different words.

| Question | First three dense passages | First three lexical passages | First three combined passages |
| --- | --- | --- | --- |
| Exact-ID | Mixed Discussion; Genotyping; direct HSD17B13 Results | Abstract Design; mixed Discussion; Author contributions | Mixed Discussion; Abstract Design; Keywords |
| Paraphrase | Mixed Discussion; PNPLA3-heavy Discussion; direct HSD17B13 Results | Author contributions; Keywords; Conflict of interest | Mixed Discussion; combined-gene Results/model definition; TM6SF2 Results |

The direct HSD17B13 Results chunk (`b1391c7d-b1ec-57d8-91a3-f20c2b9ae96b`) ranked **dense 3 / lexical 32 / combined 11** for the exact question and **dense 3 / lexical 31 / combined 10** for the paraphrase. The abstract design describes the study, the keyword list supplies no finding, and administrative sections are not useful answers to these questions. The leading Discussion passage mixes target-gene background with other-gene material.

Hybrid retrieval increased the candidate pool in this example but moved the direct result lower. The baseline word index includes the paper title on each chunk; shared title terms and deterministic tie order can therefore admit weak body matches. This is a limitation to observe, not a claim that hybrid search improved relevance. One paper and two questions do not establish benchmark performance or scientific support. Later approved milestones can evaluate reranking and broader quality; M06 stops here.

The 390×844 check used a script-free browser iframe, not a physical phone. Editing the RRF number field was observed to invalidate results, but native automation did not reliably enter a new valid number; valid nondefault parameters and bounds are covered by automated tests. No successful manual nondefault-k run is claimed. The direct Question page was restored with default topic hints and the prepared hybrid snapshot selected.

## Repeatable checks

The default command is offline. It checks hand-calculated fusion, missing-branch behavior, stable ties and unknown metadata rules without network calls:

```sh
uv run --project services/api python scripts/m06_smoke.py
```

The opt-in live mode requires the local services, the existing 46-chunk dense snapshot, both original question vectors already cached, and the configured tracing connection:

```sh
uv run --project services/api python scripts/m06_smoke.py --live --dense-snapshot 75d37704-3ea5-5cb2-a054-18408c21abc1
```

It prepares/reuses the local hybrid snapshot, reads existing Pinecone records for reconciliation, runs the exact question and paraphrase, applies the year/full-text filter and zero-result filter, checks every returned passage against its canonical source, recomputes fusion independently, verifies cache reuse and reads completed traces. There are at most three new logical Pinecone search operations; provider read retries remain bounded. It checks that the embedding ledger is unchanged. Zero eligible scope skips both branches. It writes a sanitized `.local/m06-smoke.json` report after its requested checks pass. Each run replaces that file: an offline run reports `live_status: not_run`, even when an earlier live check passed. The tracked verification record preserves the accepted live evidence; the last handoff command was an offline rerun. The existing paid project can incur read charges; the recorded M06 progression authorizes this bounded existing-service check. It creates no index or subscription.

Cloud traces retain safe IDs, ranks, counts, configuration and timings. They omit question text, raw filter strings, passages and keys. A submitted trace is checked separately by reading it back. Cache displays describe the original operation's usage, rather than pretending it happened again.

## Before M07

Explain why a filter is different from a rank, why the two raw scores cannot simply be added, and what an absent branch contributes to RRF. Ask any questions about the checks or observed passages. After M06 passes its checks, confirm your understanding and explicitly approve M07 when ready. The agent must wait for that approval.
