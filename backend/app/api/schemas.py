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


# --- interviews and reports


class InterviewCreateIn(BaseModel):
    project_ids: list[UUID] = Field(min_length=1, max_length=5)
    mode: Literal["interview", "practice"] = "interview"
    time_limit_s: int = Field(default=1800, ge=300, le=3600)


class TurnOut(ORMModel):
    id: UUID
    idx: int
    role: Literal["interviewer", "candidate"]
    text: str
    topic: str | None
    difficulty: Literal["L1", "L2", "L3", "L4"] | None
    citations: list[CodeRef]
    spoken: bool  # transcribed from speech, then checked and sent by the candidate
    stt_confidence: float | None


class InterviewOut(ORMModel):
    id: UUID
    mode: Literal["interview", "practice"]
    status: Literal["created", "active", "scoring", "done", "failed"]
    error: str | None
    time_limit_s: int
    time_left_s: int
    project_names: list[str]
    topics_covered: int
    topics_total: int
    started_at: datetime | None
    ended_at: datetime | None
    created_at: datetime


class InterviewDetailOut(InterviewOut):
    turns: list[TurnOut]


class HumanScoreOut(ORMModel):
    score: int
    rationale: str
    grader_email: str


class ScoreOut(ORMModel):
    id: UUID
    dimension: Literal[
        "code_understanding",
        "design_reasoning",
        "tradeoffs_and_limitations",
        "debugging_and_testing",
        "claim_substantiation",
    ]
    score: int
    confidence: float
    quote: str
    turn_id: UUID | None
    code_ref: str | None  # "path:start-end"
    rationale: str
    flagged: bool  # the quote or code reference could not be verified
    human: HumanScoreOut | None  # reviewers only


class ReportOut(BaseModel):
    """Reviewer-only fields are null for the candidate, except their own practice results.

    `scores` leaves out any dimension the interview did not cover.
    """

    id: UUID
    interview_id: UUID
    mode: Literal["interview", "practice"]
    summary: str
    scores: list[ScoreOut]
    recommendation: Literal["strong", "mixed", "weak", "insufficient_evidence"] | None
    signals: list[SignalOut] | None
    decision: Literal["advance", "hold", "reject"] | None
    decided_by: str | None
    stt_used: bool  # some answers were transcribed from speech
    models: dict[str, str] | None
    prompt_versions: dict[str, int] | None


class ScoreOverrideIn(BaseModel):
    score: int = Field(ge=1, le=4)
    rationale: str = Field(min_length=3, max_length=2000)


class DecisionIn(BaseModel):
    decision: Literal["advance", "hold", "reject"]


class ReviewerInterviewOut(BaseModel):
    id: UUID
    candidate_email: str
    mode: Literal["interview", "practice"]
    status: Literal["created", "active", "scoring", "done", "failed"]
    project_names: list[str]
    recommendation: Literal["strong", "mixed", "weak", "insufficient_evidence"] | None
    decision: Literal["advance", "hold", "reject"] | None
    created_at: datetime


# --- voice


class TranscriptOut(BaseModel):
    text: str
    confidence: float | None  # None when the provider does not report one


class SynthesizeIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


# --- WebSocket /interviews/{id}/ws


class AuthMessage(BaseModel):
    type: Literal["auth"]
    token: str


class AnswerMessage(BaseModel):
    type: Literal["answer"]
    turn_id: UUID  # the question being answered; a late duplicate is ignored
    text: str = Field(min_length=1, max_length=8000)
    stt_confidence: float | None = None
    spoken: bool = False


class EndMessage(BaseModel):
    type: Literal["end"]


class QuestionMessage(BaseModel):
    type: Literal["question"] = "question"
    turn_id: UUID
    text: str
    citations: list[CodeRef]
    topic: str
    difficulty: Literal["L1", "L2", "L3", "L4"]


class StatusMessage(BaseModel):
    type: Literal["status"] = "status"
    time_left_s: int
    topics_covered: int
    topics_total: int


class FeedbackMessage(BaseModel):
    """Practice mode only."""

    type: Literal["feedback"] = "feedback"
    turn_id: UUID
    covered_points: list[str]
    missing_points: list[str]


class EndedMessage(BaseModel):
    type: Literal["ended"] = "ended"
    report_url: str


class ErrorMessage(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str
