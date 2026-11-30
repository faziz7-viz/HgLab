import type {HybridSearchResult, ScopeCounts} from "./hybrid";

export const hybridScoreExplanation = "Combined order uses reciprocal rank fusion with equal weights of 1 for both branches. Each one-based branch rank contributes 1 / (k + rank), with zero for an absent branch. This score is not a probability or a measure of scientific support. Dense scores are cosine similarity; lexical scores are PostgreSQL English ts_rank_cd, with exact identifier matches and simple-config rank used for lexical ordering. Raw branch scores are never added.";
export function hybridScopeSummary(counts: ScopeCounts) {
  return `${counts.eligible_documents} of ${counts.total_documents} documents · ${counts.eligible_chunks} of ${counts.total_chunks} chunks eligible. ${counts.excluded_unknown_documents} documents · ${counts.excluded_unknown_chunks} chunks excluded for unknown metadata.`;
}
export function hybridUsageProvenance(result: Pick<HybridSearchResult, "cached" | "created_at">) {
  return result.cached ? {
    summary: "Original saved-search usage and stages",
    attribution: `Recorded for the original hybrid search at ${result.created_at}. These metrics, reservations, stages, and trace belong to that saved search.`,
    currentWork: "This cache retrieval revalidated source scope and filters. It made no new embedding, Pinecone query, or lexical ranking calls.",
  } : {summary: "Usage, cache, and stage details", attribution: "", currentWork: ""};
}

export function revealInvalidYear(
 disclosure:Pick<HTMLDetailsElement,"open">,
 field:Pick<HTMLInputElement,"isConnected"|"validity"|"focus">,
 schedule:(callback:()=>void)=>void=callback=>requestAnimationFrame(callback),
){
 disclosure.open=true;
 schedule(()=>{if(disclosure.open&&field.isConnected&&!field.validity.valid)field.focus();});
}
