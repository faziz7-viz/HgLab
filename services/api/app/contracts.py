from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator

Delivery = Literal["disabled", "pending", "submitted", "failed"]


class DiagnosticInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["success", "failure"]


class DiagnosticRecord(BaseModel):
    request_id: UUID
    trace_id: UUID
    status: Literal["succeeded", "failed"]
    trace_delivery_status: Delivery
    created_at: datetime
    code: str | None = None
    message: str
    retryable: bool = False

    @field_validator("created_at")
    @classmethod
    def normalize_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("A timezone-aware timestamp is required")
        return value.astimezone(timezone.utc)
