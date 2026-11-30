# Generated answers implementation plan

**Goal:** Generate a readable, cited explanation from saved papers instead of displaying only copied fragments.

**Architecture:** Reuse existing extraction, draft and support stages. Introduce a versioned paraphrase policy with unchanged exact quotation checks, then render supported statements as answer prose with inline source controls.

**Tech stack:** Existing Python/FastAPI generation workflow and Next.js/React interface; no dependency additions.

**Spec:** `docs/superpowers/specs/2026-11-30-generated-answers-design.md` (user's current request supplies authorization).

## Constraints and review focus

Preserve all previous working-tree fixes and the existing budget/call limits. The running app uses this checkout, so implementation stays here; a separate clean publishing checkout receives checked source later. Backend and frontend work have distinct file ownership and coordinate their checker contract. Do not reset the root checkout or publish private artifacts. Check unsupported paraphrases, number/entity changes, old saved results, Brief rechecks/exports and stale generation reuse.

## Work

- [x] Backend: failing paraphrase/unsupported/legacy regressions; versioned verifier, generation prompt, canonical readback, Brief policy and configuration compatibility. Preserve extraction quotes and source controls.
- [x] Frontend: failing validation/presentation regressions; version-aware validation, supported answer paragraphs with inline citations, separate gaps and collapsed evidence details.
- [x] Integration: inspect changes, full web tests/typecheck/build and backend checks with background workers stopped; independent review of the combined policy.
- [x] Live generation and compatibility: restart services, run the bounded paper-only question after the extraction correction, inspect exact source binding and actual browser-validator acceptance, and confirm historical paper-only answer readback.
- [x] Responsive presentation: inspect supported paragraphs and numbered citation controls with a real historical answer at desktop and 390 × 844, including exact drawer focus restoration.
- [x] Reopen the newly generated example after native Safari access returns: verify all three supported paragraphs, separate unverified notes and unresolved point, and the exact citation drawer at desktop and 390 × 844. Confirm reachable drawer controls and focus restoration, then recheck the historical Brief, Question and Library.
- [x] Document results and prepare the checked public-source snapshot for HgLab.

## Session record

The initial audit identified verbatim requirements in the draft prompt, backend verifier/readback, and frontend evidence/Brief validation. No active review was present before stopping background review and snapshot workers for testing. Backend and frontend implementation are delegated with separate file ownership; root coordinates integration and the live walkthrough.

The first bounded live run returned insufficient evidence: the extractor removed inline bibliography markers from relevant source quotations, so exact-location checks rejected them. Its known result is retained. The extraction prompt was corrected to preserve every source character and select complete, question-relevant findings; exact-location checks were not relaxed. A regression rejects the altered quotation and accepts its intact source version. One further bounded validation uses the corrected configuration, with no automatic provider retry or budget increase. Browser admission policy now distinguishes the corrected extraction configuration while preserving unresolved request identities.
