import assert from "node:assert/strict";
import test from "node:test";
import {id,record} from "./registry-fixtures.ts";
const lib=await import("../src/lib/registry-form.ts").catch(()=>({})) as Record<string,any>;
test("plain identity form keeps missing values null and reported source strings without inferred totals",()=>{
 assert.equal(typeof lib.buildRecordData,"function");assert.deepEqual(lib.buildRecordData("study",{label:"Study",identity_basis:"Exact source",design:"",potential_duplicate_ids:""}),{label:"Study",design:null,identity_basis:"Exact source",potential_duplicate_ids:[]});
 const data=lib.buildRecordData("analysis",{study_id:id,label:"Endpoint",gene_ids:"ENSG1,ENSG2",variant_ids:"",mapping_status:"unmapped",phenotype_original:"Trait",sample_enabled:"yes",sample_cases:"12",sample_controls:"15",sample_source_assertion_id:id});assert.deepEqual(data.reported_sample,{cases:"12",controls:"15",total:null,analyzed_subset:null,stage:null,source_assertion_id:id});assert.equal(data.effect,null);assert.equal(data.phenotype_normalized_id,null);
});
test("editing forms preserve reported measures and source IDs without accepting server-owned state",()=>{
 assert.equal(typeof lib.recordFormValues,"function");const values=lib.recordFormValues(record);assert.equal(values.label,record.data.label);assert.equal(values.status,undefined);assert.equal(values.reviewer_id,undefined);assert.deepEqual(lib.buildRecordData("study",values),record.data);
});
