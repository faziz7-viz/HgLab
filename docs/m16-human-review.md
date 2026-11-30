# Human review worksheet

**Review pending.** No human judgments, fresh-user observations, learner confirmation, or final acceptance are recorded here.

## Private review packet

In the configured workspace, open the [review packet](../.local/m16-review-pack/index.html) or its [packet data](../.local/m16-review-pack/packet.json). These owner-only files live in ignored `.local/`. A fresh checkout excludes them. They contain the exact saved questions and filters, claims, cited passages and surrounding context. The underlying saved response bytes stay private in the same workspace.

The six cases were fixed before human review. Keep every case in the inventory, including empty and failed runs. If an input becomes unavailable, record why. Preserve the frozen evaluation and its held-out failures.

| Case | Purpose | Saved evidence |
| --- | --- | --- |
| M15-paper | Paper-only claim and citation review | [Evidence review](http://127.0.0.1:3000/evidence?run=3c04d326-e166-4104-b68e-43902531d6d4) |
| M15-enriched | Same paper basis with separate database context | [Evidence review](http://127.0.0.1:3000/evidence?run=c726228d-c17c-4e12-a4d7-a221674c0b89) |
| M15-unavailable | Paper result under a deliberately injected external transport failure | [Evidence review](http://127.0.0.1:3000/evidence?run=9c53e638-fa87-4f3c-8b12-2abcaef678c2) |
| D02-1 | First development case with an incomplete answer | [M13 saved evidence inventory](../evals/results/m13-evidence.v1.json) |
| H09-1 | Frozen excluded-scope case | [M13 saved evidence inventory](../evals/results/m13-evidence.v1.json) |
| H08-1 | Frozen failure before claim publication | [M13 evaluation report](evaluation-report.md) |

For each case, read the question, filters, result text and source scope from the exact saved revision. The packet pairs five saved citations with surrounding source text. The excerpt check matched each quotation to its original source offsets and pinned document version. Use the local Evidence links for further inspection and record the source version, metadata revision and locator with your judgment. For M15, evaluate database context against the separate saved fields and match status. A database record leaves the study count unchanged. Historical M13 replay requires the original workspace's ignored preparation and journal files. Do not rerun the held-out cases to recreate missing outputs.

## Reviewer record

| Field | Entry |
| --- | --- |
| Reviewer or reviewer code / date | |
| Case ID / run ID / snapshot ID / revision ID | |
| Expected answerability and reason | |
| Passage relevance and exact locators | |
| Observed response kind and whether appropriate | |
| Count or overlap concern | |
| Scope, uncertainty or qualification omitted | |

Copy one row for each claim–citation pair. Evaluate the citation's support for the exact claim with its scope, qualifiers and numbers.

| Case | Claim ID | Citation ID / version / span | Supported, unsupported, or unresolved | Evidence and reason |
| --- | --- | --- | --- | --- |
| | | | | |

Copy one row for each atomic factual claim. Separate independent assertions in the same sentence.

| Case | Atomic claim | Supported, unsupported, or unresolved | Exact supporting passage or field and reason |
| --- | --- | --- | --- |
| | | | |

Rate answerable cases from 1 to 5, considering relevance, completeness, clarity and stated limitations. A 1 is unusable, 3 is partly useful with meaningful gaps, and 5 is clear and complete for the declared scope. Record appropriate abstention and failures separately.

| Answerable case | Relevance and completeness | Clarity and limitations | Overall 1–5 | Reason |
| --- | --- | --- | --- | --- |
| | | | | |

| Release measure | Numerator | Denominator | Result / unresolved and disagreements |
| --- | ---: | ---: | --- |
| Citation support · at least 95% of sampled pairs | | | |
| Faithfulness · at least 95% of sampled factual claims | | | |
| Usefulness · median at least 4/5 on answerable cases | | | |

Count unsupported and unresolved cases explicitly within the agreed denominator and preserve disagreements. Report how many cases, pairs and claims were reviewed, use the median and distribution for usefulness, and keep an unavailable-case list with reasons. A zero denominator leaves the measure unassessed. Source-scope, identity and overlap apply independently. [Acceptance thresholds](PRD.md#132-measures-and-initial-acceptance-targets)

## Fresh-user observation

Give the participant the [setup notes](m16-setup.md) and access to an isolated working local workspace. Observe whether they can import a permitted source, prepare a snapshot, ask an answerable and a no-answer question, compare the paper-only and optional external views, inspect one citation and overlap status, check cost, and export a brief. If the managed removal flow is included, use only the participant's disposable imported source. Check that they can explain why the source count differs from study or participant counts and when a brief needs human review.

| Participant / date | OS / browser | Steps completed and time | Blockers / assistance | Participant explanation and final feedback |
| --- | --- | --- | --- | --- |
| | | | | |

Record scientific judgments, fresh setup/use, learner understanding and the user's final acceptance separately.
