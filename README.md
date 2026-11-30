# Human Genetics Evidence Lab

A Week 2 RAG project for asking questions across a saved library of research papers, with supporting passages you can inspect.

A chat has limited room for source material. This app prepares each paper version once, saves its searchable passages, and finds relevant passages for each new question. RAG means **Retrieval-Augmented Generation**: retrieve useful source text, then use that text to prepare an answer. Citations and visible gaps help the researcher check the result; RAG does not guarantee an error-free or complete answer.

**Current demo status — November 30:** New reviews generate complete explanation sentences with numbered citations. A real question across the two prepared papers produced three supported paraphrases and one unresolved point; its citations come from one paper. All 381 web tests, TypeScript checks and the production build pass. The four-page desktop/phone layout review and source-panel fixes remain recorded. [Latest generated-answer verification and limits](docs/progress.md#november-30--generated-explanations-with-exact-citations) · [Earlier four-page visual checks](docs/progress.md#november-30--four-page-layout-and-saved-answer-checks).

This is a local learning prototype. Fresh-import end-to-end acceptance remains blocked at EuropePMC acquisition, and independent scientific validation remains pending. Publishing this source repository does not change those limits or deploy a hosted app. Earlier M16 verification recorded 2,250 passing backend tests and a successful clean installation; see [verification and remaining gates](docs/m16-verification.json), [setup](docs/m16-setup.md) and [the local app](http://127.0.0.1:3000/library).

## Use the app

1. **Library:** add a permitted paper and inspect its saved text, rights and coverage.
2. **Question:** keep **All parsed sources** selected to search the eligible saved library, enter a question, then choose **Find an answer**. A saved snapshot and Open Targets context are optional.
3. **Evidence:** read the generated answer, open a numbered citation to inspect the exact supporting text, and review gaps separately. Detailed checks are under **Evidence details**.
4. **Brief:** create a brief from the saved review, check its claims and export the eligible revision with its source references.

[Local setup](docs/m16-setup.md) · [Operations and source removal](docs/operations.md) · [Four-minute demo](docs/m16-demo.md) · [Human-review worksheet](docs/m16-human-review.md). The milestone sections below preserve earlier demonstrations; saved IDs require the original local workspace.

## Correct metadata and refresh the source boundary

Library combines text search, import status, publication year, source type and population status before pagination. Each document shows its acquired coverage, current index readiness and the last successfully indexed version. A historical indexed version stays visible when the current source or metadata needs a fresh snapshot.

In a Library source drawer, open **Current source metadata → Correct current metadata**. Check the source, enter a reason, and confirm the check. The saved correction creates a new revision; immutable source versions keep their original observed citation metadata. A stale edit requires reloading. Reimports preserve explicit corrections, and newly observed adverse publication notices remain visible.

Prepare a new snapshot on Question after a correction. Reviewed population, target, phenotype, ancestry, variant and study-type filters use that pinned metadata. Enter one reviewed value per line; unknown values stay unknown. Metadata changes withhold stale verification while preserving historical records. **Remove source** is a separate action with immediate withdrawal and background storage cleanup. [Metadata contract](docs/m16-metadata-contract.md) · [Final engineering walkthrough](docs/m16-walkthrough.md).

## M13: inspect the evaluation

The [evaluation report](docs/evaluation-report.md), [verification record](docs/m13-verification.json) and [saved scores](evals/results/m13-scores.v1.json) cover 60 retrieval comparisons and 32 workflow observations. Thirty-one workflows completed; one rejected an altered citation ID. Independent agent review found 11 incomplete answers. All eight no-gold questions abstained or narrowed scope, but human citation support, faithfulness and usefulness remain untested. These are provisional one-paper results, not research validation.

Both chunking configurations use the same frozen source and metadata. The original 500/75 configuration remains the default. Real-paper overlap remains unassessed; four separately labeled synthetic graph checks do not establish scientific independence. See [evaluation definitions and limitations](evals/README.md).

Offline replay in the original configured workspace requires its ignored source/preparation and journal artifacts. It makes no provider calls:

```sh
uv run --project services/api python scripts/m13_live.py --phase replay --output .local/m13-reviewed-20261104.json --preparation .local/m13-preparation-20261104.json
```

A fresh clone does not include those private artifacts or the original local snapshot IDs. Public frozen questions/configurations and sanitized scores are available for inspection; this command is not a setup-free fresh-clone reproduction. Do not repeat the held-out runs or alter their keys to fill missing outcomes.

## M12: save, check and export a brief

Open [the verified saved brief](http://127.0.0.1:3000/brief?brief=ed89fa35-c92b-4b01-9a59-3aa81f8da76b), or choose Create brief from a completed Evidence review. Select its original claims and save a draft. Reverify checks exact supported wording and the original source/count basis; changing a claim or adding notes leaves the new revision unresolved. Markdown and JSON exports retain source versions and reproducible hashes. Draft exports show their unresolved issues. [Brief walkthrough and limitations](docs/m12-walkthrough.md); [verification evidence](docs/m12-verification.json).

Machine verification, local human attestation and scientific truth are separate. No agent has attested to a real scientific review. Removed sources withhold saved content and downloads. An unconfirmed save retains its original key; Resolve saved request confirms the original operation or retires the key without retaining its prose or silently creating another operation.

## M11: run and recover a paper review

Open [Question](http://127.0.0.1:3000/question), choose a ready hybrid snapshot, enter a question and confirm the metadata filters. Start the standard paper review. The Evidence page shows the saved question, stage history, costs, exact citations, original count assessment and overlap limits. [Open the saved interruption/resume example](http://127.0.0.1:3000/evidence?run=d7a442ab-8b64-4b91-ba93-fa5df6f4636f). [M11 verification evidence](docs/m11-verification.json) records the passed checks and the unavailable native-browser checks.

New reviews require the separate review worker. Start it from the project root after the API and local databases:

```sh
(cd services/api && uv run --frozen python -m app.workflows.worker)
```

The ingestion worker is for new source imports/index preparation; the review worker processes queued paper reviews. Stop both during backend tests. Viewing saved reviews needs neither worker. **Cancel review** prevents later stages from starting, but cannot undo a provider call already submitted. An interrupted run offers **Resume review** only while its original deadline and saved call history allow a safe resume; an unknown provider outcome is never silently retried. A new scope creates a new review with a separate budget admission. The active two-review limit and USD0.25/run, USD5/day caps remain unchanged.

[Workflow explanation and recovery checks](docs/m11-walkthrough.md) distinguish machine verification from scientific review and the workflow graph from the evidence graph.

## M10: inspect documented relationships

Open [Evidence Workspace](http://127.0.0.1:3000/evidence?draft=f54ae132-7365-4978-97ff-e2b4414dbf45) and find **Documented relationships and overlap**. For a real draft, select an existing saved count assessment. The present research proposals are unresolved; an agent has not supplied human review.

For the working demonstrations, expand **Separate fixed illustrative relationship scenarios**. Choose a scenario, **Load existing illustrative scenario** (or prepare it if absent), and explicitly choose its saved count assessment. Select **Prepare / reconcile pinned projection**, then a relationship query and its root records, and **Run relationship query**.

- **Multiple analyses sharing a resource:** select Shared cohort resource and its cohort. Three analyses share one resource; this does not establish identical participants.
- **Documented sample subset:** select the relationship-between-two-uses query and both cohort uses. One directed subset relationship has exact synthetic source and review proof. The unreviewed disjoint proposal is excluded.
- **Unknown participant overlap:** query the two cohort uses. No edge leaves overlap unknown.
- **Meta-analysis membership:** select the parent analysis to inspect its two members; membership does not establish independence.

Inspect each supporting assertion, missingness and pinned basis. Lower the shown-node limit to see explicit truncation. Saved history keeps the original result and recording time separate from current graph readiness. Independent studies and unique participants stay unassessed; summation is never enabled. These fixture datasets are labeled synthetic and isolated from research.

The local Neo4j server must be running before the API starts. Existing setup:

```sh
python3 scripts/local_db.py start
python3 scripts/local_neo4j.py start
```

On a fresh Mac, install the official Community runtime first with `brew install neo4j`. The helper creates private project state and adds local Neo4j fields to the existing `.env`; it refuses unknown/preconfigured state instead of replacing it. It is macOS-specific, does not create a system service, and preserves graph data on stop. Use `python3 scripts/local_neo4j.py status` or `stop`. API/web startup commands appear below. The ingestion worker is needed for new imports/index work, not viewing saved drafts or graph preparation; it was kept stopped for verification.

After stopping Neo4j, **Reload current status** must show unavailable and **Overlap not fully assessed**; a fresh query returns no graph. Explicitly selected saved history remains historical. Restart Neo4j and reload to revalidate current readiness. The actual HTTP/Bolt stop/restart check passed, but the native browser tool was unavailable: M09/M10 layout, keyboard, narrow-screen and hydration checks are untested. [Evidence and limitations](docs/m10-verification.json).

## M09: inspect study and cohort counts

Open [the saved source draft](http://127.0.0.1:3000/evidence?draft=f54ae132-7365-4978-97ff-e2b4414dbf45) and find **Studies and cohort records**. Create an explicit count assessment or select saved history, then inspect its pinned registry basis. Source-backed proposals and agent assessments stay unresolved until a human explicitly attests to identity. No agent has submitted a real human attestation.

Expand **Separate illustrative scenarios** and prepare a fixed scenario to compare two reports of one study, several analyses, meta-analysis, unknown overlap, and a historical identity correction. These synthetic counts never enter research. The separate count validator rejects “three independent studies” without the exact supported basis. Participant and independent-study totals stay unassessed. Dataset limits are200 records/assertions/reviews and8 assertions per record. [M09 verification and UI limitations](docs/m09-verification.json).

## M08: inspect a source-grounded draft

Open [the verified source draft](http://127.0.0.1:3000/evidence?draft=f54ae132-7365-4978-97ff-e2b4414dbf45), then choose **Inspect exact citation** to see the highlighted original paragraph and pinned source metadata. [The unanswerable example](http://127.0.0.1:3000/evidence?draft=67bec017-3cec-4ba3-a38c-5e3ce99f2f01) visibly abstains. These links use the existing local database.

From Question, prepare an evidence context and choose **Create source-grounded draft**. The historical M08 examples required exact wording from every cited excerpt, plus independent model and deterministic checks. New answers use the November 30 `m08-v5` policy: complete plain-language sentences may faithfully paraphrase qualitative findings when every cited passage supports them. Exact source quotations remain inspectable; number, entity, scope and count safeguards still apply. Quantitative statements retain conservative exact-wording requirements. Saved `m08-v4` answers keep their original wording and policy; ask the question again for a new explanation. Machine support is not expert review. Export was added in the M12 Brief workflow above. [Historical verification and retained failures](docs/m08-verification.json) · [Generated-answer design](docs/superpowers/specs/2026-11-30-generated-answers-design.md).

## M07: inspect the selected context

Open [Question](http://127.0.0.1:3000/question), select a ready saved hybrid snapshot, run a passage search, then choose **Prepare evidence context**. The panel shows intact selected passages, original and reranked positions, exclusion reasons, exact source excerpts, and partial usage/cost. Editing the question or filters clears the previous context.

The pinned `bge-reranker-v2-m3` call considers up to 30 fused candidates and returns up to 10. The final context contains at most eight chunks, two per document and 6,000 evidence tokens. Scores estimate relevance; they do not verify a scientific claim. A missing or failed reranker leaves a visible fused-order fallback with unavailable rerank scores. An uncertain request retains its cost reservation and is not automatically retried. No generation is part of M07.

Existing Pinecone credentials are reused. The checked public list rate is $0.002/request; fixed infrastructure and other operations are excluded. [Provider check](docs/m07-provider-check.json). The explicit acceptance command below uses the existing M06 snapshot and cached questions; it makes at most three initial rerank calls and one additional bounded search, with no new document/query embeddings:

```sh
uv run --project services/api python scripts/m07_smoke.py --live --snapshot 7672a950-1098-56b0-99e7-0e959b838510
```

Its sanitized report is `.local/m07-smoke.json`. Exit success requires real reranker results and cloud trace read-back. The separate timeout visual check is an explicitly illustrative offline fixture, not a substitute for this live check.

## Try the M06 hybrid search

The [M06 verification record](docs/m06-verification.json) records passed checks and ranking limitations. The [M06 walkthrough](docs/m06-walkthrough.md) explains the new Question flow, exact-identifier/paraphrase comparison, year/full-text filters, zero-result check and Week 2's lexical/hybrid concepts. Gene and disease remain editable. No new index or credential is required. The earlier dense preparation remains available in a secondary disclosure.

```sh
uv run --project services/api python scripts/m06_smoke.py
```

This default command runs offline hand-calculated ranking and filter checks. Its explicit live mode reuses the existing 46-chunk snapshot and two cached question vectors; the walkthrough describes its bounded read operations and authorization requirement.

## Try the M05 dense search

Open [Question](http://127.0.0.1:3000/question). Select a saved chunk set, review its partial embedding estimate, and prepare a dense snapshot. After it reports **dense ready**, search an exact topic and a paraphrase, then inspect the returned passages against their sources. Similarity is not scientific support.

The [M05 walkthrough](docs/m05-walkthrough.md) explains local OpenAI/Pinecone configuration, where to find an index name, manual acceptance, cache/usage checks, and Week 2's retrieve-side concepts. Keys go only in the ignored local `.env`. Existing-index validation is read-only by default. The learner explicitly approved a separate compatible index and bounded test in the existing paid Pinecone project; no plan upgrade, new subscription or replacement of the original index occurred.

```sh
uv run --project services/api python scripts/m05_index.py
uv run --project services/api python scripts/m05_smoke.py
```

The second command is an offline wrong-dimension check. Its `--live --chunk-set UUID` mode performs real embedding/index/search work on the explicitly chosen saved set and records `.local/m05-smoke.json`; it requires the local services and configured existing accounts. The current live report passed. Its final replay reused the snapshot and saved searches; their usage fields describe the original operations. Across those original operations, four embedding calls used 10,093 input tokens, estimated at USD 0.00020186 for embeddings alone. Pinecone, storage and other service costs are excluded. The first live verification stopped at its trace check; later read-back passed for all three roots and five children per operation. The earlier failure cause is unproven.

## Try the M04 chunk preview

Open [Library](http://127.0.0.1:3000/library), inspect an imported paper, and find **Token chunk preview** beneath the source-version selector. Keep **500 maximum / 75 overlap** and select **Create or reuse chunk set**. P06 produces 46 chunks, with three complex tables excluded. Select a chunk to compare it with highlighted original excerpts. Earlier configurations remain available under **Saved chunk sets**.

The [M04 walkthrough](docs/m04-walkthrough.md) explains tokens, overlap, immutable sets and the checks in simple terms. The [boundary comparison](docs/m04-boundary-evaluation.md) compares three settings on an explicitly illustrative fixture. Tokenization uses pinned `tiktoken==0.14.0` / `cl100k_base`; the first use may download its public vocabulary into the local cache. No API key or model request is needed. Maximum body tokens and title/section-plus-body input tokens are counted separately.

## Try the M03 source inspection

Open **http://127.0.0.1:3000/library** on this Mac with the database, API, worker and web server running.

1. Paste `https://pubmed.ncbi.nlm.nih.gov/34076851/` into **Paper link**, or choose **Use HSD17B13 example**. Lookup starts automatically after a short pause. Paternostro et al. (2021), its identifiers, and available CC BY 4.0 license evidence fill in for review. Looking up a paper does not add it to the Library.
2. Review the filled fields and linked permission evidence. Confirm public content and permitted reuse, then select **Import available full text**. Wait for **succeeded** and select **Inspect source** to see coverage, original source link, rights, artifact fingerprint, warnings and passages. XML provides section/paragraph IDs; no PDF page numbers are invented.
3. Import it again or use an equivalent DOI/PMC link. The existing content/version is reused when acquisition matches. It does not add a second paper or inflate a study count.
4. **Save citation only** explicitly saves metadata without article text. Use **Manual intake: direct file, PDF upload, abstract or citation** for other permitted inputs; its URL field expects a direct XML/PDF file. Manual identifier entry does not resolve the citation. Reuse evidence is required before full-text import. Missing permission or full text never becomes a successful full-text claim.
5. Select an immutable version in the drawer to compare full text with an abstract-only representation. Full-text coverage remains the current usable version if a later limited import arrives. **View import status** reopens a source's job; eligible failed jobs offer an explicit retry, up to three attempts.

`parsed` means text can be inspected. `needs_review` means identity, metadata or rights need attention. `quarantined` means no usable text can enter a later answer; OCR is unavailable. M04 chunk records remain immutable; M05 displays embedding status on their selected corpus snapshot. Real selected papers can enter paper review on Question. Evidence Workspace displays saved reviews and drafts; Brief uses a completed saved review. The separate M02 examples remain illustrative.

Import URLs are restricted to exact approved HTTPS hosts configured in `IMPORT_ALLOWED_HOSTS`; the defaults cover Europe PMC, PMC and the chosen publisher. Uploads are limited to 25 MB. XML and PDF parsing has separate process/time/resource limits. Supplements are recorded as links, not automatically acquired. Public accessibility alone does not establish reuse permission.

Paper lookup recognizes DOI, PubMed, PMC and Europe PMC article links, the selected Springer's `/article/DOI` form, and Europe PMC fullTextXML links. It extracts identifiers locally and queries fixed Europe PMC endpoints, not arbitrary publisher pages. Metadata and article-specific license evidence are separate from confirmed reuse. Previews expire after 30 minutes; refresh them before import if needed. Changing the link clears stale details and confirmation boxes. The lookup uses no OpenAI model or new credentials.

## Historical M02 walkthrough

Open **http://127.0.0.1:3000/library** on this Mac while the local web server is running.

In the current app, expand **Example library walkthrough** to use the separately labeled teaching examples. The following describes the original M02 demonstration; the main screens now use real source and review data.

1. **Library:** inspect the three synthetic documents; change their selection or search the list.
2. **Question:** edit the question, gene, or disease; preview example evidence. Empty selection or missing scope prevents review.
3. **Evidence Workspace:** open a source drawer, inspect the example passage and version, and include/exclude example items.
4. **Brief:** create and edit an illustrative draft. Export is unavailable because these fixtures are not research evidence.

Each screen has an **Explain this step** disclosure and **Preview screen states** controls for empty, loading, and error examples. The source drawer cycles focus between its two buttons with Tab/Shift+Tab; Escape closes it and returns focus to its opener. All example state lives in memory: navigating among the four screens preserves it, while refreshing or leaving the walkthrough resets it. Changing scope or selection clears stale evidence and drafts.

The exact visual choices are provisional and recorded in [design reference](docs/design-reference.md). No real papers, retrieval, model generation, exports, or new provider connections are involved in M02. Its public-facing defaults are editable HSD17B13 and metabolic liver disease; these preview fields do not change the backend settings.

The four-screen flow was checked in Chrome at 1440 px and Safari at 390 × 844 px. Checks covered edited gene/disease scope, including two of three example items, editing a draft without enabling export, long unbroken question text, empty selection, stale-result clearing, preview recovery, and keyboard reset. The final drawer keyboard fix was verified in Safari, including Tab/Shift+Tab cycling, Escape, and return to the exact source opener. See [M02 verification evidence](docs/m02-verification.json) for the recorded checks and their limits.

## Try the M01 connection check

Open **http://127.0.0.1:3000/diagnostics** when the servers are running. This utility retains the M01 connection check outside the four-item primary navigation.

If the chat link does not open, paste `http://127.0.0.1:3000/diagnostics` into Chrome or Safari's address bar on this Mac. This address points to the computer you are using. The frontend uses HTTP on port 3000; its diagnostic request checks allow only matching `127.0.0.1:3000` or `localhost:3000` origins.

1. Check that Database says **available**.
2. Click **Run success check**. Expect “Request saved”, a request ID, a trace ID, and “Saved and read back”.
3. Click **Run controlled failure**. Expect “Expected failure” with a different saved request ID. This failure is intentional.
4. With the existing LangSmith connection enabled, expect trace delivery to say **submitted**. When tracing is disabled, the trace ID is a local correlation ID only.

## Setup on macOS

Run these commands from the `human-genetics-evidence-lab` project root. This milestone was checked on Apple Silicon with Node 25.9.0, npm 11.12.1, Python 3.14.6, uv 0.12.23, and PostgreSQL 18.6. Runtime versions are recorded in `.node-version` and `.python-version`; application dependencies are pinned in the npm and uv lockfiles.

Install PostgreSQL 18 binaries if missing: `brew install postgresql@18`. This is local software, not a paid service. The setup helper uses its own project data directory and does not enable a system startup service. Homebrew may create an unused default cluster during installation; this project does not use it.

Install the pinned project dependencies:

```sh
npm ci --ignore-scripts
uv sync --project services/api --frozen
```

Create/start the local database, then initialize the diagnostic table:

```sh
python3 scripts/local_db.py start
(cd services/api && uv run --frozen python -m app.persistence)
```

The helper generates a local database password and writes `.env` with private permissions. It never prints the password. Both `.env` and `.local/` are ignored by Git. If an existing `.env` is present before first initialization, the helper stops rather than overwriting it. An existing database and its credentials are retained on restart.

To use an already configured local PostgreSQL instead, copy `.env.example` to `.env`, set `DATABASE_URL` locally, and initialize the table with the same command. The URL must name a loopback host and must not use query overrides. Do not run the database helper against an independently configured database. Non-Homebrew installations can set `HGEL_PG_BIN` to a PostgreSQL 18 binary directory.

Start the API in one terminal:

```sh
uv run --project services/api uvicorn app.main:create_app --factory --app-dir services/api --host 127.0.0.1 --port 8000 --no-access-log
```

Start the ingestion worker in a second terminal, from the API directory. It initializes the source, chunk and retrieval tables idempotently and resumes queued import/index work:

```sh
(cd services/api && uv run --frozen python -m app.jobs.worker)
```

Start the web page in another terminal:

```sh
npm run dev:web
```

For a production build, use `npm run build` followed by `npm run start:web` instead of the development server. Both bind to loopback. Stop servers and worker with Ctrl+C in their terminals. Stop only this project's database with `python3 scripts/local_db.py stop`; this retains data. Check it with `python3 scripts/local_db.py status`. Keep `data/artifacts` with the database when backing up: stored versions refer to those immutable files.

The API writes safe audit lines to its terminal. `--no-access-log` prevents raw request URLs from being logged. In the agent's verification session, terminal output is saved in ignored `.local/api.log` and `.local/web.log`.

## Check it

```sh
(cd services/api && uv run --frozen pytest -q)
npm run test:web
npm run typecheck
npm run build
uv run --project services/api python scripts/smoke.py
uv run --project services/api python scripts/m03_smoke.py
uv run --project services/api python scripts/m04_smoke.py
```

The smoke command requires the API, web server, and database to be running. It creates two diagnostic records with the same Origin header a browser sends, reads them back, checks a fake-secret input, and writes a sanitized report to `.local/m01-smoke.json`. Re-running it adds new diagnostic records; no scientific data or generation calls are involved.

For an isolated failure/retry HTTP walkthrough, stop the worker and run `uv run --project services/api python scripts/m03_failure_smoke.py`. It deliberately fails acquisition once, retries the same job against the real public source, rejects unsupported bytes, quarantines a blank PDF, and checks identifier-only coverage. Synthetic fixtures and their rows are removed with the disposable test workspace; the sanitized report is `.local/m03-failure-smoke.json`.

The separate M03 smoke command additionally requires the worker and existing LangSmith connection. It imports P06, repeats the request, tests identical-content reuse, creates a licensed abstract-only derivative of that same paper, checks all exact passage offsets/hashes, and reads back the real import trace and its child stages. It records sanitized IDs/results in `.local/m03-smoke.json`; no article text is committed. These are real source-version writes. Controlled unreadable-file, conflict, interruption and retry cases use isolated test workspaces in the backend suite. Run that suite while the long-running worker is stopped because worker ownership is deliberately global.

The M04 smoke requires the database, API, web server and the saved P06 full-text version. It builds/reuses the real 500/75 chunk set through the web proxy, checks every chunk against the saved source, and compares three configurations in a disposable fixture workspace. It verifies old sets and details remain unchanged before removing that fixture workspace. Its report is `.local/m04-smoke.json`; `--fixture-only` runs just the isolated comparison. It makes no model or cloud-trace call. The API initializes the additive chunk tables at startup. The suite must still run with the ingestion worker stopped; restart the worker afterwards.

To require actual cloud evidence as well:

```sh
uv run --project services/api python scripts/smoke.py --require-live-traces
```

Exit 0 means the requested checks passed. Exit 1 means a local check failed. Exit 2 means local checks passed but required live LangSmith traces were absent or failed verification. A plain local smoke pass does not complete M01.

## Optional existing LangSmith connection

M01's completion gate requires live root traces for both outcomes. No LangSmith account or subscription was created for this connection. The separate approved M05 Pinecone setup is recorded in progress. If using an existing account, enter `LANGSMITH_API_KEY` in the ignored root `.env` and set `LANGSMITH_ENABLED=true`. Restart the API after changing it. Never paste the key into chat, commit it, or use a `NEXT_PUBLIC_` variable for it.

The adapter currently targets `https://api.smith.langchain.com` and the configured `LANGSMITH_PROJECT`. It sends opaque IDs, fixed statuses, and constants; raw diagnostics, research text, nested provider errors, and environment metadata are excluded. Input/output bodies are hidden as a second precaution.

Cloud delivery states mean:

- `disabled`: the application made no cloud trace call.
- `pending`: delivery is unconfirmed; inspect the safe local audit log and LangSmith. A crash or database update failure must not turn this into “disabled”.
- `submitted`: create and completion requests returned successfully; the live smoke command still needs to read the trace back.
- `failed`: the trace request did not complete successfully; it may have partially reached the service. The local result is retained.

In LangSmith, locate both trace IDs and check their root runs, completion/error state, and matching request IDs. The live smoke command checks those fields and confirms the planted fake-secret marker is absent. A configured key alone is not proof of working traces.

The configured connection passed the required live smoke check on October 30, 2026 at 23:07 America/New_York. Both success and controlled-failure root traces were completed and read back; their IDs matched the saved records, and the configured key and fake-secret marker were absent from the returned traces. Links and sanitized results are in [verification evidence](docs/m01-verification.json).

## What is implemented

- Four real Next.js/React research screens in the approved visual style, separate labeled illustrative examples, a connection-check utility and a fixed same-origin API proxy.
- FastAPI health/readiness, success/failure diagnostics, and read-back routes.
- A PostgreSQL diagnostic table with workspace-scoped, parameterized access.
- Config validation, safe errors, UTC timestamps, local audit IDs, and an optional LangSmith adapter.
- Tests and safe local setup/smoke commands.
- Permitted public-source intake, immutable artifacts/metadata/versions/spans, PostgreSQL jobs and one resumable worker.
- A real Library with source/rights inspection, coverage, warnings, duplicate detection, bounded retries and sanitized ingestion stage traces.
- Immutable token-measured chunk sets, complete source mappings, conservative table row groups/exclusions, and a responsive chunk/source preview.
- M05 dense provider adapters, frozen corpus snapshots, durable indexing, content/config vector cache, scoped passage retrieval, usage and stage diagnostics; bounded live retrieval, canonical source and trace checks passed.
- Hybrid passage search, bounded reranking, source-grounded drafts and exact citation inspection.
- Source-backed study/cohort records, explicit overlap uncertainty and a separately pinned relationship projection.
- Recoverable paper reviews, immutable Brief revisions, machine verification and source-bound Markdown/JSON exports.
- Optional Open Targets context with original field provenance, visible partial coverage and exact publication reconciliation without inflating paper or study counts.
- Confirmed source withdrawal with a durable cleanup job and separate status for database, artifact, vector and graph cleanup; final M16 verification is still in progress.

Gene and disease remain configurable through `RESEARCH_GENE` and `RESEARCH_DISEASE`, with separately editable topic hints on Question. Defaults are HSD17B13 and metabolic liver disease. The hints customize search examples; they do not create an implicit hard filter or change the source metadata. Intake accepts other public research topics. Source-grounded answer generation is available through the saved paper-review workflow; support remains bounded to the selected excerpts.

## Learning and project documents

| Document | Purpose |
| --- | --- |
| [PRD](docs/PRD.md) | Product contract and milestones |
| [Decisions](docs/decisions.md) | Fixed stack, defaults, open items, and progression decision |
| [Source manifest](docs/source-manifest.md) | Original candidates and P06, with access and rights limitations |
| [M03 source notes](docs/m03-source-notes.md) | P06 attribution, rights, acquisition checks and coverage limits |
| [Evaluation plan](docs/evaluation-plan.md) | Ten research-question seeds and the completed bounded M00 model test |
| [Learning log](docs/learning-log.md) | Plain-language Week 2 explanations |
| [Progress](docs/progress.md) | Actual checks, outstanding work, and temporary batch authorization |
| [M01 verification evidence](docs/m01-verification.json) | Sanitized IDs and observed results |
| [Design reference](docs/design-reference.md) | M02 provisional visual choices and interactions |
| [M02 verification evidence](docs/m02-verification.json) | Automated and browser acceptance evidence |
| [M03 verification evidence](docs/m03-verification.json) | Actual import/trace IDs, tests, and browser acceptance |
| [M04 walkthrough](docs/m04-walkthrough.md) | Plain-language chunking lesson and inspection steps |
| [M04 boundary evaluation](docs/m04-boundary-evaluation.md) | Measured comparison of three chunk configurations |
| [M04 verification evidence](docs/m04-verification.json) | Actual source/configuration IDs, checks and browser methods |
| [M05 walkthrough](docs/m05-walkthrough.md) | Dense retrieval, observed passage rankings and partial usage |
| [M06 walkthrough](docs/m06-walkthrough.md) | Shared filters, word/meaning retrieval, RRF and learner checks |

M00 and M06 were rechecked before M07–M10. The user subsequently authorized sequential autonomous work through M14, with verification and independent review at every milestone. These records report agent verification, not human approval. That historical batch stopped at M14. The November 19 authorization now covers M15–M16; see the current progress record.

## Inspect the M14 Open Targets diagnostic

M14 provides a local operator CLI with fixed MCP tools and queries. It leaves paper-answer enrichment disabled. See the [M14 walkthrough](docs/m14-walkthrough.md) and [verification evidence](docs/m14-verification.json) for actual checks and limitations.

From this configured checkout, inspect or replay the original private run without network calls:

```sh
uv run --project services/api python scripts/m14_smoke.py --output .local/m14-live-20261104
uv run --project services/api python scripts/m14_smoke.py --replay --output .local/m14-live-20261104
```

Replay needs the original owner-only run artifacts and the same local `WORKSPACE_ID`; it does not require provider credentials. A replay pass verifies recorded requests, responses, field pointers and result consistency. Check the diagnostic's `status` and `complete` separately. Provider records do not count as independent studies or participants. The walkthrough explains the explicit narrower phenotype and shows how to inspect one saved source field. Existing output directories are never reused for live requests.
