import {finalRun,id,input,other,run} from './run-fixtures.ts';
// Synthetic wire fixtures. They prove browser contract behavior, without provider calls.
const targetId='ENSG00000100001',phenotypeId='EFO_0000001';
export const scope={target_label:'Test gene',phenotype_label:'Test phenotype',selected_target_id:targetId,selected_phenotype_id:phenotypeId};
export const enrichedInput={...input,include_open_targets:true,profile_id:'papers-opentargets-m15-v1',external_scope:scope};
const sha='a'.repeat(64);
const field=(field:string)=>({field,pointer:'/result/structuredContent/synthetic',exchange_index:1,raw_sha256:sha,value_sha256:sha});
const entity=(id:string,label:string)=>({id,label,provenance:[field('id'),field('label')]});
export const target=entity(targetId,scope.target_label),phenotype=entity(phenotypeId,scope.phenotype_label);
export const record={id:'test-record',datasource_id:'test-source',datatype_id:'test-type',score:0.42,target_id:targetId,phenotype_id:phenotypeId,literature:['123'],provenance:['id','datasourceId','datatypeId','score','target.id','disease.id','literature'].map(key=>({...field(key),pointer:'/result/structuredContent/data/target/evidences/rows/0/'+key.replace('.','/')})),publications:[{identifier:'123',status:'matched',document_id:other,metadata_revision_id:id,study_ids:[]}]};
export const partial={schema_version:'m15-external-v1',id:other,run_id:id,workspace_id:other,source:'Open Targets',request:scope,target:{...target,selection:'explicit_operator'},phenotype:{...phenotype,selection:'explicit_operator'},candidates:{targets:[target],diseases:[phenotype]},status:'partial',complete:false,error_code:'TIMEOUT',retrieved_at:'2026-11-03T23:00:00+11:00',release:null,release_provenance:null,contract_sha256:sha,raw_sha256:[sha],payload_sha256:sha,pages:1,reported_total:5,returned:2,excluded_by_filters:1,records:[record],cost_status:'unknown'};
export const unavailable={...partial,status:'unavailable',target:null,phenotype:null,candidates:{targets:[],diseases:[]},retrieved_at:null,raw_sha256:[],pages:0,reported_total:null,returned:0,excluded_by_filters:0,records:[]};
export const ambiguous={...unavailable,request:{target_label:scope.target_label,phenotype_label:scope.phenotype_label,selected_target_id:null,selected_phenotype_id:null},status:'needs_review',error_code:'AMBIGUOUS_MAPPING',retrieved_at:partial.retrieved_at,raw_sha256:[sha],candidates:{targets:[target,{...target,id:'ENSG00000100002'}],diseases:[phenotype]}};
export const enrichedRun=(context:unknown,base:typeof finalRun|typeof run=finalRun)=>({...base,profile_id:enrichedInput.profile_id,progress:{...base.progress,stage_count:18},external_context:context});


// Populate every record and each publication slot within the pinned per-record study allowance.
export function largeExternalContext(){
 const uuid=(i:number)=>`10000000-0000-4000-8000-${i.toString(16).padStart(12,'0')}`;
 const literature=Array.from({length:20},(_,i)=>String(i+1));
 const publications=literature.map((identifier,i)=>({...record.publications[0],identifier,document_id:uuid(i+1),metadata_revision_id:uuid(i+21),study_ids:Array.from({length:10},(_,j)=>uuid(41+i*10+j))}));
 const records=Array.from({length:20},(_,i)=>({...record,id:`record-${i}`,literature,publications,provenance:record.provenance.map(c=>({...c,pointer:c.pointer.replace('/0/',`/${i%10}/`),exchange_index:1+Math.floor(i/10)}))}));
 return {...partial,status:'complete',complete:true,error_code:null,raw_sha256:[sha,sha],pages:2,reported_total:20,returned:20,excluded_by_filters:0,records};
}
