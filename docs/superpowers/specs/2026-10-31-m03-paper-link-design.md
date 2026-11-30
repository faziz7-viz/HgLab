# M03 refinement: import from a paper link

Status: implemented as an M03 refinement following the learner's clarification that pasting must fill the fields automatically. M03 understanding review remains open; M04 remains unapproved.

## Intent and agreed preference

The learner wants to reduce manual entry and understand what gets imported. Their stated starting point is a **paper link**. Make that the main Library entry, with citation details filled from source records and a review before import. HSD17B13/metabolic liver disease remains the first test case, not a restriction: gene and disease remain configurable and importing a paper must not silently change them.

## Approaches

The discussion considered starting with a paper link or an uploaded PDF. The learner chose a paper link. Link lookup can use structured publication records; PDF citation extraction is more uncertain and remains a secondary manual path. Improving the existing manual form alone would still make users locate and enter citation fields.

Builder recommendation: initially recognize DOI links, PubMed article links, PMC article links, and Europe PMC article links. Resolve their identifiers through fixed public metadata API endpoints. Arbitrary publisher pages are outside this first refinement; show how to supply a DOI or supported article link instead. No broad crawler or new paid service is proposed.

## What the user sees

1. **Paste a paper link.** One input starts lookup automatically after 600 ms without further typing; a refresh/retry action is available. This follows the learner's clarification after the initial Find paper proposal. Keep the HSD17B13 example convenient. PDF upload, pasted abstract, and manual citation entry remain under a secondary disclosure.
2. **Review the paper.** Show filled title, authors, year, identifiers, metadata source, candidate full-text availability, and available license evidence. The implementation keeps these fields visible to make automatic filling apparent; title/authors/year can be corrected, while identifiers and detected license evidence stay tied to the lookup. Manual correction remains a secondary path. Missing values stay explicit. Loading and lookup errors are announced accessibly.
3. **Import.** For an eligible source, confirm public content and recorded permission, then use the existing import job. Where no permitted full text is identified, offer **Save citation only** explicitly. Do not silently substitute an abstract or claim full-text success. Keep abstract intake separately labeled.

Availability in the preview is provisional. Only a completed import can say what readable text was actually acquired. A metadata lookup must not create a document or inflate the Library count.

## Data and behavior

- Extract recognized identifiers without fetching arbitrary submitted URLs. Use bounded requests to fixed trusted endpoints and retain current acquisition limits.
- Record the lookup source and time. Bind import to a server-validated lookup snapshot/reference; never treat editable browser fields as independently verified source data.
- Changing the link invalidates the preview. Citation corrections remain visibly user supplied. Recheck acquired identifiers and observed license against the reviewed source; conflicts need review.
- Prefill article-specific license evidence where present, preserving user confirmation. An open-access flag alone is insufficient; missing permission stays unresolved.
- Reuse current jobs, retries, immutable artifacts, and identity/hash deduplication. Equivalent links must resolve to one paper, preserving an existing fuller version.
- Do not infer publication status from missing metadata. Existing bounded checks retain their stated scope.
- No chunking, embeddings, retrieval, generation, OCR, bulk import, or scientific result extraction. Metadata lookup needs no OpenAI model or credentials pasted into chat.

## Proposed files and purpose

The table records the implementation areas; exact changes and checks are tracked in the linked implementation plan and M03 verification record.

| File or group | Change and purpose |
| --- | --- |
| `services/api/app/ingestion/lookup.py` | New bounded identifier resolution and metadata/evidence preview service. |
| `services/api/app/ingestion/contracts.py`, `responses.py`, `routes.py`, `service.py`, `store.py`, `schema.sql` | Add typed lookup/confirmation contracts and provenance storage as needed; preserve existing import guarantees. |
| `apps/web/src/app/api/sources/lookup/route.ts` | New fixed web proxy for paper lookup. |
| `apps/web/src/components/paper-link-import.tsx` | New link entry and review component with loading, correction, and recovery states. |
| `apps/web/src/components/real-library.tsx`, `src/lib/ingestion.ts`, `src/lib/ingestion-backend.ts`, existing global stylesheet | Connect the flow, shared types, and responsive styling. |
| Backend lookup/integration tests and frontend import-flow tests | Check identity, coverage, rights, stale previews, duplicate handling, and user interactions. |
| Existing M03 verification, progress, decision, learning, and walkthrough documents | Record actual implementation and checks after the refinement is built. |

## Checks before calling the refinement complete

1. DOI and supported PubMed/PMC/Europe PMC links for Paternostro et al. (2021) resolve to DOI `10.1007/s12072-021-10200-y`, PMID `34076851`, PMCID `PMC8382644` and the expected citation. Merely looking up a paper creates no Library content.
2. Review and import the permitted HSD17B13 source without typing its citation fields. Inspect actual text coverage, citation, provenance, rights, warnings, hash, and trace.
3. Import it through a different supported link and repeat submission: one paper remains, with current duplicate/version safeguards intact.
4. Unsupported, malformed, unmatched, ambiguous, and unavailable lookups show useful recovery. No-full-text and unresolved-rights fixtures cannot become successful full-text imports.
5. Changing a link clears its preview; mismatching source identity/rights requires review; failed imports retain existing retry behavior.
6. Complete the flow by keyboard and at desktop/narrow widths. Run relevant backend/frontend checks, type checking, and production build; record actual results and limits.

## Learning and next gate

Explain lookup versus acquisition versus parsing: finding a paper's catalog details, obtaining its file, and extracting readable passages are separate steps. Explain why identifier matching and file hashes solve different duplicate problems.

The learner chose paper links, then clarified that pasting should automatically fill the fields. Implementation and demonstration remain within M03. M04 still requires the learner's explicit understanding confirmation and approval under the original PRD.
