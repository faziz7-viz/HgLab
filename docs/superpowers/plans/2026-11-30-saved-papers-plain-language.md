# Saved papers and plain-language research workflow

> **For agentic workers:** Use superpowers:executing-plans for implementation; delegate independent presentation work with explicit file ownership.

**Goal:** Explain and expose the existing save-once, ask-again, source-checking workflow for a nontechnical researcher.

**Architecture:** Preserve the persisted source, chunk, embedding and snapshot services. Improve the existing four-screen interface with a small three-step guide, a real Library-to-Question action, plain-language question/answer copy, and progressive disclosure of technical settings. Existing all-source and timestamp changes are part of the current working baseline and must be retained.

**Tech Stack:** Next.js, React, TypeScript and existing CSS; ReportLab for the printable walkthrough.

**Spec:** User's November 30 clarification in this conversation, reconciled into `docs/PRD.md`.

## Product statement and limits

Researchers need a reusable way to ask questions across their papers without repeatedly pasting the collection into a chat. A chat has a limited working context; putting more into it does not ensure every relevant detail is used. Save and prepare papers once, retrieve relevant passages for each new question, then inspect the cited support and any gaps.

- Preparation is ingestion/indexing; retrieval happens for each question.
- Reuse applies while source versions and processing settings stay unchanged. Changes can require preparation again.
- The local application must be running. Questions may be unsupported; RAG does not guarantee correctness or eliminate context degradation.
- Supported points cite saved papers. Unresolved claims and optional external context retain their separate labels.
- Preserve budget visibility, source readiness checks, exact citations, default all-source scope, and opt-in external context.
- Work in the current checkout because the prior authorized fixes and running application use it. Preserve its changes and private artifacts. The initial wording-only task excluded publication; the user's later HgLab request authorizes a clean source upload after the page checks. No paid review calls are needed.

## Implementation

- [x] Library and PRD: update the problem statement, add a compact three-step guide and plain explanation of RAG, add a real Ask your papers link. Files: Library page, new reusable-paper guide component, real-library, globals.css, retrieval-presentation, PRD.
- [x] Question: use a plain heading, reusable-source explanation, simple example question buttons, clear answer action and paper-only default explanation. Put technical budgets/settings behind details while keeping actual spending limits visible. Files: Question page, hybrid-search, library-corpus-scope, run-admission; update existing affected UI assertions.
- [x] Evidence: explain supported/uncertain points in plain language and add a visible Ask another question link using the same saved library. Preserve exact citation inspection and saved evidence. Files: Evidence page, run-workspace, evidence-draft as needed.
- [x] Walkthrough: revise the existing two-minute printable script around finite chat context, saved papers, repeated questions and cited support; retain honest demo limits and Codex disclosure. Render and inspect its single page.
- [x] Verify with existing web tests, typecheck and production build. Review changed files for overclaims and preserved controls; record actual results in progress.
- [x] Fresh desktop/narrow browser inspection: Safari became available for the user's follow-up. All four main pages were inspected at desktop and 390 × 844 widths. The radio sizing and hidden-page saved-answer loading defects were repaired and rechecked, including source-scope switching and exact citation drawers.

## Review focus

1. A returning user sees that existing prepared papers can be reused.
2. A source without readable text cannot be mistaken for search-ready material.
3. The main action produces an answer; optional passage search remains secondary.
4. A partial answer keeps unresolved statements visibly distinct and citations accessible.
5. Small screens retain usable headings, controls, source scope and navigation.

No new tests that merely repeat copy will be added. Existing disabled-state, scope, external-context and citation tests cover the changed controls; visual checks cover presentation.

## Verification record

November 30: baseline and final web suites both passed 370/370. Typecheck and production build passed. Independent code/content review found no material issues. The updated local production server returns 200 for Library, Question, Evidence and health; expected new copy is present. Read-only saved-run checks confirm a completed partial answer, four of five machine-supported claims, five citations and two ready prepared papers. No paid review, import, source edit or external publication was performed. The revised 189-word, one-page script passed extraction/bounds and visual PDF checks. Browser rendering remains unverified for the stated tool-availability blocker.

Later November 30 follow-up: the browser blocker was resolved and the four-page checks above passed. Two meaningful loader regressions were added; the final web suite passed 372/372, strict TypeScript checking and production build passed, and independent review found no material issue. See the latest `docs/progress.md` entry for actual check scope and unchanged scientific/fresh-import limits.
