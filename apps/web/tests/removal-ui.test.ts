import "./ui-loader.ts";
import assert from "node:assert/strict";
import test from "node:test";
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";

const ui=await import("../src/components/removal.tsx");
const doc="10000000-0000-4000-8000-000000000001",version="10000000-0000-4000-8000-000000000002",key="10000000-0000-4000-8000-000000000003",jobId="10000000-0000-4000-8000-000000000004";
const target={document_id:doc,version_id:version,title:"Synthetic source for removal UI contract"};
const render=(component:any,props:any)=>renderToStaticMarkup(createElement(component,props));

test("confirmation names the current version and presents Cancel before permanent removal",()=>{
 const props={target,opener:null,busy:false,onCancel(){},onConfirm(){}};
 const html=render(ui.RemoveSourceDialog,props);
 assert.match(html,/aria-labelledby=/);
 assert.match(html,/Synthetic source for removal UI contract/);
 assert.ok(html.includes(doc)&&html.includes(version));
 assert.match(html,/withdraws .* permanently/i);
 assert.ok(html.indexOf(">Cancel<")<html.indexOf(">Remove source permanently<"));
 assert.match(html,/<button[^>]*autofocus=""[^>]*>Cancel/);
 const busy=render(ui.RemoveSourceDialog,{...props,busy:true});
 assert.match(busy,/role="status"/);
 assert.match(busy,/<button[^>]*disabled=""[^>]*>Removing source/);
 assert.match(render(ui.RemoveSourceDialog,{...props,target:{...target,version_id:null}}),/No published version/);
});

test("the removal panel distinguishes withdrawal from queued, failed, shared and verified cleanup",()=>{
 const props={state:{entries:[],busy:null,error:""},panelRef:null,onRefresh(){},onRetry(){},onRecover(){}};
 const stores={database:"verified",artifacts:"pending",vectors:"pending",graph:"verified"};
 const job={schema_version:"m16-removal-v1",id:jobId,document_id:doc,version_id:version,withdrawn:true,status:"pending",attempt:0,retryable:false,stores,retention:"local_audit_and_external_copies"};
 const entry={document_id:doc,version_id:version,key,job_id:jobId,job};
 const status=(entry:unknown)=>render(ui.RemovalJobs,{...props,state:{...props.state,entries:[entry]}});
 const queued=status(entry);
 assert.match(queued,/Source withdrawn/);
 assert.match(queued,/Cleanup queued/);
 assert.doesNotMatch(queued,/Managed cleanup verified|Retry cleanup/);
 const failed=status({...entry,job:{...job,status:"failed",retryable:true,stores:{...stores,vectors:"failed"}}});
 assert.match(failed,/Cleanup needs attention/);
 assert.match(failed,/Retry cleanup/);
 assert.match(status({...entry,job:{...job,status:"retained_shared",stores:{database:"verified",artifacts:"retained_shared",vectors:"verified",graph:"verified"}}}),/Potentially shared files retained/);
 assert.match(status({...entry,job:{...job,status:"complete",stores:{database:"verified",artifacts:"verified",vectors:"verified",graph:"verified"}}}),/Managed cleanup verified/);
 const pending=status({...entry,job_id:null,job:null});
 assert.match(pending,/Withdrawal unconfirmed/);
 assert.match(pending,/Recover saved confirmation/);
 assert.ok(pending.includes(version));
 assert.match(status({...entry,version_id:null,job_id:null,job:null}),/No published version/);
 assert.doesNotMatch(pending,/Source withdrawn/);
});
