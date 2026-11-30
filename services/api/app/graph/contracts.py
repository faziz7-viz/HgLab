from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StrictInt

class ProjectionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    assessment_id: UUID

class QueryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    assessment_id: UUID
    template: Literal['shared_resource','overlap','meta_membership']
    root_ids: list[UUID] = Field(max_length=2)
    max_nodes: StrictInt = Field(default=100, ge=1, le=100)
