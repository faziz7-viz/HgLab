# Generated answers from saved papers

The user wants a proper generated answer when they ask a question, rather than copied fragments presented as the answer. The existing RAG workflow already has separate extraction, drafting and semantic-support steps, but its prompt and deterministic checks require all answer wording to be copied verbatim. The interface then presents those fragments as large claim cards.

Use the existing drafting step to write complete, plain-language sentences in a coherent order, directly answering the question. Display supported sentences together with compact numbered citations. Keep exact paper quotations in the citation drawer and the detailed verification record. Unsupported statements and evidence gaps must remain visibly separate from the answer.

## Approach

Reusing the existing draft/support stages is the chosen implementation: it introduces no extra generation stage or budget increase. Merely rearranging copied fragments would not meet the user's request. Adding a separate summary model call would require another support-verification path and duplicate the existing generation stage.

Version the new semantic-support policy. Exact source quotes, offsets, source identity/version hashes and withdrawal checks remain mandatory. Paraphrased statements require the independent semantic verdict as well as numeric, entity and count safeguards. Preserve the old verifier rules for historical saved results; do not reinterpret old verification as new synthesis. New configuration hashes must prevent reuse of old extractive generations for new requests.

## Acceptance

- A supported paraphrase can pass the new policy without being a substring of a quote.
- A changed number, invented gene/variant, unsupported scope or uncertain support cannot become an established answer point.
- Exact source citations remain inspectable and bound to the saved source.
- Historical saved answers and Brief exports remain readable with their original policy.
- New answers read as connected prose, with evidence detail collapsed and gaps separate.
- Budgets, provider-call bounds, no automatic paid retries, source withdrawal and saved-run recovery are preserved.
- Verify actual generation and rendering with one bounded question using the user's existing prepared papers after deterministic tests pass. Scientific validation remains pending.
