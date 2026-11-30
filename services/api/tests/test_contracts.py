from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.contracts import DiagnosticRecord


def payload(created_at):
    return dict(request_id=uuid4(), trace_id=uuid4(), status="succeeded", trace_delivery_status="disabled", created_at=created_at, message="Request saved.")


def test_database_local_offset_normalizes_to_same_utc_wire_format():
    row = DiagnosticRecord(**payload(datetime(2026, 10, 30, 22, 0, tzinfo=timezone(timedelta(hours=-4)))))
    assert row.model_dump(mode="json")["created_at"] == "2026-10-31T02:00:00Z"


def test_unknown_timezone_is_rejected_instead_of_assumed():
    with pytest.raises(ValidationError):
        DiagnosticRecord(**payload(datetime(2026, 10, 30, 22, 0)))
