"""Cloud telemetry is a typed projection, not an arbitrary record dump."""
import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from app.observability import FAKE_SECRET, TraceRecorder
from test_observability import CapturingClient, settings


def dense_record():
    now = datetime.now(timezone.utc).isoformat()
    return {"id":str(uuid4()),"trace_id":str(uuid4()),"workspace_id":str(settings(True).workspace_id),
        "operation":"search","snapshot_id":str(uuid4()),"status":"succeeded","created_at":now,
        "configuration_hash":"a"*64,"chunk_count":46,"candidate_count":2,"rejected_count":0,
        "candidate_ids":[str(uuid4()),str(uuid4())],"candidate_ranks":[1,2],"error_code":None,
        "usage":{"input_tokens":12,"embedding_calls":1,"cache_hits":0,"estimated_embedding_usd":0.00000024,
                 "reserved_embedding_usd":0.00000024,"cost_status":"partial","uncertain":False,"read_units":1,"write_units":0},
        "question":FAKE_SECRET,"provider_error":{"private":[FAKE_SECRET]},
        "events":[{"id":str(uuid4()),"stage":"retrieve_dense","status":"succeeded","started_at":now,"ended_at":now,
                   "elapsed_ms":20,"counts":{"candidate_count":2,"private":FAKE_SECRET},"text":FAKE_SECRET}]}


def test_dense_trace_links_stages_and_typed_usage_without_content():
    client = CapturingClient()
    record = dense_record()
    assert TraceRecorder(settings(True),client).record_dense(record)=="submitted"
    created=[v for kind,v in client.calls if kind=="create"]
    assert len(created)==2
    assert created[0]["name"]=="m05_dense_search"
    assert created[1]["name"]=="retrieve_dense"
    assert created[1]["parent_run_id"]==created[0]["id"]
    assert created[1]["trace_id"]==created[0]["id"]
    assert created[1]["dotted_order"].startswith(created[0]["dotted_order"]+".")
    wire=json.dumps(client.calls,default=str)
    assert FAKE_SECRET not in wire and "provider_error" not in wire and "question" not in wire
    metadata=created[0]["extra"]["metadata"]
    assert metadata["model"]=="text-embedding-3-small" and metadata["dimensions"]==1536
    assert metadata["input_tokens"]==12 and metadata["candidate_ids"]==record["candidate_ids"]
    assert metadata["candidate_ranks"]==[1,2]
    assert all(call["inputs"]=={} for call in created)
    assert all(call["outputs"]=={} for kind,call in client.calls if kind=="update")


def test_dense_disabled_and_delivery_failures_are_safe(caplog):
    client=CapturingClient()
    assert TraceRecorder(settings(False),client).record_dense(dense_record())=="disabled"
    assert client.calls==[]
    for failure in ("create","update"):
        assert TraceRecorder(settings(True),CapturingClient(failure)).record_dense(dense_record())=="failed"
    assert FAKE_SECRET not in caplog.text


def test_dense_service_float_timings_and_stage_counts_survive_projection():
    item=dense_record()
    item['usage'].update(read_units=1.0,write_units=0.0)
    item['events'][0].update(elapsed_ms=12.345,counts={'inputs':1,'chunks':46,'actual':46,'private':FAKE_SECRET})
    client=CapturingClient()
    assert TraceRecorder(settings(True),client).record_dense(item)=='submitted'
    child=client.calls[1][1]['extra']['metadata']
    assert child['elapsed_ms']==12.345 and child['inputs']==1 and child['actual']==46
    assert FAKE_SECRET not in json.dumps(client.calls,default=str)


@pytest.mark.parametrize("field,value",[("configuration_hash",FAKE_SECRET),("status",FAKE_SECRET),("workspace_id",str(uuid4())),("candidate_ids",[FAKE_SECRET]),("candidate_ranks",[True,2]),("candidate_count",True)])
def test_dense_invalid_diagnostics_never_leave_process(field,value):
    item=dense_record(); item[field]=value
    client=CapturingClient()
    assert TraceRecorder(settings(True),client).record_dense(item)=="failed"
    assert client.calls==[]


def test_dense_unrecognized_stage_is_not_forwarded_and_raw_error_is_fixed():
    item=dense_record()
    item["events"].append({"id":str(uuid4()),"stage":FAKE_SECRET})
    item["status"]="failed";item["error_code"]=FAKE_SECRET
    client=CapturingClient()
    assert TraceRecorder(settings(True),client).record_dense(item)=="submitted"
    assert len(client.calls)==4
    assert client.calls[-1][1]["error"]=="DENSE_STAGE_INCOMPLETE"
    assert FAKE_SECRET not in json.dumps(client.calls,default=str)


def test_dense_real_sdk_wire_masks_nested_environment_and_keeps_safe_diagnostics(monkeypatch):
    import requests
    calls=[]
    def capture(self,method,url,**kwargs):
        calls.append((method,url,kwargs.get("data"),kwargs.get("json")))
        response=requests.Response();response.status_code=200;response._content=b"{}";response.url=url
        return response
    monkeypatch.setattr(requests.Session,"request",capture)
    monkeypatch.setenv("LANGCHAIN_METADATA",json.dumps({"private":FAKE_SECRET,"attempt":FAKE_SECRET,"stage":FAKE_SECRET,"candidate_ids":[FAKE_SECRET]}))
    tracer=TraceRecorder(settings(True))
    try:
        assert tracer.record_dense(dense_record())=="submitted"
    finally:
        tracer.close()
    wire=repr(calls)
    assert FAKE_SECRET not in wire
    assert "text-embedding-3-small" in wire and "candidate_ids" in wire
    assert [method for method,*_ in calls]==["POST","POST","PATCH","PATCH"]
