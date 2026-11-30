import { DEMO_LABEL } from "./demo.ts";
import type { SearchResult } from "./retrieval.ts";

export function researchBanner(path: string, { example = false } = {}) {
  if (path === "/library") {
    return { title: "Your paper library", detail: "Save sources once. Reuse them for new questions." };
  }
  if (path === "/question") {
    return { title: "Ask your papers", detail: "Find answers in your saved papers, with sources you can check." };
  }
  if (path === "/evidence") {
    return { title: "Check the answer", detail: "Cited text and visible gaps help you review each point. Expert review is still needed." };
  }
  if (example) {
    return { title: DEMO_LABEL, detail: "This walkthrough uses teaching examples." };
  }
  return { title: "Saved briefs", detail: "Review exact revisions and check export eligibility." };
}

/** Cached responses preserve the original durable audit; no accounting values are rewritten. */
export function searchUsageProvenance(result:Pick<SearchResult,"cached"|"created_at">){
 if(!result.cached)return {summary:"Usage, cache, and stage details",attribution:"",currentWork:""};
 return {
  summary:"Original saved-search usage and stages",
  attribution:`Recorded for the original search at ${result.created_at}. The metrics, reservations, stages, and trace below belong to that saved search.`,
  currentWork:"This cache retrieval revalidated the saved result's source scope. It made no new embedding or Pinecone query calls.",
 };
}
