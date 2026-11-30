import assert from "node:assert/strict";
import test from "node:test";
import { createPaperLinkLookup, paperLinkImportInput, type PaperLookupState } from "../src/lib/paper-link-import.ts";
import type { PaperLookup } from "../src/lib/ingestion.ts";

const paperUrl="https://doi.org/10.1007/s12072-021-10200-y";
const otherUrl="https://pubmed.ncbi.nlm.nih.gov/34076851/";
const preview:PaperLookup={
  lookup_id:"14b85ca1-4e4a-4e88-b979-a5213d03b583",input_url:paperUrl,
  metadata:{title:"Illustrative — not research evidence.",authors:["Paternostro R"],publication_year:2021,doi:"10.1007/s12072-021-10200-y",pmid:"34076851",pmcid:"PMC8382644",canonical_url:paperUrl,source_type:"primary_research",publication_status:"not_checked",status_checked_at:null,status_check_note:null},
  rights:{license_label:"CC BY 4.0",license_url:"https://creativecommons.org/licenses/by/4.0/",evidence_url:"https://europepmc.org/articles/PMC8382644",statement:"Article-specific license evidence",reuse_permitted:false},
  source_url:"https://www.ebi.ac.uk/europepmc/webservices/rest/PMC8382644/fullTextXML",availability:"full_text_candidate",checked_at:"2026-10-31T14:00:00Z",expires_at:"2026-10-31T15:00:00Z",provider_url:"https://europepmc.org/article/MED/34076851",warnings:[],
};
const now=Date.parse("2026-10-31T14:30:00Z");
function deferred<T>(){let resolve!:(value:T)=>void;let reject!:(reason:unknown)=>void;const promise=new Promise<T>((yes,no)=>{resolve=yes;reject=no;});return{promise,resolve,reject};}
async function flush(){await Promise.resolve();await Promise.resolve();}

test("pasting a valid HTTPS link automatically looks up only after typing settles",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});
  const requests:{url:string;signal:AbortSignal}[]=[],states:PaperLookupState[]=[];
  const controller=createPaperLinkLookup(async(url,signal)=>{requests.push({url,signal});return preview;},state=>states.push(state));
  t.after(()=>controller.dispose());
  controller.updateUrl("https://doi.org/10.1007/unfinished");
  t.mock.timers.tick(400);
  controller.updateUrl(paperUrl);
  t.mock.timers.tick(599);assert.equal(requests.length,0);assert.equal(states.at(-1)?.status,"waiting");
  t.mock.timers.tick(1);await flush();
  assert.equal(requests.length,1);assert.equal(requests[0].url,paperUrl);assert.equal(states.at(-1)?.preview?.metadata.title,"Illustrative — not research evidence.");
});

test("incomplete, HTTP and credential-bearing links never start a lookup",t=>{
  t.mock.timers.enable({apis:["setTimeout"]});let requests=0;const states:PaperLookupState[]=[];
  const controller=createPaperLinkLookup(async()=>{requests++;return preview;},state=>states.push(state));t.after(()=>controller.dispose());
  for(const url of ["https://","http://doi.org/paper","https://name:secret@doi.org/paper",""]){controller.updateUrl(url);t.mock.timers.tick(1000);assert.equal(states.at(-1)?.preview,null);}
  assert.equal(requests,0);assert.equal(states.at(-1)?.status,"idle");
});

test("changing or clearing the link removes its preview immediately",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});const states:PaperLookupState[]=[];
  const controller=createPaperLinkLookup(async()=>preview,state=>states.push(state));t.after(()=>controller.dispose());
  controller.updateUrl(paperUrl);t.mock.timers.tick(600);await flush();assert.ok(states.at(-1)?.preview);
  controller.updateUrl(otherUrl);assert.equal(states.at(-1)?.preview,null);assert.equal(states.at(-1)?.status,"waiting");
  controller.updateUrl("");t.mock.timers.tick(1000);assert.equal(states.at(-1)?.status,"idle");assert.equal(states.at(-1)?.preview,null);
});

test("an older lookup cannot refill or overwrite the current link even when its request ignores abort",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});const first=deferred<PaperLookup>(),second=deferred<PaperLookup>();const signals:AbortSignal[]=[],states:PaperLookupState[]=[];
  const controller=createPaperLinkLookup((url,signal)=>{signals.push(signal);return url===paperUrl?first.promise:second.promise;},state=>states.push(state));t.after(()=>controller.dispose());
  controller.updateUrl(paperUrl);t.mock.timers.tick(600);
  controller.updateUrl(otherUrl);assert.equal(signals[0].aborted,true);t.mock.timers.tick(600);
  second.resolve({...preview,input_url:otherUrl,metadata:{...preview.metadata,title:"Current paper"}});await flush();
  first.resolve(preview);await flush();assert.equal(states.at(-1)?.preview?.metadata.title,"Current paper");
  controller.updateUrl("");assert.equal(states.at(-1)?.preview,null);
});

test("stale errors and disposed lookups cannot restore an error or preview",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});const request=deferred<PaperLookup>(),states:PaperLookupState[]=[];
  const controller=createPaperLinkLookup(()=>request.promise,state=>states.push(state));
  controller.updateUrl(paperUrl);t.mock.timers.tick(600);controller.updateUrl("");
  request.reject(new Error("Old lookup failed"));await flush();assert.equal(states.at(-1)?.error,"");assert.equal(states.at(-1)?.status,"idle");
  const finalRequest=deferred<PaperLookup>();const finalController=createPaperLinkLookup(()=>finalRequest.promise,state=>states.push(state));
  finalController.updateUrl(paperUrl);t.mock.timers.tick(600);finalController.dispose();const count=states.length;
  finalRequest.resolve(preview);await flush();assert.equal(states.length,count);controller.dispose();
});

test("failed lookup offers an immediate retry without requiring a changed link",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});const states:PaperLookupState[]=[];let count=0;
  const controller=createPaperLinkLookup(async()=>{if(++count===1)throw new Error("Provider unavailable");return preview;},state=>states.push(state));t.after(()=>controller.dispose());
  controller.updateUrl(paperUrl);t.mock.timers.tick(600);await flush();assert.equal(states.at(-1)?.status,"error");assert.equal(states.at(-1)?.error,"Provider unavailable");
  controller.retry();await flush();assert.equal(count,2);assert.equal(states.at(-1)?.status,"ready");
});

test("full-text submission binds the preview, preserves detected evidence and requires both confirmations",()=>{
  for(const [publicConfirmed,rightsConfirmed]of [[false,false],[true,false],[false,true]]){
    assert.throws(()=>paperLinkImportInput(preview,"full_text",{title:"Edited citation",authors:["A Researcher"],publication_year:2022},publicConfirmed,rightsConfirmed,now),/confirm/i);
  }
  const input=paperLinkImportInput(preview,"full_text",{title:"Edited citation",authors:["A Researcher"],publication_year:2022},true,true,now);
  assert.equal(input.lookup_id,"14b85ca1-4e4a-4e88-b979-a5213d03b583");assert.equal(input.kind,"url");assert.equal(input.source_url,"https://www.ebi.ac.uk/europepmc/webservices/rest/PMC8382644/fullTextXML");
  assert.equal(input.metadata?.title,"Edited citation");assert.equal(input.metadata?.pmcid,"PMC8382644");assert.deepEqual(input.metadata?.authors,["A Researcher"]);assert.equal(input.metadata?.publication_year,2022);
  assert.deepEqual(input.rights,{license_label:"CC BY 4.0",license_url:"https://creativecommons.org/licenses/by/4.0/",evidence_url:"https://europepmc.org/articles/PMC8382644",statement:"Article-specific license evidence",reuse_permitted:true});assert.equal(input.public_confirmed,true);assert.equal(preview.rights.reuse_permitted,false);
});

test("citation-only and unresolved-rights previews cannot claim a full-text import",()=>{
  for(const availability of ["citation_only","rights_review"] as const){
    const limited={...preview,availability};
    assert.throws(()=>paperLinkImportInput(limited,"full_text",{},true,true,now),/full text/i);
    const input=paperLinkImportInput(limited,"citation_only",{},false,false,now);
    assert.equal(input.kind,"identifier");assert.equal(input.lookup_id,preview.lookup_id);assert.equal(input.metadata?.doi,"10.1007/s12072-021-10200-y");assert.equal(input.source_url,undefined);assert.equal(input.public_confirmed,undefined);
    assert.deepEqual(input.rights,{license_label:"CC BY 4.0",license_url:"https://creativecommons.org/licenses/by/4.0/",evidence_url:"https://europepmc.org/articles/PMC8382644",statement:"Article-specific license evidence",reuse_permitted:false});
  }
});

test("expired lookup cannot submit citation-only or full-text imports",()=>{
  for(const mode of ["citation_only","full_text"] as const)assert.throws(()=>paperLinkImportInput(preview,mode,{},true,true,Date.parse("2026-10-31T15:00:00Z")),/refresh/i);
});
