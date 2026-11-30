# M02 design reference

Design contract: [PRD Section 3](PRD.md#3-four-screen-experience) and [M02](PRD.md#m02--build-the-four-screen-shell-with-labeled-fixtures). The user authorized this milestone with “the check passd- move to next milestone”, following the M01 walkthrough. Original approved screen images are not available in this repository; no pixel match or approval of exact tokens is claimed.

## Intent and scope

Create a clickable Library → Question → Evidence Workspace → Brief walkthrough. Every source, passage, finding placeholder, and brief is synthetic and marked **Illustrative — not research evidence**. No scientific results are invented. HSD17B13 and metabolic liver disease are editable starting values, not fixed product limits.

The existing PRD determines the four-route approach. Shared React state carries selection and scope between routes. A local-only shell is sufficient for M02; API-backed fixtures would add storage and workflow behavior belonging to later milestones. The builder chose in-memory state: refresh resets the demonstration, and no research questions or fixtures are sent to external services. Existing M01 diagnostics remain a utility, outside the four-item primary navigation.

## Provisional visual choices

| Token | Proposed value / use |
| --- | --- |
| Canvas | `#f7f5ef`, ivory |
| Surface | `#fffefa`, near-white |
| Primary text | `#24231f`, warm black |
| Secondary text | `#625f56` |
| Border | `#dcd8cd` |
| Accent | `#f0a18d`, coral with dark text |
| Focus | `#a63825`, dark coral outline |
| Type | System sans-serif for controls/body; Georgia for page titles |
| Spacing | 4, 8, 12, 16, 24, 32, 48 pixels |
| Content width | 1200 pixels maximum; responsive padding |

These are builder proposals within the PRD palette. Active navigation uses a line and text weight as well as color. Statuses use words. Tables become labeled cards on narrow screens. The full flow was reviewed at 1440 px in Chrome and 390 × 844 px in Safari.

## Screen behavior

- **Library:** Three example document records, title search, selection, document counts, source details, and a clear path to Question. Empty/loading/error previews are visibly labeled simulations. Real importing is unavailable.
- **Question:** Editable question, gene and disease; selected document count and scope. Empty selection or missing question/topic prevents the example review. No cost estimate is invented.
- **Evidence Workspace:** Example finding placeholders and their labeled passages; include/exclude controls; missing population/effect/overlap stated as not assessed. Selection or scope changes invalidate the old preview. Creating a draft requires included example evidence.
- **Brief:** Clearly marked example draft with scope, selected evidence, limitations, references, and method. Editing retains draft status. Real export stays unavailable; there is no download or export endpoint.

## Accessibility and teaching

Exactly four primary navigation destinations, visible focus, skip link, named fields, native buttons/checkboxes, semantic headings, and a native modal source dialog. Tab and Shift+Tab explicitly cycle between Close and Return to workspace, including when the browser's Tab preference skips buttons. Escape closes the dialog; focus returns to its opener. A restrained “Explain this step” disclosure describes what would eventually require retrieval, generation, verification, or ordinary state. A separate state-preview control makes empty/loading/error views inspectable without pretending a service failed.

## Checks

State/proxy tests, type checking, and production build passed. Observed browser checks include:

- **Desktop:** Chrome at 1440 px completed all four screens. PNPLA3 / liver fibrosis demonstrated configurable scope; three selected documents produced two included items in an edited illustrative draft, with export still unavailable.
- **Narrow width:** Safari at 390 × 844 px completed the full flow. A long unbroken question wrapped in Question, Evidence Workspace, and Brief.
- **State guards:** Empty selection blocked review. Changing the question cleared both the old evidence preview and draft. Shared empty/restore, loading/cancel, and error/retry controls were exercised in Evidence Workspace. Keyboard reset restored the three examples.
- **Drawer:** The final focus fix was verified in Safari: Tab moved to Return to workspace, Tab cycled to Close, Shift+Tab returned to Return to workspace, and Escape returned focus to the exact Inspect source A opener. Chrome had verified an earlier drawer fix; its UI became unavailable for a final retest, so final Chrome verification is not claimed.

These checks validate the illustrative interface, not scientific answers. No provider calls were made by the M02 shell. Detailed results are recorded in [M02 verification evidence](m02-verification.json). Implementation checks are complete; learner understanding and explicit M03 approval remain pending.
