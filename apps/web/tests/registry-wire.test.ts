import assert from "node:assert/strict";
import test from "node:test";
import {readFileSync} from "node:fs";
import {validateRegistryView,validateSnapshotDetail,validateAssessment} from "../src/lib/registry-validation.ts";
import {proxyRegistry} from "../src/lib/registry-backend.ts";
import {createRegistry,type RegistryState} from "../src/lib/registry.ts";
// Exact service JSON from provider-free PostgreSQL tests, captured 2026-11-01.
// All quotations/identities are synthetic; the legacy view is a synthetic research-scope test.
const wire=(name:string)=>JSON.parse(readFileSync(new URL(`./fixtures/registry-wire/${name}.json`,import.meta.url),"utf8"));
const duplicate=wire("duplicate-reports"),historical=wire("historical-revision"),legacy=wire("legacy");
test("actual backend synthetic fixture, historical and legacy wire payloads satisfy the closed web contracts",()=>{
 for(const data of [duplicate,historical,legacy]){assert.deepEqual(validateRegistryView(data.view),data.view);if(data.snapshot_detail)assert.deepEqual(validateSnapshotDetail(data.snapshot_detail),data.snapshot_detail);}
 assert.deepEqual(validateAssessment(historical.historical_assessment),historical.historical_assessment);assert.deepEqual(validateSnapshotDetail(historical.historical_snapshot_detail),historical.historical_snapshot_detail);
 assert.equal(legacy.view.legacy_unassessed,true);assert.equal(legacy.view.original_assessment,null);assert.ok(legacy.view.snapshot_id);assert.equal(duplicate.view.snapshot_id,null);assert.equal(duplicate.view.original_assessment,null);
 assert.equal(historical.historical_assessment.summaries.find((s:any)=>s.unit==="identified_studies").value,1);assert.equal(historical.view.selected_assessment.summaries.find((s:any)=>s.unit==="identified_studies").value,2);
});
test("actual serialized fixture and legacy views cross the loopback proxy with separate source and registry pins",async()=>{
 for(const [path,data] of [["fixtures/duplicate-reports",duplicate],["fixtures/historical-revision",historical],[`drafts/${legacy.view.draft_id}`,legacy]] as const){const response=await proxyRegistry(path,"GET",undefined,async()=>Response.json(data.view));assert.equal(response.status,200);assert.deepEqual(await response.json(),data.view);}
 const response=await proxyRegistry(`snapshots/${historical.historical_snapshot_detail.snapshot.id}`,"GET",undefined,async()=>Response.json(historical.historical_snapshot_detail));assert.equal(response.status,200);
});
test("actual historical assessment retains its old counts and pinned records while current fixture curation advances",async()=>{
 let state:RegistryState|null=null;
 const old=historical.historical_assessment;
 const controller=createRegistry({fixture:"historical-revision",onChange:s=>state=s,request:async(path:string)=>path.includes("/assessments/")?old:path.includes("/snapshots/")?historical.historical_snapshot_detail:path.endsWith("validate-count")?{valid:false,checks:["invalid_count_statement"],expected_statements:old.summaries.filter((s:any)=>s.statement).map((s:any)=>s.statement)}:historical.view});
 const current=()=>state as RegistryState|null;
 await controller.load();await controller.selectAssessment(old.id);assert.equal(current()?.view?.selected_assessment?.id,old.id);await controller.inspectBasis();assert.equal(current()?.basis?.snapshot.id,old.evidence_registry_snapshot_id);assert.deepEqual(current()?.basis?.records,historical.historical_snapshot_detail.records);
 await controller.validate("three independent studies",[]);assert.equal(current()?.validation?.valid,false);assert.equal(current()?.validationInput?.text,"three independent studies");assert.equal(current()?.view?.selected_assessment?.id,old.id);assert.equal(current()?.view?.selected_assessment?.summaries.find(s=>s.unit==="identified_studies")?.value,1);assert.deepEqual(current()?.view?.records,historical.view.records);controller.dispose();
});
