"""Exercise the running M01 slice. Use --require-live-traces for the cloud gate."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "api"))
MARKER = "M01_FAKE_SECRET_DO_NOT_SEND"


def exchange(base, path, body=None):
    headers = {"Content-Type":"application/json"}
    if body is not None:
        # Exercise the browser's origin check, including Next.js URL normalization.
        headers["Origin"] = base
    request = Request(base + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=12) as response:
            status, text = response.status, response.read().decode()
    except HTTPError as response:
        status, text = response.code, response.read().decode()
    assert MARKER not in text, "Fake-secret marker leaked in response"
    return status, json.loads(text)


def verify_cloud(rows):
    from app.config import Settings
    from app.observability import TraceRecorder
    settings = Settings()
    if not settings.langsmith_enabled:
        return {"status":"not_run", "reason":"LangSmith is disabled; configure credentials locally."}
    recorder = TraceRecorder(settings)
    try:
        verified = []
        for row in rows:
            assert row["trace_delivery_status"] == "submitted", "Cloud trace was not submitted"
            cloud = None
            for attempt in range(3):
                try:
                    cloud = recorder.client.read_run(row["trace_id"])
                    if cloud.end_time is not None:
                        break
                except Exception:
                    cloud = None
                if attempt < 2:
                    time.sleep(1)
            assert cloud is not None and cloud.end_time is not None, "Completed cloud trace unavailable"
            assert str(cloud.id) == row["trace_id"] and str(cloud.trace_id) == row["trace_id"]
            assert cloud.parent_run_id is None
            assert not cloud.inputs and not cloud.outputs
            assert cloud.error == row["code"]
            assert (cloud.extra or {}).get("metadata", {}).get("request_id") == row["request_id"]
            assert MARKER not in cloud.model_dump_json()
            verified.append({"trace_id":row["trace_id"], "request_id":row["request_id"], "status":row["status"], "completed":True})
        return {"status":"passed", "verified_root_traces":verified}
    finally:
        recorder.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:3000")
    parser.add_argument("--require-live-traces", action="store_true")
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if url.scheme != "http" or url.hostname not in {"localhost","127.0.0.1","::1"} or url.username or url.password or url.query or url.fragment or url.path not in {"","/"}:
        raise ValueError("Smoke checks require a loopback URL")
    base = args.base_url.rstrip("/")
    assert exchange(base,"/api/health")[0] == 200
    status, ready = exchange(base,"/api/ready")
    assert status == 200 and ready["database"] == "available"
    rows = []
    for mode, expected_code, expected_status in [("success",201,"succeeded"),("failure",500,"failed")]:
        status, row = exchange(base,"/api/diagnostics", {"mode":mode})
        assert status == expected_code and row["status"] == expected_status
        UUID(row["request_id"]); UUID(row["trace_id"])
        status, saved = exchange(base, "/api/diagnostics/" + row["request_id"])
        assert status == 200 and saved == row, "Saved record differs from original response"
        rows.append(row)
    status, _ = exchange(base, "/api/diagnostics", {"mode":"success", "api_key":MARKER})
    assert status == 400
    report = {"checked_at":datetime.now(timezone.utc).isoformat(), "base_url":base, "local_checks":"passed", "records":rows, "live_traces":{"status":"not_requested"}}
    exit_code = 0
    if args.require_live_traces:
        try:
            report["live_traces"] = verify_cloud(rows)
        except Exception:
            report["live_traces"] = {"status":"failed", "reason":"Cloud trace read-back did not pass; provider details suppressed."}
        if report["live_traces"]["status"] != "passed":
            exit_code = 2
    path = ROOT / ".local" / "m01-smoke.json"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, ValueError, OSError, KeyError):
        print("M01 smoke check failed. Check local services and configuration; raw response/configuration values suppressed.", file=sys.stderr)
        raise SystemExit(1) from None
