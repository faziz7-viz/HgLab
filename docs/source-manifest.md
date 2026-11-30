# Candidate public-paper manifest

Revision: M03-r1. Original candidate metadata/access review: October 30, 2026. P06 verification: October 31, 2026 (America/New_York). Topic: HSD17B13 and metabolic liver disease, our first configurable gene/disease test case.

**P01–P05 remain five candidates with no saved full-text artifacts and no application ingestion. P06 has been imported and parsed in M03, with a separate abstract-only derivative; it is inspectable but not indexed.** This is a curated starting list, not a systematic search, an approved corpus snapshot, or an independent-study count. Paper titles below are bibliographic titles, not conclusions endorsed by this project.

## Shared record fields

These values apply to every candidate P01–P05:

| Field | Current value |
| --- | --- |
| Metadata provenance | Linked PubMed, PMC, or publisher record; page/indexed-record limitations noted below |
| Candidate status | Real publication; awaiting source/artifact review |
| Public access | Abstract and public full-text location identified; local full-text availability is none |
| Rights clearance | Not granted by this manifest; see each article's notes |
| Publication-status review | Partial: bibliographic publication checked; comprehensive correction/retraction review not performed |
| Publication-status check completion | Pending before ingestion; no “no retraction” claim |
| Acquisition time, content checksum, local artifact, document version, indexed time | `null` — not acquired, parsed, or indexed |
| Ingestion status | `not_started` |
| Study identity / analysis inventory | Not curated |
| Study count / cohort count / unique-participant count | Unknown |
| Participant overlap / evidence independence | Not assessed |
| Scientific claims, effects, sample sizes, source spans | Not extracted |
| Phenotype mapping | Preserve original source labels; normalized identifiers/mappings pending review |

For P01–P05, metadata came from primary-source pages and, where page access was limited, indexed primary-source records. Some requests encountered browser challenges or publisher access restrictions; these were not bypassed. No PDFs/XML or full-text corpus artifacts are retained locally for P01–P05. P06 has separate acquisition and verification records below and in [M03 source notes](m03-source-notes.md).

## P01 — Abul-Husn et al., 2018

- **Title:** A Protein-Truncating HSD17B13 Variant and Protection from Chronic Liver Disease.
- **Journal:** New England Journal of Medicine, 378(12):1096–1106.
- **Identifiers:** DOI `10.1056/NEJMoa1712191`; PMID `29562163`; PMCID `PMC6668033`.
- **Metadata / public abstract:** [PubMed](https://pubmed.ncbi.nlm.nih.gov/29562163/).
- **Public full text:** [PMC author manuscript](https://pmc.ncbi.nlm.nih.gov/articles/PMC6668033/).
- **Type and inclusion reason:** Primary human genetic research with functional experiments; a starting candidate for HSD17B13 variant-focused questions. Functional experiments must remain separately labeled.
- **Rights evidence:** Publisher's indexed PDF record identifies Massachusetts Medical Society copyright (2018); an article-specific open reuse license was not verified. [Publisher record](https://www.nejm.org/doi/full/10.1056/NEJMoa1712191).
- **License:** Unknown. **Rights status:** `review_required`. A public author manuscript does not by itself establish reuse rights.

## P02 — Ma et al., 2019

- **Canonical PubMed title:** 17-Beta Hydroxysteroid Dehydrogenase 13 Is a Hepatic Retinol Dehydrogenase Associated With Histological Features of Nonalcoholic Fatty Liver Disease.
- **Journal:** Hepatology, 69(4):1504–1519.
- **Identifiers:** DOI `10.1002/hep.30350`; PMID `30415504`; PMCID `PMC6438737`.
- **Metadata / public abstract:** [PubMed](https://pubmed.ncbi.nlm.nih.gov/30415504/).
- **Public full text:** [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC6438737/).
- **Type and inclusion reason:** Primary human genetic research with functional experiments; useful for planning the separation of human evidence, histological outcomes, and functional context.
- **Metadata caveat:** PMC abbreviates the title's enzyme name to HSD17B13 and uses different spelling/capitalization. PubMed lists the journal issue in 2019; [NIDDK's publication record](https://repository.niddk.nih.gov/publications/5284) lists 2018. Preserve alternate title/date provenance and reconcile the acquired version rather than inventing another paper.
- **Rights evidence:** PubMed's indexed record attributes 2018 copyright to the American Association for the Study of Liver Diseases. No article-specific open license verified.
- **License:** Unknown. **Rights status:** `review_required`. NIH affiliations and PMC hosting do not establish public-domain status.
- **Publication-status follow-up:** PubMed links a letter and reply, PMIDs `31755564` and `31758706`. Their substance was not reviewed; these are not established corrections or retractions.

## P03 — Pirola et al., 2019

- **Title:** Splice variant rs72613567 prevents worst histologic outcomes in patients with nonalcoholic fatty liver disease.
- **Journal:** Journal of Lipid Research, 60(1):176–185. Issue year 2019; online publication October 15, 2018.
- **Identifiers:** DOI `10.1194/jlr.P089953`; PMID `30323112`; PMCID `PMC6314267`.
- **Metadata / public abstract:** [PubMed](https://pubmed.ncbi.nlm.nih.gov/30323112/).
- **Public full text:** [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC6314267/) and [publisher article](https://www.jlr.org/article/S0022-2275%2820%2932675-4/fulltext).
- **Type and inclusion reason:** Primary human case-control genetic research with transcriptomic analyses; candidate for exact-variant and phenotype-definition questions.
- **Rights evidence:** Publisher's indexed article text reports CC BY 4.0. Direct publisher opening returned an access error. PMC displays author copyright and an exclusive publishing-license notice; these observations differ.
- **License observation:** Publisher record: `CC-BY-4.0`, subject to direct artifact/version verification. **Rights status:** `artifact_version_recheck_required`. Do not apply the indexed publisher license to an unverified artifact.

## P04 — Luukkonen et al., 2020

- **Title:** Hydroxysteroid 17-β dehydrogenase 13 variant increases phospholipids and protects against fibrosis in nonalcoholic fatty liver disease.
- **Journal:** JCI Insight, 5(5):e132158; published March 12, 2020.
- **Identifiers:** DOI `10.1172/jci.insight.132158`; PMID `32161197`; PMCID `PMC7141400`.
- **Metadata / public full text:** [Publisher article](https://insight.jci.org/articles/view/132158), [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC7141400/), and [PubMed](https://pubmed.ncbi.nlm.nih.gov/32161197/).
- **Type and inclusion reason:** Primary human genotype-stratified research with liver, lipidomic, transcriptomic, and metabolic measurements; candidate for outcome-specific and functional-context questions.
- **Rights evidence:** The article identifies ASCI copyright (2020). [Journal license information](https://insight.jci.org/kiosks/terms) dates its general CC BY policy from August 20, 2020, after this paper's publication.
- **License:** Unknown. **Rights status:** `review_required`. Do not retrospectively assign the journal's current license to this earlier article.

## P05 — Ting et al., 2021

- **Title:** Loss-of-function HSD17B13 variants, non-alcoholic steatohepatitis and adverse liver outcomes: Results from a multi-ethnic Asian cohort.
- **Journal:** Clinical and Molecular Hepatology, 27(3):486–498.
- **Identifiers:** DOI `10.3350/cmh.2020.0162`; PMID `33618508`; PMCID `PMC8273635`.
- **Metadata / public abstract:** [PubMed](https://pubmed.ncbi.nlm.nih.gov/33618508/).
- **Public full text and license notice:** [PMC article](https://pmc.ncbi.nlm.nih.gov/articles/PMC8273635/).
- **Type and inclusion reason:** Primary human genetic research with case-control and longitudinal components; candidate for population-specific questions. These components are not presumed independent studies.
- **Rights evidence:** Article-specific notice reports Creative Commons Attribution–NonCommercial 3.0 and Korean Association for the Study of the Liver copyright (2021).
- **License:** `CC-BY-NC-3.0` observed. **Rights status:** `license_observed_use_conditions_pending`. Review the intended use, attribution, noncommercial condition, and selected artifact before ingestion or redistribution.

## P06 — Paternostro et al., 2021 — selected first M03 import

- **Title:** Combined effects of PNPLA3, TM6SF2 and HSD17B13 variants on severity of biopsy-proven non-alcoholic fatty liver disease.
- **Journal:** Hepatology International, 15(4):922–933. Published/version of record June 2, 2021; issue August 2021. An explicit journal-version number was not supplied; do not invent one.
- **Identifiers:** DOI `10.1007/s12072-021-10200-y`; PMID `34076851`; PMCID `PMC8382644`.
- **Metadata / original source:** [PubMed](https://pubmed.ncbi.nlm.nih.gov/34076851/), [DOI](https://doi.org/10.1007/s12072-021-10200-y), [publisher article](https://link.springer.com/article/10.1007/s12072-021-10200-y), and [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC8382644/). The PMC page returned a browser challenge during this verification; it was not bypassed.
- **Type and selection reason:** Primary human genetic research on biopsy-proven NAFLD that includes HSD17B13. Selected for clear article-specific reuse terms and working structured full text, not as an assertion of scientific findings or study independence.
- **Acquisition route:** [EuropePMC fullTextXML API](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC8382644/fullTextXML); metadata from the [EuropePMC core record](https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:34076851&format=json&resultType=core). Public full-text access and reuse rights were checked separately.
- **Rights evidence:** Actual XML `front/article-meta/permissions` and the publisher's article-specific “Rights and permissions” section agree on `CC-BY-4.0`, copyright © The Author(s) 2021. Preserve author/source attribution and the [license link](https://creativecommons.org/licenses/by/4.0/), identify transformations, and respect separately credited third-party material. **Rights status:** `verified_for_selected_xml_with_attribution`.
- **Verification artifact:** `.local/recon/m03-source/PMC8382644.xml`, 119,976 bytes; SHA-256 `b0681cc25ea9ba5af032801ad0cedd14b96a584624a849508f6095ced39b5b42`. Saved October 31, 2026 at 00:26:36 EDT (filesystem timestamp; America/New_York). This ignored research copy is not an application artifact version.
- **Publication-status check:** Bounded review of current PubMed/publisher records, EuropePMC core publication status/types, XML related-article fields, and exact-DOI correction/retraction/erratum search found no linked correction or retraction notice. This is not a comprehensive “not retracted” guarantee. See the recorded scope and limitations in [M03 source notes](m03-source-notes.md).
- **Coverage:** XML body, abstract, headings, paragraphs, three tables, and three figure captions are present. Supplementary DOCX references are recorded but the file was not acquired. Tables have complex spans and need structured handling/review; no PDF was acquired or parsed and no PDF page-level verification is claimed.
- **Application ingestion status:** `parsed`, indexing `not_started`. Acquired `2026-10-31T14:09:23.390637Z`; document `2c6dc7b6-6730-45f1-aa73-c37d6bb931b3`; full-text version `261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b`; job `c522bc4e-8e84-4933-a734-4bce438e8242`. Parser `m03-parser-v1.1` preserved 85 spans and 23 authors. Exact repeat reused content/version. A derived abstract-only version remains separately inspectable while full text stays current. [Verification](m03-verification.json) records hashes, trace, and checks. No ready snapshot, scientific claims, cohort or independent-study count is asserted.

## Admission rules for later ingestion

Before admitting any candidate, verify its identity/version, intended-use rights, acquisition route, publication status, and parseable coverage. Record acquisition time and checksum when an artifact is actually acquired; P06's source-verification acquisition is recorded above, separately from application ingestion. Preserve restricted or unclear cases as metadata-only until resolved. If only an abstract is permitted, label it abstract-only and limit claims accordingly.

Use an authorized acquisition method for PMC content and respect the article-specific terms. PMC explicitly distinguishes public hosting from reusable content. [PMC Open Access Subset guidance](https://pmc.ncbi.nlm.nih.gov/tools/openftlist/).

Only reviewed, eligible versions may enter a future corpus snapshot. Any synthetic fixtures belong outside that corpus and must say **“Illustrative — not research evidence.”** This manifest contains no synthetic papers, study findings, or evidence-count assertions.
