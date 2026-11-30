# M14: inspect the official Open Targets connection

**Agent-verified.** The implemented adapter passed its bounded live diagnostic, separate offline replay, saved-field inspection and independent final review. The returned evidence is partial; this is technical milestone verification, not scientific approval or product release. [Verification record](m14-verification.json).

M14 adds an operator command that resolves a target and phenotype, makes a bounded query, and saves inspectable responses. It does not add Open Targets records to paper answers or briefs. Paper enrichment remains disabled; M15 is outside this batch. The paper-MVP release also remains withheld for the limitations recorded in [M13](evaluation-report.md).

The fixed endpoint is the official **data MCP**, `https://mcp.platform.opentargets.org/mcp`. The documentation MCP is a different service. The data service is experimental, and its current contract is checked before each diagnostic. [Official documentation](https://platform-docs.opentargets.org/data-access/model-context-protocol).

## Run or inspect the diagnostic

Use a terminal in the existing configured project root. The command uses the current Python environment and local settings. The API, web server and database do not need to process new work for this diagnostic. No new model or subscription is introduced.

The acceptance command below was run once on November 4, 2026 (New York time; November 5 UTC). It makes real network requests and requires a new output directory. The saved directory now exists; inspect or replay it with the later commands:

```sh
uv run --project services/api python scripts/m14_smoke.py \
  --live --output .local/m14-live-20261104 \
  --target HSD17B13 \
  --phenotype 'non-alcoholic fatty liver' \
  --phenotype-id EFO_1001248
```

An existing output directory is never reused for another live attempt. Default inspection makes no network requests:

```sh
uv run --project services/api python scripts/m14_smoke.py \
  --output .local/m14-live-20261104
```

After a completed diagnostic has been saved, replay validates the wire artifacts and reconstructs the result without contacting the service. Replay checks that the saved workspace matches the current local workspace setting, using the app's default/environment-file precedence without requiring database, model, graph or tracing credentials:

```sh
uv run --project services/api python scripts/m14_smoke.py \
  --replay --output .local/m14-live-20261104
```

`replay: passed` means the saved result matches its bounded requests and responses. It does not establish scientific correctness. `partial` or `needs_review` can be a successfully recorded diagnostic outcome. Check the result status and `complete`, not just the process exit code. A failed or interrupted attempt remains preserved; no automatic retry or replacement run starts.

## Check the scope and completeness

Open the private `result.json` in the run directory. Check the target and phenotype IDs, their search text, the exact provider labels and the selection method. Discovery returned HSD17B13 as `ENSG00000170509` and phenotype `EFO_1001248` as **non-alcoholic fatty liver**. That explicit diagnostic phenotype is narrower than the app's broad “metabolic liver disease” default. An operator selection is not human scientific approval or proof that two labels are synonyms.

The command permits at most six tool calls, nine HTTP requests, two pages of ten evidence records and twenty records total. Response limits are one MiB per response and four MiB in aggregate. A ninety-second aggregate budget governs request admission, in-flight network/decode work and result finalization. The signal timer covers request admission (including the submitted audit callback), network and decode. It is disarmed for immutable received-receipt persistence and projection between requests; persistence and cleanup may outlast the aggregate budget. This is not a hard ninety-second bound on the whole process. If the budget expires during projection or persistence, finalization preserves validated records as partial (or unavailable with no records), with `complete=false`. A remaining cursor, provider warning, changed scope, missing page or second-page failure cannot become a complete empty result. Valid first-page records remain available with a partial warning if page two fails.

`pagination.reported_total` is a provider evidence-record count. It is not a count of independent studies, cohorts or participants. A score is retained in its original Open Targets context; it is not a calibrated probability of causality or drug success. Linked literature identifiers do not mean this app has read those publications. This diagnostic does not apply or replace the paper workflow's metadata filters.

The final implemented-adapter run returned twenty of 232 provider evidence records across two pages, with `status=partial`, `complete=false`, a remaining cursor and `PAGE_LIMIT`. It used five tool calls and eight HTTP requests, with zero generation calls and unknown provider dollar cost. Both the live command and separate offline replay exited zero. This verifies bounded connection/provenance behavior; the evidence coverage is incomplete. Synthetic truncation/failure tests remain separately labeled.

## Trace one returned field

Each retained record has a `provenance` entry for its fields. Find the entry for `score` or `literature`, then note its exchange index, JSON pointer, raw-response SHA256 and value hash. In `audit.json`, locate that operation's `exchange_artifact` and `raw_artifact`. The corresponding `exchange-NN.json` retains the parsed JSON-RPC response; `response-NN.raw` retains the exact wire bytes. Follow the pointer through `parsed_response` and compare the value with the retained field. Run offline replay to verify the binding and hashes.

The root inspection reparsed `response-07.raw` as SSE and checked the first returned record's `score=1` at `/result/structuredContent/data/target/evidences/rows/0/score`. Its raw SHA256 is `484eec0e3b27bc9de6f1189f6a0ff0dd56943f96d77443156928b562b1499125`; the value SHA256 is `6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b`. This source-defined score is not a probability of causality. The saved audit spans `2026-11-05T03:41:25.980212+00:00` to `2026-11-05T03:41:27.963325+00:00`; that approximately 1.98-second interval is an observation, not a hard process-runtime promise.

`release_if_supplied` is populated only from returned release fields and has its own provenance. Discovery supplied `{year: "26", month: "09", iteration: null}`. The MCP server's software version, `2026.7.1`, is separate and cannot fill in missing data-release metadata.

A timeout before egress, including after a submitted audit intent has been saved, is recorded as a local rejection rather than a fabricated HTTP exchange. It does not increase HTTP or tool counts. A finalization timeout is also a local rejection, bound to the preceding transcript and counters. Replay must validate these proofs as well as received responses.

Raw artifacts and audit files are owner-only and ignored by Git. Session headers are kept in memory, and console errors use fixed safe codes. The standalone diagnostic records a local audit; it does not claim an M14 cloud trace or cloud read-back. Usage reports actual call counts, zero generation calls and unknown MCP dollar cost rather than an invented zero price.

## What to expect from errors

A changed required tool/schema contract stops data queries. An ambiguous or mismatched entity mapping needs review; an identifier outside returned candidates is rejected. Authentication failures, timeouts and unavailable services remain distinct from an empty successful result. Arbitrary endpoints, GraphQL text and tool names are not CLI inputs.

There is no new browser screen in M14. The existing [Question page](http://127.0.0.1:3000/question), [saved paper review](http://127.0.0.1:3000/evidence?run=d7a442ab-8b64-4b91-ba93-fa5df6f4636f) and [saved brief](http://127.0.0.1:3000/brief?brief=ed89fa35-c92b-4b01-9a59-3aa81f8da76b) remain the paper workflow. Native UI checks are not a substitute for this command's source-response inspection, and no new browser behavior is claimed.

## Acceptance evidence

The final affected suite passed 188 tests, including the unchanged workflow enrichment gate, with 13 existing warnings. A broader backend checkpoint passed 2,092 tests before the last isolated admission/JSON identity corrections; the current 188-test suite covers those corrections. Independent final spec, quality and saved-evidence acceptance reviews passed. The reviewer replayed with network-client construction forbidden, reparsed all eight raw responses and verified all 150 field locators. The live run, separate replay and manual raw-score trace passed with the partial evidence coverage described above. Earlier failed checkpoints and root-owned discovery remain historical evidence. No learner understanding, human scientific review, cloud trace, M15 work, release, publication or deployment is claimed.
