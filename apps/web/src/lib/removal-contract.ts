export const REMOVAL_STORES=["database","artifacts","vectors","graph"] as const;
const STORE_STATUS=["pending","verified","failed","retained_shared"] as const;
const JOB_STATUS=["pending","running","failed","complete","retained_shared"] as const;
const UUID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export type RemovalRequest={confirm_document_id:string;expected_version_id:string|null};
export type RemovalJob={
 schema_version:"m16-removal-v1";id:string;document_id:string;version_id:string|null;
 withdrawn:true;status:typeof JOB_STATUS[number];attempt:number;retryable:boolean;
 stores:Record<typeof REMOVAL_STORES[number],typeof STORE_STATUS[number]>;
 retention:"local_audit_and_external_copies";
};
export const REMOVAL_ERRORS={
 INVALID_REQUEST:{status:422,message:"Load the current source and confirm its exact document and version."},
 INVALID_ORIGIN:{status:403,message:"Use the local Library to manage source removal."},
 NOT_FOUND:{status:404,message:"The source or removal job is unavailable."},
 REMOVAL_CONFLICT:{status:409,message:"The current version changed. Open the source again to review it before confirming."},
 IDEMPOTENCY_CONFLICT:{status:409,message:"The saved removal key belongs to a different confirmation. Open the source again and confirm its current version to start a new removal request."},
 RETRY_NOT_ALLOWED:{status:409,message:"Cleanup retry is unavailable. Refresh the saved job to check its current status."},
 DATABASE_UNAVAILABLE:{status:503,message:"The local source store is unavailable. Check the saved removal status when it returns."},
 WORKER_FAILED:{status:503,message:"The local API could not confirm the removal. Check its saved status."},
 BACKEND_UNAVAILABLE:{status:502,message:"The local API did not confirm the removal. Keep the saved confirmation for recovery."},
} as const;
export type RemovalErrorCode=keyof typeof REMOVAL_ERRORS;

export function validRemovalId(value:unknown):value is string{
 return typeof value==="string"&&UUID.test(value);
}
function fail():never{throw Error("The source removal response could not be verified.");}
function closed(value:unknown,keys:readonly string[]):Record<string,unknown>{
 if(!value||typeof value!=="object"||Array.isArray(value))fail();
 const record=value as Record<string,unknown>;
 if(Object.keys(record).length!==keys.length||keys.some(key=>!Object.hasOwn(record,key)))fail();
 return record;
}
function choice<T extends string>(value:unknown,options:readonly T[]):T{
 if(typeof value!=="string"||!options.includes(value as T))fail();
 return value as T;
}
export function validateRemovalRequest(value:unknown,documentId?:string):RemovalRequest{
 const {confirm_document_id,expected_version_id}=closed(value,["confirm_document_id","expected_version_id"]);
 if(!validRemovalId(confirm_document_id)||documentId!==undefined&&confirm_document_id!==documentId||expected_version_id!==null&&!validRemovalId(expected_version_id))fail();
 return {confirm_document_id,expected_version_id};
}
export function validateRemovalJob(value:unknown,expected:{jobId?:string;request?:RemovalRequest}={}):RemovalJob{
 const x=closed(value,["schema_version","id","document_id","version_id","withdrawn","status","attempt","retryable","stores","retention"]);
 if(x.schema_version!=="m16-removal-v1"||!validRemovalId(x.id)||!validRemovalId(x.document_id)||x.version_id!==null&&!validRemovalId(x.version_id)||x.withdrawn!==true||x.retention!=="local_audit_and_external_copies")fail();
 if(typeof x.attempt!=="number"||!Number.isSafeInteger(x.attempt)||x.attempt<0||typeof x.retryable!=="boolean")fail();
 if(expected.jobId!==undefined&&x.id!==expected.jobId||expected.request&&(x.document_id!==expected.request.confirm_document_id||x.version_id!==expected.request.expected_version_id))fail();
 const status=choice(x.status,JOB_STATUS),stores=closed(x.stores,REMOVAL_STORES);
 const checkedStores={database:choice(stores.database,STORE_STATUS),artifacts:choice(stores.artifacts,STORE_STATUS),vectors:choice(stores.vectors,STORE_STATUS),graph:choice(stores.graph,STORE_STATUS)};
 const states=Object.values(checkedStores);
 if(x.retryable!==(status==="failed")||status==="complete"&&states.some(state=>state!=="verified"))fail();
 if(status==="retained_shared"&&(!states.includes("retained_shared")||states.some(state=>state!=="verified"&&state!=="retained_shared")))fail();
 return {schema_version:x.schema_version,id:x.id,document_id:x.document_id,version_id:x.version_id,withdrawn:true,status,attempt:x.attempt,retryable:x.retryable,stores:checkedStores,retention:x.retention};
}
export function validateRemovalError(value:unknown,status:number){
 const x=closed(value,["code","message","request_id","retryable"]);
 if(typeof x.code!=="string"||!Object.hasOwn(REMOVAL_ERRORS,x.code)||typeof x.message!=="string"||!validRemovalId(x.request_id)||typeof x.retryable!=="boolean")fail();
 const code=x.code as RemovalErrorCode,configured=REMOVAL_ERRORS[code];
 if(configured.status!==status)fail();
 return {code,message:configured.message,request_id:x.request_id,retryable:x.retryable};
}
