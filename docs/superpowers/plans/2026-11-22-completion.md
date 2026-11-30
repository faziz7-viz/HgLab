# PRD completion and final engineering verification

> **For agentic workers:** Use superpowers:subagent-driven-development for independent implementation and review. Root schedules all database tests and live operations serially.

**Goal:** Complete remaining local engineering requirements, retaining the user's explicit decision to leave scientific validation pending.

**Architecture:** Continue the approved M15–M16 design in the configured `codex/through-m16` checkout. Extend existing immutable metadata/snapshot contracts and filters, finish the clean-workspace acceptance, and reconcile documentation with measured evidence.

**Tech Stack:** Existing FastAPI/PostgreSQL and Next.js/React; existing configured provider services only.

**Spec:** `../specs/2026-11-19-m15-m16-design.md`, PRD Sections 3, 7, 10, 12, 13 and M16. The November 22 user instruction “complete it” authorizes the outstanding engineering work identified in the readiness review.

## Constraints and decisions

- Preserve original corpus, saved artifacts and frozen M13 results. No held-out tuning or manufactured human review.
- Keep current checkout/private configuration and loopback services; no external publication.
- Stop the obsolete incomplete backend test process before new serial verification; preserve its failed log.
- Add explicit user-operated, append-only source metadata corrections with an expected revision and reason. Preserve original source metadata; stale writes fail, and affected verification/index readiness must require refreshed metadata.
- Support reviewed population, target, phenotype, ancestry, variant and study-type metadata consistently in indexing and hard filters. Missing values stay unknown. Do not infer metadata from prose or attest to scientific review.
- Preserve the later approved UI decision placing prepared source selection in Question. Reconcile this deliberate difference in the original PRD rather than reintroducing a second selection mechanism.
- Required final human scientific and usability acceptance remain explicitly pending. Engineering completion does not mean product release.

## Review focus

- Concurrent/stale metadata corrections, immutable older source/run provenance, and idempotent retries.
- Changed publication status or reviewed filters must not allow stale snapshots/briefs to pass verification.
- Unknown metadata and variant/study-type filters must behave identically in dense and lexical paths.
- Source removal must withhold saved outputs while preserving independently supported history.
- Real providers must retain budgets, uncertain-call handling, partial coverage and original source/count basis.

## Tasks

- [x] Diagnose and resolve current backend verification failures using existing regression cases.
- [x] Implement and review revisioned metadata correction and complete structured filters; publish the wire contract before UI integration.
- [x] Add the metadata correction form and missing filter controls using existing UI conventions; test stale/error/focus behavior.
- [x] Complete Library publication-year, source-type and population filters, and derive indexed-version/synchronization status from saved snapshots instead of a constant placeholder.
- [x] Run full backend tests serially, web tests, typecheck and production build on final code.
- [x] Verify final Library/metadata desktop/narrow layouts, combined filters, required-field validation, cancellation and keyboard behavior in Safari; inspect narrow Question annotation controls. Retain earlier citation, removal-cancel and review-packet evidence with their original revisions.
- [ ] Complete fresh live export and disposable-source withdrawal acceptance; do not infer those results from native validation/cancel checks.
- [ ] Run a clean archived installation and isolated permitted-source import, both review modes, citations/costs, export and removal verification with bounded configured providers.
- [x] Independently review changes and final evidence; fix material findings.
- [x] Update PRD, M16 walkthrough/verification, README, progress, decisions and learning notes. Preserve quality shortfalls and pending human gates; commit locally.

## Observed final limits

The November 22 native-control blocker was resolved after the user made Safari visible. Final Library/metadata visual and keyboard checks passed on November 24, including the 390 × 844 viewport. The browser check submitted no metadata save or human attestation. Earlier native removal cancellation/focus and review-packet checks retain their original evidence. The clean archive installed and built successfully, but fresh live acquisition failed before any provider budget use, and the unchanged acquisition preflight failed again on November 24. Both-mode/citation/export/withdrawal acceptance remains blocked and unchecked. Scientific validation remains pending as instructed.
