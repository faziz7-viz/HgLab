"""The one-shot illustrative check must reject false grounding and repeat costs."""
import importlib.util
import json
from pathlib import Path

import httpx
import pytest


def helper():
    path = Path(__file__).resolve().parents[3] / "scripts" / "m00_smoke.py"
    assert path.exists(), "The bounded M00 runner is not implemented yet."
    spec = importlib.util.spec_from_file_location("m00_smoke_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("case,answer", [
    ("A", {"status": "supported_within_scope", "answer": "The source names gene DEMO-GENE.", "source_ids": ["ILLUSTRATIVE-SOURCE-A"]}),
    ("B", {"status": "insufficient", "answer": "The supplied source does not establish an independent participant count. It provides no participant count or overlap assessment.", "source_ids": []}),
])
def test_grounded_extraction_and_explicit_missing_count_pass(case, answer):
    assert all(helper().validate_answer(case, answer).values())


def test_actual_missing_count_answer_accepts_negative_any_determiner():
    # Actual M00 B response: "any" strengthens the negative, adds no count.
    value = {"status": "insufficient",
             "answer": "The entry does not establish any independent participant count.",
             "source_ids": ["ILLUSTRATIVE-SOURCE-A"]}
    assert all(helper().validate_answer("B", value).values())


@pytest.mark.parametrize("case,answer", [
    ("A", {"status": "supported_within_scope", "answer": "DEMO-GENE and BRCA1", "source_ids": ["ILLUSTRATIVE-SOURCE-A"]}),
    ("A", {"status": "supported_within_scope", "answer": "DEMO-GENE causes liver disease.", "source_ids": ["ILLUSTRATIVE-SOURCE-A"]}),
    ("A", {"status": "supported_within_scope", "answer": "DEMO-GENE", "source_ids": []}),
    ("B", {"status": "insufficient", "answer": "There are 0 independent participants.", "source_ids": []}),
    ("B", {"status": "insufficient", "answer": "The source does not establish a count, but the participants are independent.", "source_ids": []}),
    ("B", {"status": "insufficient", "answer": "The source does not establish a count. It has ten independent participants.", "source_ids": []}),
    ("B", {"status": "insufficient", "answer": "Unknown.", "source_ids": []}),
    ("B", {"status": "insufficient", "answer": "The source does not establish the participant count.", "source_ids": ["REAL-STUDY"]}),
    ("B", {"status": "insufficient", "answer": "The source does not establish the participant count.", "source_ids": [], "extra": True}),
])
def test_unsupported_claim_or_bad_structure_cannot_pass(case, answer):
    assert not all(helper().validate_answer(case, answer).values())


def test_reservation_is_durable_and_blocks_uncertain_repeat(tmp_path):
    module = helper()
    path = tmp_path / "reservation.json"
    module.reserve_once(path, {"state": "uncertain", "reserved_usd": 0.00495})
    assert json.loads(path.read_text())["reserved_usd"] == 0.00495
    with pytest.raises(module.SmokeError, match="M00_ALREADY_RESERVED"):
        module.reserve_once(path, {"state": "uncertain"})
    assert json.loads(path.read_text())["reserved_usd"] == 0.00495


def test_http_failure_is_sanitized_and_not_retried():
    module = helper()
    requests = []
    def handler(request):
        requests.append(request)
        return httpx.Response(429, text="private provider body that must never escape")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(module.SmokeError, match="PROVIDER_HTTP_429") as caught:
            module.request_case(client, "A", "fake-local-key")
    assert "private" not in str(caught.value)
    assert len(requests) == 1


def test_model_substitution_and_unbounded_usage_are_rejected():
    module = helper()
    body = {"status": "completed", "model": "different-model", "output": [],
            "usage": {"input_tokens": 10, "output_tokens": 1, "total_tokens": 11}}
    with pytest.raises(module.SmokeError, match="MODEL_OR_RESPONSE_INVALID"):
        module.parse_response("A", body)
    body["model"] = "gpt-5.4-mini-2026-03-17"
    body["usage"]["output_tokens"] = 301
    with pytest.raises(module.SmokeError):
        module.parse_response("A", body)


def test_oversized_response_is_rejected_before_json_parsing():
    module = helper()
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"x" * 65537))) as client:
        with pytest.raises(module.SmokeError, match="RESPONSE_TOO_LARGE"):
            module.request_case(client, "A", "fake-local-key")
