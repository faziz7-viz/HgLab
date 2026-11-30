# Human Genetics Evidence Lab

**Week 2 RAG project by Faiza Aziz**

I built this app to help researchers ask questions about a saved collection of research papers and get clear answers linked to the evidence. Citations open the exact supporting passages so the researcher can check the source.

[Project documentation on Google Docs](https://docs.google.com/document/d/1YVOgWlNZwDzIvWpbGqfq90tC9aHsGaU98i0oihDDqaY/edit)

## The problem I wanted to solve

A chat can only hold a limited amount of information at once. Repeatedly pasting a growing collection into a conversation becomes impractical. Useful details can be overlooked, and a confident answer may be difficult to trace to its source.

My goal was to give researchers a reusable library: prepare the papers once, ask different questions whenever needed, and check the evidence behind each answer. The project focuses on human genetics and liver disease, with fatty liver as an example question.

## The research sources I use

For this project, I select published, open-access, peer-reviewed **original research papers**, with their publication metadata. I do not use review articles as the research-paper collection.

Metadata means details such as the title, authors, journal, publication date, DOI and PubMed identifier. These details help the researcher return to the original publication. I also check the available full text and reuse permissions. This is my source-selection scope; the app does not automatically certify that every imported publication is peer reviewed or original research.

## What RAG means and how I used it

**RAG stands for Retrieval-Augmented Generation.** In simple terms, the app finds useful information first, then uses that information to write an answer.

Preparing the library and answering a question are two separate steps. The app reads a paper, divides it into smaller searchable passages, and saves an index. This preparation can be reused while the source version and preparation settings stay the same. Changed sources or settings may need preparing again.

For each new question, the app searches the prepared library using both meaning and keywords. It selects relevant passages and gives them to the language model as the source material for its answer. This avoids loading the entire collection into every chat, but does not remove all context limits or guarantee that every useful passage will be found.

## The research workflow

1. **Add and prepare papers in Library.** Save the paper's publication details, available text and source version. Inspect the parsed text, then prepare its searchable passages.
2. **Ask a question.** On Question, keep **All parsed sources** selected to search the eligible prepared collection. For example: “What do the papers say about fatty liver?” A researcher can also choose a narrower saved scope.
3. **Retrieve relevant evidence.** The app searches the saved passages and ranks the results for that question. Searching the collection does not mean every paper will be relevant or cited.
4. **Read the generated answer.** Evidence shows explanatory sentences with numbered citations. The app checks the citation records and supporting passages; unresolved points are shown separately.
5. **Check the original text.** Open a citation to see the exact passage and its source. The researcher can judge whether the wording, population and context support the answer.
6. **Save a research brief.** Brief brings the answer, references and limitations together. Eligible revisions can be exported after the app's checks. Scientific review remains the researcher's responsibility.

The main flow is **Library → Question → Evidence → Brief**. The prepared library can support later questions without adding unchanged papers again.

## Where Open Targets fits

Open Targets is a free research tool that brings together genetic findings, including GWAS, and other scientific evidence. GWAS look across people's DNA for differences linked to diseases or traits. This helps researchers explore genes associated with disease and potential treatment targets. [Open Targets documentation](https://platform-docs.opentargets.org/)

The app can optionally show Open Targets information as separate database context. It remains distinct from the selected research papers and their citations. It does not turn a database association into a proven causal finding or an additional independent study.

## What I built and learned

I used Codex to help turn my research workflow into a working application. I defined source requirements, built the four-page flow, connected saved papers to retrieval and generation, and made the evidence inspectable.

I refined the Question page so researchers can search across all eligible parsed sources. I also improved the answer display to show complete explanations with citations, and fixed the source-panel layout. Checks covered the application behavior, saved answers, citation drawers, and desktop and phone-sized layouts.

The main lesson was that a useful research answer needs both readable explanations and traceable evidence. Retrieval, generation and citation checking each have a different role. An answer that sounds convincing still needs to be checked against the papers.

## Current result and limits

The current local demonstration uses two prepared papers. A saved fatty-liver question produced three supported generated sentences and one unresolved point. Its supporting citations came from one paper; this does not establish agreement across both papers or the wider literature.

This is a learning prototype that runs locally, not a publicly hosted research service. New-source end-to-end acceptance remains incomplete because of the recorded Europe PMC acquisition issue. Independent scientific validation is still pending. RAG and automated citation checks can help ground an answer, but they cannot guarantee completeness, accuracy or freedom from hallucinations.

## Technical reference

For developers who want to run or inspect the project: [local setup](docs/m16-setup.md), [operations](docs/operations.md), [evaluation report](docs/evaluation-report.md), and [verification history](docs/progress.md). Private credentials, imported papers and the local database are excluded from this repository.
