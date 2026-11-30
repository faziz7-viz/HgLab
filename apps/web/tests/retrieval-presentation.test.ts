import assert from "node:assert/strict";
import test from "node:test";
import {snapshot} from "./retrieval-fixtures.ts";
const presentation=await import("../src/lib/retrieval-presentation.ts").catch(()=>({})) as Record<string,any>;
test("workspace banners describe the real saved-source flow on all four routes",()=>{
 assert.equal(typeof presentation.researchBanner,"function");
 const library=presentation.researchBanner("/library"),question=presentation.researchBanner("/question");
 assert.match(`${library.title} ${library.detail}`,/source/i);assert.match(question.detail,/saved papers.*sources you can check/i);
 const evidence=presentation.researchBanner("/evidence");assert.match(evidence.detail,/expert review/i);
 const brief=presentation.researchBanner("/brief");assert.match(brief.title,/saved briefs/i);assert.match(brief.detail,/revisions.*export/i);
});
test("opening the brief example keeps the existing example-only research label",()=>{
 const illustrative=presentation.researchBanner("/brief",{example:true});
 assert.match(illustrative.title,/illustrative/i);
 assert.match(illustrative.detail,/teaching examples/i);
 assert.notEqual(illustrative.title,presentation.researchBanner("/brief").title);
});
test("cached accounting explicitly attributes preserved metrics and stages to the original saved search",()=>{
 assert.equal(typeof presentation.searchUsageProvenance,"function");
 const provenance=presentation.searchUsageProvenance({cached:true,created_at:snapshot.created_at});
 assert.equal(provenance.summary,"Original saved-search usage and stages");assert.ok(provenance.attribution.includes(snapshot.created_at));assert.match(provenance.attribution,/reservations, stages, and trace/);assert.match(provenance.currentWork,/no new embedding or Pinecone query calls/);
 const fresh=presentation.searchUsageProvenance({cached:false,created_at:snapshot.created_at});assert.equal(fresh.summary,"Usage, cache, and stage details");assert.equal(fresh.currentWork,"");
});
