# Four-screen demo script

**Target time: 4 minutes 40 seconds.** Open the saved artifacts before presenting. This walkthrough uses the completed M15 comparison, so it can be shown without starting a new review. The localhost links require the configured project workspace.

The demonstrated enriched Brief revision is `55322bed-b27b-42bd-a323-4c0133f0f253`. Check the revision before opening its saved exports. Their identities and content hashes are recorded in the [M15 verification record](m15-verification.json); do not substitute a later revision silently.

- [Paper-only evidence](http://127.0.0.1:3000/evidence?run=3c04d326-e166-4104-b68e-43902531d6d4)
- [Enriched evidence](http://127.0.0.1:3000/evidence?run=c726228d-c17c-4e12-a4d7-a221674c0b89)
- [Evidence with Open Targets unavailable](http://127.0.0.1:3000/evidence?run=9c53e638-fa87-4f3c-8b12-2abcaef678c2)
- [Enriched brief](http://127.0.0.1:3000/brief?brief=dcf68add-3c8c-43f3-be0c-454721bf19fa&revision=55322bed-b27b-42bd-a323-4c0133f0f253)

## 0:00–0:35 · Library

“Which genetic model was described as most robust for predicting advanced and significant fibrosis when added to well-known clinical factors? The Library records exactly which paper we used. Here's its saved full-text version, the reuse record, and the original source link.”

Open the Paternostro paper. Point out its CC BY 4.0 evidence and the warning that numbers from complex tables require manual review. Close the source drawer. [P06 provenance](source-manifest.md#p06--paternostro-et-al-2021--selected-first-m03-import)

## 0:35–1:25 · Question

Enter or show the recorded question and select the prepared snapshot. Open the saved source boundary and point out the filters. Turn on **Include Open Targets context** to reveal the separate external labels. Show **HSD17B13** and **non-alcoholic fatty liver** as the confirmed scope for this comparison. Open the saved reviews from the links above.

“The paper-only path uses the saved literature. In the enriched path the database lookup has its own confirmed scope and its own limits. Admission reserves up to USD 0.25 per review. The saved trace shows priced and partial costs, and Open Targets cost is unknown.”

## 1:25–2:25 · Evidence

Open one **Inspect exact citation** link. Read enough of its highlighted excerpt to connect it to the displayed claim and close the drawer with Escape. Show the original count basis and overlap panel on both saved reviews.

“Both use one paper. The Open Targets pane recorded 20 of 232 reported records across two pages and marks the result partial. One record matched the exact saved PubMed identifier, 34076851. Open that publication match to see the connection. The record adds context, while the independent-study and unique-participant totals remain unassessed.”

## 2:25–3:10 · Trace and failure

Open **Run details** and show the saved trace identifier, retrieval stages and citation checks. Point to the additional Open Targets stage in the enriched run. Then show the separate comparison case with a locally injected Open Targets connection failure.

“The local fault check made external context unavailable while the paper answer remained available. In the frozen paper evaluation, H08 separately rejected an altered citation identifier before publishing a finding. Both outcomes are visible and have different meanings.” [Frozen failure evidence](evaluation-report.md)

## 3:10–4:05 · Brief

Open the saved enriched revision. Show its question, supporting citations, unresolved limitations, separate database context and exports. Open the already recorded Markdown or JSON export for that exact revision and point to its version and checksum. Show the human-review control without recording an attestation.

“This revision passed the app's machine checks. The brief retains the source basis, count limits and database field provenance. Human review of the exact claims and citations is a separate recorded step.”

## 4:05–4:40 · Learning

“Codex helped turn an approved design into the working four-screen flow, wrote and ran checks, and traced a rejected citation back to its verifier. We measured a trade-off in the paper benchmark: the alternatives changed retrieval time and recall, and the faster 300/50 configuration fell just below the provisional reranked recall target. Human citation support, faithfulness and usefulness still need review.” [Measured results](evaluation-report.md)
