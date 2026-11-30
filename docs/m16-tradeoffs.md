# Measured trade-offs and remaining quality gates

These observations distinguish engineering checks from scientific usefulness. They do not replace the frozen [M13 evaluation](evaluation-report.md). No held-out case was rerun or used to tune prompts, retrieval or source-verification rules during M15–M16.

## Preserved retrieval and completeness results

The frozen one-paper baseline used 500-token chunks with 75-token overlap. Its reranked recall was 1.0; the 300/50 alternative reached 0.8484848, below the declared 0.85 target. Both serial retrieval-plus-context p95 measurements exceeded three seconds. The mixed set of 31 completed workflows had a conditional p95 of about 25.251 seconds; the 29 completed first-pass cases did not meet the declared minimum of 30. Eleven answers were incomplete and H08 safely failed verification. These outcomes remain visible with their original denominators.

A development-only inspection of saved D02 illustrates the completeness gap. The question asked what was reported about rs72613567 and specifically measured liver outcomes. Its two machine-supported fragments described the scoring system and an incompletely understood protective mechanism. Those fragments did not fully answer the requested variant–outcome relationship. The context contained two chunks, consistent with the per-document cap. This establishes an example of the gap, not proof that the cap alone caused it or that increasing it would fix it. The source-wording checks were preserved. A future improvement needs a development-only comparison and human passage/answer labels before any new held-out evaluation.

## Same-question integration observations

All three M15 runs used the same frozen source scope and cached retrieval. Each produced one machine-supported paper claim and one citation.

| Case | Workflow execution | New estimated model cost | External coverage | Brief |
| --- | ---: | ---: | --- | --- |
| Paper-only | 18.601 s | USD0.006027 | No external calls | Draft |
| Enriched | 21.669 s | USD0.005385 | 20 of 232 records | Machine-verified |
| Injected external failure | 17.610 s | USD0.006192 | Unavailable | Draft |

These are three exploratory observations, not a percentile, latency target pass or causal performance comparison. The acceptance harness also reads and exports results; its larger end-to-end duration is recorded separately. External-provider price remains unknown, and cached retrieval usage is separate from newly estimated model cost.

The draft-only outcomes each retained two unverified limitations attached to the selected claim. The enriched run's claim had none and its selected basis passed the stricter Brief check. External context never enters paper generation, so this difference is not evidence that enrichment improved the paper answer. Generation variability and separate export checks must remain visible rather than retrying until a preferred result appears.

## Boundaries preserved

- The optional external stage has a 20-second limit and preserves at least 60 seconds for the paper path. Two pages cap the retrieved external sample; a remaining cursor means partial coverage.
- Matching PMID 34076851 identifies a second source pointing to the existing document. It adds no study or participant. Study independence and unique participants remain unassessed.
- Machine checks validate bounded source relationships. Scientific completeness, applicability and usefulness require human judgment. The user explicitly kept scientific validation pending.
- Source withdrawal and physical cleanup are separate states. The final removal workflow must expose pending, failed or shared retention, and cannot recall already downloaded files or promise third-party telemetry deletion.
- The interface keeps primary tasks readable while exact versions, configuration, receipt hashes and diagnostic stages remain inspectable. Native Safari checks of the M15 four-screen interface caught issues that controller tests alone did not reveal. On November 22, native Safari also verified the M16 removal dialog's initial focus, Tab/Shift-Tab wrap, Escape cancellation and focus return, and rendered the six-case review packet with its blank worksheet. After browser control was restored on November 24, final Library/metadata checks passed at desktop and 390 × 844, including combined filters, required-field validation, cancellation and keyboard focus. The narrow Question annotation fields also rendered correctly. No metadata save was submitted, and no fresh-user acceptance was inferred.

The fresh November 22 acceptance attempt stopped before indexing and generation because the permitted EuropePMC download returned no usable response within the acquisition bounds. Separate standard clients also stalled after successful TLS; other diagnostic requests succeeded. This shows variable source availability, not proof of an application transport defect or a successful fresh walkthrough. The original failure is preserved, with a guarded continuation prepared but unexecuted.

The unchanged application acquisition path failed again in a single read-only November 24 preflight. The live gate remains blocked; browser verification does not substitute for the missing fresh review/export/withdrawal evidence.

The [human worksheet](m16-human-review.md) holds blank judgments and the fixed review sample. Release and final human acceptance remain pending. Scientific and fresh-user checks are still required, alongside resolution or explicit disposition of the measured completeness/latency shortfalls and completion of fresh live acceptance.
