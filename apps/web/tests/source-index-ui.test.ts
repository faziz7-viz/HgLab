import "./ui-loader.ts";
import assert from "node:assert/strict";
import test from "node:test";
import {createElement} from "react";
import {renderToStaticMarkup} from "react-dom/server";
const {SourceIndexStatus}=await import("../src/components/source-index-status.tsx");

test("source index labels distinguish queued synchronization, failures and verified historical index pins",()=>{
  const last_indexed_version_id="10000000-0000-4000-8000-000000000001";
  const show=(status:Parameters<typeof SourceIndexStatus>[0]["source"]["indexing_status"],last:string|null=last_indexed_version_id)=>
    renderToStaticMarkup(createElement(SourceIndexStatus,{source:{indexing_status:status,last_indexed_version_id:last}}));
  assert.match(show("sync_pending"),/Index synchronization pending/);
  assert.match(show("failed"),/Index preparation failed/);
  assert.match(show("indexed"),/Indexed/);
  assert.match(show("sync_pending"),new RegExp(`Last indexed version <code>${last_indexed_version_id}</code>`));
  assert.match(show("not_started",null),/Last indexed version not recorded/);
});
