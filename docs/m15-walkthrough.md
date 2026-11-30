# M15 — optional external context

M15 engineering verification passed on November 19, 2026. The user authorized completion through M16 and explicitly chose to keep scientific validation pending. These results are agent checks, not expert approval or release acceptance. The frozen M13 limitations remain in force.

## What changed

The approved ivory, black and coral design now spans Library, Question, Evidence and Brief. The real Library retains saved paper versions, rights and parsing warnings; diagnostic details are secondary. Question foregrounds the research question and explains saved source snapshots. Evidence and Brief retain exact citations, source coverage, count scope and export eligibility.

Open Targets is an optional checkbox, off by default. Enrichment requires an explicit gene/target and phenotype scope. The paper-only profile remains compatible. External records have their own source fields, receipt hashes, coverage and publication links. They cannot become paper claims or increase study/participant counts. A provider score retains its source meaning and is not presented as a probability.

## Actual same-scope comparison

The known development question was: “Which genetic model was described as most robust for predicting advanced and significant fibrosis when added to well-known clinical factors?” All three runs used the same frozen one-paper corpus, filters and registry revision. The external selection was HSD17B13 (`ENSG00000170509`) and **non-alcoholic fatty liver** (`EFO_1001248`), a narrower scope than the broad metabolic liver disease topic.

| Case | Paper result | External result | Brief export | New estimated USD |
| --- | --- | --- | --- | --- |
| Papers only | Completed, machine-supported | Zero external attempts | Draft | 0.006027 |
| Enriched | Completed, machine-supported | Partial: 20 of 232 records, two pages, further cursor present | Machine-verified | 0.005385 |
| Injected MCP transport failure | Completed, machine-supported | Unavailable; zero successful external HTTP responses | Draft | 0.006192 |

The two draft Briefs contain unresolved original run context (`UNVERIFIED_RUN_CONTEXT`); verified export correctly remains unavailable. The successful enriched Brief does not imply that enrichment improved the paper answer: external records never enter paper generation, and fresh generation can vary. All costs above are partial estimates; Open Targets dollars remain unknown. The three runs cost USD0.017604 in newly estimated model usage, with cached retrieval usage reported separately.

Independent inspection checked 148 external source fields against retained raw response bytes and their exact JSON pointers, including both raw and value hashes. It also checked the actual request cursor chain, row order, 10-row page size, stable total and continuation cursor. PMID **34076851** matched the already included paper exactly. The registry's proposed study link had no human attestation, so it did not establish a study identity.

The paper count basis remained identical in all cases: one document; zero identified studies, analysis records and cohort records; independent studies and unique participants unassessed. These zeros describe identified records in this scope, not absence of studies in the literature. The matched external publication did not add a second document or study. JSON and Markdown exports matched their saved content, revision and basis hashes; the enriched basis also binds its external-context hash.

The failure case used an explicit local transport fault restricted to `mcp.platform.opentargets.org`. It is evidence of fallback behavior, not an observed provider outage. Synthetic tests separately cover deadline, schema, ambiguity, filtering, uncertain-call recovery, revocation and export failures. No uncertain call was automatically repeated.

## Open the saved work

- [Enriched evidence](http://127.0.0.1:3000/evidence?run=c726228d-c17c-4e12-a4d7-a221674c0b89)
- [Enriched Brief](http://127.0.0.1:3000/brief?brief=dcf68add-3c8c-43f3-be0c-454721bf19fa)
- [Paper-only evidence](http://127.0.0.1:3000/evidence?run=3c04d326-e166-4104-b68e-43902531d6d4)
- [Unavailable-context evidence](http://127.0.0.1:3000/evidence?run=9c53e638-fa87-4f3c-8b12-2abcaef678c2)

These links require this local workspace and its configured services. Status reads reuse the saved result. Use a new Question only when intentionally starting a new review.

## Verification and limits

The backend suite passed 2,145 tests; nine other tests expired when macOS slept. All nine exact tests passed when rerun awake, without changing the absolute deadline. This is 2,154 passing collected tests across the two invocations, not a clean first invocation. The independent smoke checker passed 13 tests. The web suite passed 308 tests, TypeScript checking and the production build. Next.js was patched from 16.4.3 to 16.4.5 for its reported security advisories; the dependency audit reported zero findings.

Native Safari checks inspected all four real screens at 390 × 844 CSS pixels and desktop width, including real source/citation drawers. They exposed and led to fixes for hidden invalid-year focus, drawer focus return and two narrow-layout overflows. Follow-up observed the visible year error and correct field focus, exact Brief citation opener return, and corrected Brief history wrapping. Auxiliary graph/registry focus restoration and final removal UI remain in M16's final check.

The independent coverage checker deliberately fails closed on some malformed nonempty terminal receipt cases. Such cases need a separate raw receipt review; neither recorded live scenario has that limitation. A rare failure to start both supervised external subprocesses can retain a generic time-reservation fallback label; it still produces unavailable context and preserves the paper path.

See [sanitized results](m15-verification.json), [wire contract](m15-wire-contract.md) and [implementation plan](superpowers/plans/2026-11-19-m15-m16.md). Private receipts and complete research outputs remain local and ignored. M16 now completes managed source removal, clean setup, final hardening and review/demo materials. Scientific validation, independent fresh-user acceptance and release remain pending.
