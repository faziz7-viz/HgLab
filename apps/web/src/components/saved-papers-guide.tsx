import Link from "next/link";

export function SavedPapersGuide() {
  return <section className="saved-papers-guide" aria-labelledby="saved-papers-guide-title">
    <h2 id="saved-papers-guide-title" className="sr-only">How to use your saved papers</h2>
    <ol className="saved-papers-steps">
      <li><span className="saved-papers-step-number" aria-hidden="true">01</span><div><h3>Save your papers</h3><p>Add permitted papers and prepare their text for search. Keep them in this library for future questions.</p></div></li>
      <li><span className="saved-papers-step-number" aria-hidden="true">02</span><div><h3>Keep asking questions</h3><p>Ask in your own words. The app searches your saved papers for useful passages, without another upload.</p></div></li>
      <li><span className="saved-papers-step-number" aria-hidden="true">03</span><div><h3>Check the cited text</h3><p>Open the source beside a supported point. See the exact words and what remains uncertain.</p></div></li>
    </ol>
    <div className="saved-papers-next">
      <p>Already added your papers? Check which ones are ready and ask your next question.</p>
      <Link href="/question" className="button primary">Ask your papers <span className="action-arrow" aria-hidden="true">→</span></Link>
    </div>
    <details className="saved-papers-explanation">
      <summary>How this works: RAG in plain language</summary>
      <div>
        <p><strong>RAG means Retrieval Augmented Generation.</strong> It finds useful parts of your papers before writing an answer. Your saved library provides the source material for each new question, so the answer does not depend on fitting the whole collection into a chat.</p>
        <p><strong>Prepare once.</strong> The app reads the paper text, divides it into smaller passages and prepares them for search. This is called ingestion and indexing. Prepared passages are reused; new papers, changed versions or changed processing settings may need preparation again.</p>
        <p><strong>Search for each question.</strong> This is retrieval. The app searches the included papers and selects relevant passages for the answer. Searching a paper does not mean every part reaches the answer or that every paper will be cited.</p>
        <p><strong>Check the support.</strong> The app checks proposed points against their citations and marks missing or uncertain support. If the selected passages do not provide enough evidence, it may give a partial answer or no answer. Search can miss useful passages, and computer checks can be wrong; a researcher still needs to review the result.</p>
        <p>Your papers stay in this local workspace. The app and its services need to be running when you ask a question.</p>
      </div>
    </details>
  </section>;
}
