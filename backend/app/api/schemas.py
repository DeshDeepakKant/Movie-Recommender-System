"""Request and response bodies. The frontend's types are generated from these."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ResumeOut(ORMModel):
    id: UUID
    filename: str
    status: Literal["uploaded", "parsing", "parsed", "failed"]
    error: str | None
    skills: list[str]
    created_at: datetime
