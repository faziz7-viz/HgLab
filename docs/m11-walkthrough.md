# M11: a saved paper-review workflow

A linear chain runs steps in order. This workflow needs more structure: dense and lexical retrieval run together, no evidence stops generation, failed support may allow one repair, and interruption must resume from durable work. LangGraph records those transitions; PostgreSQL stores checkpoints, operation journals and immutable artifact references.

The workflow graph describes **what the application does next**. The Neo4j evidence graph describes **documented relationships among studies, analyses and cohort uses**. Completing a workflow stage does not establish study independence. No edge, a shared resource or membership in a meta-analysis does not establish independent participants either.

## Open the saved result

Start the local databases, API and web using README. Open `/evidence?run=d7a442ab-8b64-4b91-ba93-fa5df6f4636f`. Inspect the frozen question and snapshot, then each stage. Dense and lexical branches join before selection and generation. Inspect the exact citation and its original source version. The original count basis remains separate from the supported claim. Machine support of one exact quotation is not a complete expert synthesis or human scientific approval.

The actual verification interrupted a dedicated worker after retrieval and restarted the same run. The saved retrieval artifacts were reused. Three fresh generation calls produced extraction, a draft and support verification; reused context costs remain separately attributed. Costs are partial estimates, not billing reconciliation. Complete acceptance evidence belongs in the milestone verification record, not inferred from this walkthrough.

## New reviews and recovery

Start the dedicated `app.workflows.worker`, select a ready snapshot on Question, confirm filters, and start the review. Reloading the Evidence URL reconnects to saved progress. Cancellation is cooperative between stages and provider boundaries: an already submitted request may complete and remains charged. An ambiguous admission retains the original key so recovery cannot silently create a duplicate run.

If a worker exits, recovery examines durable stages and provider journals. Explicit resume is allowed only within the original120-second deadline and remaining limits. Received response bytes can be replayed; a submitted call with unknown outcome cannot be sent again. Completing a review, producing insufficient evidence, losing an optional graph service, failing, and cancelling remain distinct outcomes.

An optional graph outage can leave a degraded result with honest overlap warnings. Removed sources invalidate publication. Repair is bounded to one attempt; lack of support remains visible rather than being relabeled as certainty. Synthetic relationship demonstrations stay separate from the research result.

Native browser checks are currently unavailable in the agent environment. HTTP, component and controller checks do not establish layout, keyboard behavior or browser hydration; those limitations must remain recorded.
