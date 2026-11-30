# M03 source verification — P06

Review date: **October 31, 2026, America/New_York (EDT)**. Scope: select and inspect one permitted public HSD17B13/metabolic liver disease paper for M03. The topic remains configurable. These notes distinguish source-verification acquisition from the subsequent application import. **P06 is now parsed and inspectable; indexing is not started.** Application IDs and checks are recorded below; no ready corpus is claimed.

## Identity and attribution

Paternostro et al. **Combined effects of PNPLA3, TM6SF2 and HSD17B13 variants on severity of biopsy-proven non-alcoholic fatty liver disease.** *Hepatology International* 15(4):922–933 (2021). DOI `10.1007/s12072-021-10200-y`; PMID `34076851`; PMCID `PMC8382644`.

Authors in source order: Rafael Paternostro; Katharina Staufer; Stefan Traussnigg; Albert-Friedrich Stättermayer; Emina Halilbasic; Omar Keritam; Elias L. Meyer; Judith Stift; Fritz Wrba; Bence Sipos; Ali Canbay; Martin Schlattjan; Elmar Aigner; Christian Datz; Felix Stickel; Clemens Schafmayer; Jochen Hampe; Stephan Buch; Gerhard Prager; Petra Munda; Mattias Mandorfer; Peter Ferenci; Michael Trauner.

Attribution for displayed or derived text should retain this title, author attribution (with the full author list accessible), year/copyright, DOI/source link, CC BY 4.0 link, and an indication of parsing, normalization, excerpting, or other changes. The source does not endorse this project or its interpretations.

The publisher identifies June 2, 2021 as publication and version-of-record date, with issue date August 2021. The selected XML does not supply an explicit journal-version number. Preserve this uncertainty; an application artifact revision or checksum is not a publisher-version number.

## Acquisition and rights

The selected full text was retrieved successfully from the [EuropePMC fullTextXML API](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC8382644/fullTextXML). This structured API route was used instead of scraping the challenged PMC article page. The [EuropePMC core metadata record](https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:34076851&format=json&resultType=core) reports `isOpenAccess=Y`, `inEPMC=Y`, `inPMC=Y`, `license=cc by`, and `authMan=N`. These flags alone were not treated as rights clearance.

The **actual XML** at `front/article-meta/permissions` states copyright © The Author(s) 2021 and names Creative Commons Attribution 4.0 International. The [publisher article's Rights and permissions section](https://link.springer.com/article/10.1007/s12072-021-10200-y#rightslink) independently matches that article-specific license. It permits use, sharing, adaptation, distribution, and reproduction with appropriate author/source credit, a license link, and identification of changes. Material with a separate third-party credit may require separate permission. The [CC BY 4.0 license](https://creativecommons.org/licenses/by/4.0/) allows commercial and noncommercial reuse on its stated terms. Preserve its notices; do not add restrictions incompatible with the license.

Rights decision: `verified_for_selected_xml_with_attribution`. This applies to the selected XML/text and applicable article material, subject to those terms; it is not blanket permission for every linked external file. No deployment, publication, export, paid service call, or medical conclusion is part of this source verification.

## Ignored research artifacts

All paths below are under ignored `.local/recon/m03-source/`, outside the application corpus. Save times are observed filesystem timestamps in America/New_York, not application acquisition audit events.

| Artifact | Bytes | Save time on October 31, 2026 (EDT) | SHA-256 |
| --- | ---: | --- | --- |
| `PMC8382644.xml` — unchanged API response | 119,976 | 00:26:36 | `b0681cc25ea9ba5af032801ad0cedd14b96a584624a849508f6095ced39b5b42` |
| `PMC8382644-metadata.json` — unchanged core metadata response | 14,170 | 00:26:36 | `48e2aae9b0c7b58e7d84c07866873af6bc831ba547655a7ba3e987e02c15dc1f` |
| `PMC8382644-abstract-only.xml` — locally derived front-only input | 12,420 | 00:26:51 | `570e0d9b420c66078f2c438636e48c4a251e5210f97690cf2304da105151393d` |

The abstract-only input copies the original `<front>` (metadata, license, and structured abstract) into an `<article>` with no body/back. It is **a local transformation of a real paper**, not a synthetic paper or a separately supplied publisher artifact. Retain its derivation and `abstract_only` coverage if used to verify that behavior. It shares canonical identity with the full-text paper; it must not create another study count or silently replace a fuller version.

## Parsing expectations and limits

- Root is a JATS-style `<article>`, without an XML namespace or external DOCTYPE in this response. Metadata contains the matching DOI, PMID, and PMCID. The 23 ordered author `<contrib>` elements omit `contrib-type`; filtering only for `contrib-type="author"` would lose them.
- Abstract `Abs1` has nested sections for Objective, Design, Results, Conclusion, and a supplementary-information notice. Preserve hierarchy and exclude the notice from scientific-claim assumptions.
- Body major sections are `Sec1` Introduction, `Sec2` Methods, `Sec8` Results, and `Sec13` Discussion. Methods/Results contain nested sections. IDs are case-sensitive; abstract `sec1` and body `Sec1` differ. Other body sections include contributions, funding, declarations, footnotes, references, and associated data; do not silently treat these as results.
- The HSD17B13 results subsection is `Sec11`, paragraphs `Par19` and `Par20`. Original-source locator: [PMC section Sec11](https://pmc.ncbi.nlm.nih.gov/articles/PMC8382644/#Sec11). Its existence is confirmed from the XML; opening the PMC page itself encountered a browser challenge. Preserve XML section/paragraph IDs as the reliable acquired-artifact locators.
- Three `table-wrap` elements (`Tab1`–`Tab3`) have complex `rowspan`/`colspan` structure. Retain cell labels, headers, units, and locators; otherwise flag table reconstruction/quantitative extraction for review. Plain flattened table text is not verified quantitative evidence.
- Three figures have captions; captions do not prove that images were acquired or interpreted. Two supplementary-material nodes point to the same DOCX (`12072_2021_10200_MOESM1_ESM.docx`), one under associated data. Preserve/deduplicate that relationship; the supplement was **not acquired or parsed**. Coverage is incomplete for results requiring it.
- No PDF was acquired or parsed. Bibliographic pages 922–933 are known, but there is no verified mapping from XML paragraph to PDF page. No PDF readability, OCR, table-rendering, or page-level extraction claim is made. The selected XML's complex tables still require explicit table safety handling.

## Bounded publication-status check

Initial verification checked the [PubMed record](https://pubmed.ncbi.nlm.nih.gov/34076851/), [publisher article](https://link.springer.com/article/10.1007/s12072-021-10200-y), EuropePMC core metadata, XML related-article fields, and an exact-DOI web search with correction/retraction/erratum terms. No linked correction/retraction notice was found in those checks.

**Final bounded refresh completed at `2026-10-31T12:21:03Z` (08:21:03 EDT, America/New_York), read from the UTC clock tool after the source checks.** The refresh began at 12:20:45 UTC. This actual completion time replaces the earlier unverified 04:30 UTC value in the first-source catalog; it is a publication-status check time, not an acquisition or import time.

| Refreshed source / method | Actual observation |
| --- | --- |
| [PubMed EFetch XML](https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=34076851&retmode=xml), fetched using `curl` and parsed locally | Matching PMID; publication type `Journal Article`; `PublicationStatus=ppublish`; no `CommentsCorrections` element returned. The PubMed page also opened, but later web-tool keyword searches returned a one-line representation and were not relied on as proof of a complete page check. |
| [EuropePMC core metadata API](https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:34076851&format=json&resultType=core), refetched and parsed locally | Matching DOI/PMID/PMCID; `publicationStatus=ppublish`; publication types `research-article` and `Journal Article`; `dateOfRevision=2026-01-27`; no `commentCorrectionList` returned. |
| [EuropePMC XML API](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC8382644/fullTextXML), refetched and parsed locally | No `related-article` elements or article-meta status-marker elements returned. SHA-256 remains `b0681cc25ea9ba5af032801ad0cedd14b96a584624a849508f6095ced39b5b42`. Article-specific CC BY 4.0 permissions remain present. |
| [Publisher article](https://link.springer.com/article/10.1007/s12072-021-10200-y), reopened and its represented page searched | No correction, retraction, or erratum notice found in the returned article page; original-article/version-of-record identity and CC BY 4.0 rights remain visible. No separate Crossmark or comprehensive update-registry interrogation was performed. |

Refresh result: `no_notice_in_checked_record`. No linked correction/retraction notice was found within the returned source records. The initial exact-DOI web search was not repeated during this final refresh. No additional recon artifacts were saved by the refresh.

Record this as a **bounded source-record check on October 31, 2026**, not an exhaustive retraction-database review or a guarantee that no notice exists. Absence of a returned field or page keyword does not establish complete publication-status coverage. No independent-study, participant-overlap, effect, or medical conclusion was assessed.

## Links checked and access outcomes

| Source | Outcome and use |
| --- | --- |
| [EuropePMC XML API](https://www.ebi.ac.uk/europepmc/webservices/rest/PMC8382644/fullTextXML) | Successfully acquired with `curl`; XML parsed locally and checksum verified. Browser web tool could not render this API response. |
| [EuropePMC core API](https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=EXT_ID:34076851&format=json&resultType=core) | Successfully acquired with `curl`; identity, publication metadata, abstract, and access/license flags inspected. |
| [Publisher article](https://link.springer.com/article/10.1007/s12072-021-10200-y) | Opened successfully; article identity, version-of-record date, and article-specific rights inspected. |
| [PubMed](https://pubmed.ncbi.nlm.nih.gov/34076851/) | Opened successfully; title, authors, identifiers, dates, abstract, and visible status relationships inspected. |
| [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC8382644/) | Browser challenge; not bypassed. XML confirms article/section identity, but interactive PMC locator behavior was not verified. |
| [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Opened successfully; attribution/change notices and reuse terms inspected. |
| [PMC Open Access Subset guidance](https://pmc.ncbi.nlm.nih.gov/tools/openftlist/) | Opened successfully; article-specific license and approved automated-retrieval distinctions inspected. This is contextual guidance, not the selected article's license grant. |

Canonical [DOI URL](https://doi.org/10.1007/s12072-021-10200-y) is verified by the publisher/PubMed/API identifiers; it was not separately fetched to test redirects. Supplement and PDF download links were not fetched. Original P01–P05 manifest entries remain candidates, not acquired application records.

## Application import verified

The real local web proxy → API → PostgreSQL worker walkthrough passed at `2026-10-31T14:09:52.013423+00:00`. Document `2c6dc7b6-6730-45f1-aa73-c37d6bb931b3`, full-text version `261b64b3-cf6d-4cac-bf0f-bb8ab717bf4b`, job `c522bc4e-8e84-4933-a734-4bce438e8242`. The acquired XML hash matches the unchanged recon artifact. Parser `m03-parser-v1.1` preserved **85 spans**, including table footnote context, 23 authors, and one deduplicated unacquired supplement relationship. All 85 raw offsets and normalized hashes were checked. Three complex tables retain explicit quantitative-extraction exclusions.

A repeat request returned the same job; a different request for identical bytes reused the same document/version. The licensed abstract-only derivative has its own immutable version `e06b4b0f-884e-4b56-8389-173e69079c85`; the full-text version remains current. A completed LangSmith root and four child stages were read back with empty inputs/outputs. See [M03 verification](m03-verification.json). Native Safari acceptance subsequently passed at1440px and390px, including the source drawer, version/rights inspection, repeat-import notice, keyboard behavior and search recovery. Chrome observations remained stale; no M03 Chrome pass is claimed.
