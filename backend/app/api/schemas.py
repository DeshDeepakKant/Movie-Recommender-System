"""Request and response bodies. The frontend's types are generated from these."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ConfigOut(BaseModel):
    demo_mode: bool  # true when the fake LLM is answering
    voice_enabled: bool


class CodeRef(ORMModel):
    path: str
    start_line: int
    end_line: int


class SignalOut(ORMModel):
    """A soft observation with its explanation. Signals never affect scores."""

    kind: str
    title: str
    explanation: str


# --- resumes, projects, repos


class ClaimOut(ORMModel):
    id: UUID
    text: str
    kind: Literal["metric", "feature", "tech"]
    status: Literal["supported", "unverified"]
    evidence: list[CodeRef] = []


class RepoOut(ORMModel):
    id: UUID
    project_id: UUID
    url: str
    commit_sha: str | None
    status: Literal["pending", "queued", "running", "done", "failed"]
    stage: str | None  # what a running analysis is doing, e.g. "Parsing code"
    error: str | None
    stats: dict[str, int | float | str]
    summary: str | None
    signals: list[SignalOut]


class ProjectOut(ORMModel):
    id: UUID
    name: str
    description: str
    stack: list[str]
    confirmed: bool
    claims: list[ClaimOut]
    repo: RepoOut | None


class ProjectCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    repo_url: str | None = Field(default=None, max_length=300)


class ProjectUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    stack: list[str] | None = Field(default=None, max_length=30)
    confirmed: bool | None = None


class RepoLinkIn(BaseModel):
    url: str = Field(max_length=300)


class ResumeOut(ORMModel):
    id: UUID
    filename: str
    status: Literal["uploaded", "parsing", "parsed", "failed"]
    error: str | None
    skills: list[str]
    created_at: datetime
