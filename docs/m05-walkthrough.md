# M05 — Find passages by meaning

M05 adds **dense retrieval**: finding passages whose language is related to a question. It does not write a scientific answer or assess whether a paper proves a claim. HSD17B13 / metabolic liver disease is the first test case; gene and disease remain editable.

The bounded live provider check passed on one real 46-chunk source, including both questions, exact source comparisons, reuse and root/child trace read-back. Native Safari desktop cached-search, source-inspection and keyboard checks passed. The final 390-pixel Safari check and production build also passed; see [progress](progress.md) and [verification evidence](m05-verification.json). M06 has not been authorized.

## Local configuration

Use the existing root `.env` file. Keep its database and LangSmith settings. Add the following names with values entered locally, never in chat:

```dotenv
OPENAI_API_KEY=
PINECONE_API_KEY=
PINECONE_INDEX_NAME=
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIMENSIONS=1536
```

In the [Pinecone console](https://app.pinecone.io), select your project and open its indexes. The short label on the chosen index is its name. The long address ending in `.pinecone.io` is its host, which this application discovers itself. See [Pinecone's index guide](https://docs.pinecone.io/guides/manage-data/target-an-index).

The chosen index must be a classic dense vector index using externally supplied vectors, dimension 1536, cosine similarity, and managed AWS us-east-1. This index configuration does not establish an account's billing plan or remaining quota. In this session, the learner explicitly approved a separate compatible index and bounded test in the existing paid project after usage/storage charges were disclosed. `human-genetics-m05-dense` was created, while the original integrated index and subscription settings were preserved. No plan upgrade or automatic replacement occurred.

Validate an existing index from the repository root:

```sh
uv run --project services/api python scripts/m05_index.py
```

This command reads the index configuration; it does not create one or send paper text. If you have no index, an explicit operator action can create a new compatible index after choosing its name locally:

```sh
uv run --project services/api python scripts/m05_index.py --create
```

Creation is optional and separate from validation. The existing-project approval covers only the described setup/test; it does not authorize a paid upgrade to resolve a future quota failure. Restart the API and worker after changing `.env`; the README has their launch commands. The web page shows only whether settings are present, never credential values.

## Try the first search

1. Open [Question](http://127.0.0.1:3000/question). Its primary panel uses real saved papers. The old illustrative flow is collapsed below it.
2. Under **Choose saved chunk sets**, select the Paternostro (2021) full-text set with 500 maximum / 75 overlap. It contains 46 chunks. The displayed document/version/set identifiers make the source boundary explicit. Other saved configurations remain separate choices.
3. Review the prepared input token estimate and partial cost. Select **Prepare dense search**. The worker creates embeddings, uploads vectors, then verifies the expected records. Wait for **dense ready**. Upsert success alone is insufficient. Use **Refresh status** if the automatic one-minute refresh ends.
4. Search: `HSD17B13 rs72613567 and severity of liver fibrosis in non-alcoholic fatty liver disease`.
5. Inspect the leading passages, their section names, and source links. Use **Inspect exact chunk and source excerpts** to compare returned text with saved source mappings. A table caption may be searchable while still requiring source review before quantitative extraction.
6. Try the paraphrase: `How is the HSD17B13 gene variant related to liver scarring in people with fatty liver disease?` Different wording can retrieve related passages, although the order need not be identical.
7. Repeat the first query. A reused result should be labeled cached, and its source scope must still be revalidated. Prepare the same source selection again: it should reuse the snapshot rather than create new document embeddings.
8. Open **Usage, cache, and stage details**. Inspect tokens, calls, cache hits, reserved/estimated embedding costs, stage timings and trace-delivery status. “Submitted” means the trace requests completed; independent trace read-back is a separate check.

Do not decide that search works just because it returns something. Check that the leading passages actually discuss the requested gene and outcome, retain qualifications, and link to the selected sources. A fibrosis query may also return related liver outcomes; inspect the distinction. This two-query exercise is a small manual check, not a retrieval benchmark or a scientific conclusion.

## Repeatable checks

The offline dimension check intentionally submits 1,535 numbers to the upload boundary. It should reject the vector before any network request:

```sh
uv run --project services/api python scripts/m05_smoke.py
```

The live acceptance script requires an explicit real chunk-set ID and a running database, API, worker and web server, plus the existing LangSmith tracing connection. For the saved P06 default set:

```sh
uv run --project services/api python scripts/m05_smoke.py --live --chunk-set 93adb8bc-5309-5853-9aed-9cd1b48d4aa3
```

It prepares/reuses the snapshot, runs the two fixed questions, compares every returned passage with its canonical chunk, checks source membership and finite scores, checks repeat reuse, and reads the submitted root/child traces back from LangSmith. It writes a sanitized local report to `.local/m05-smoke.json`. The current local report passed. Its final replay used the saved snapshot and cached searches, so recorded usage describes the original operations. The script cannot prove scientific support or perform the manual passage judgment below. The first live verification stopped at the trace check; the complete rerun read back all three roots and five children per operation. The earlier failure cause is unproven.

## What the live passage check showed

The selected P06 full-text set contained **46 chunks**. Each question returned **40 candidates**, and every returned passage matched its canonical local chunk and selected immutable source membership. No generation call occurred.

| Question | Rank 1 | Rank 2 | Rank 3 |
| --- | --- | --- | --- |
| Exact topic | HSD17B13 Discussion mixed with PNPLA3 material | Methods / Genotyping | Direct HSD17B13 Results subsection |
| Paraphrase | The same mixed Discussion passage | PNPLA3-heavy Discussion | The same HSD17B13 Results passage |

Manual inspection found the rank-3 Results passage useful for the question. The higher-ranked background and other-gene material show why related wording is not enough to establish relevance or scientific support. This is a two-question observation, not a benchmark or a conclusion about a genetic effect.

Across the original indexing and two searches, actual embedding usage was **4 calls / 10,093 input tokens**: 10,049 document tokens and 22 tokens per question. At the recorded rate, this is an **embedding-only estimate of USD 0.00020186**. Pinecone, storage and other services are excluded. Repeating the selected snapshot and questions reused their records; the usage panel describes the original search rather than new calls on a cached replay.

## Week 2 concept: the retrieve side

An **embedding model** turns text into a list of numbers. In this project every list has exactly 1,536 entries. Both papers and questions must use the same model/configuration so their vectors are comparable. A dimension mismatch is like trying to compare coordinates from incompatible systems.

A **vector index** stores and searches those lists. Pinecone is the index; OpenAI is the embedding provider. PostgreSQL retains the actual passage text and source identity.

```mermaid
flowchart LR
    Q[Your question] --> E[OpenAI query embedding]
    E --> P[Pinecone similarity search]
    P --> S[Check the frozen source scope]
    S --> T[Read saved passage text]
    T --> U[Inspect passages and sources]
```

Document embeddings are usually prepared once and reused. A query embedding is needed for new question wording; cached vectors/results can avoid repeated work. This is the difference between preparation during ingestion and retrieval when a question arrives.

**Cosine similarity** compares vector direction. A higher score means the model considers two texts more related. It is not a probability, a confidence percentage, or a measure of study quality.

**Retrieval relevance** asks whether the passage is useful for this particular question. **Scientific support** asks whether the evidence actually supports a particular claim, with its design, population, effect, uncertainty and limitations. A passage can be relevant while contradicting the claim. Later milestones add the checks needed to reason from evidence.

A **snapshot** freezes the selected paper versions, metadata revisions, chunks and embedding/index configuration. It is a reproducibility record. M05's `dense_ready` says the dense branch reconciled; it is not M06's hybrid `ready` state and does not enable answer generation.

The embedding price is recorded as USD 0.02 per million input tokens, checked 2026-10-31 against [OpenAI's model page](https://developers.openai.com/api/docs/models/text-embedding-3-small). Pinecone/storage costs remain unknown in this estimate. Caching saves repeated calls but does not make infrastructure free.

## Before moving on

Explain in your own words what the model does, what Pinecone does, why both use the same dimensions, and why a high similarity score is not scientific proof. Ask any questions about the walkthrough. Required M05 implementation and acceptance checks passed. The selected M00 generation-model smoke test also remains unrun. M06 starts only after the required M05 checks pass and you explicitly approve it.
