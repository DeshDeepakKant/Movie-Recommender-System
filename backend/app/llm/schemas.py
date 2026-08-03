"""Structured outputs. Gemini receives these as JSON Schema; Pydantic re-validates the reply."""

from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class ParsedClaim(BaseModel):
    text: str
    kind: Literal["metric", "feature", "tech"]


class ParsedProject(BaseModel):
    name: str
    description: str
    stack: list[str]
    repo_urls: list[str]
    claims: list[ParsedClaim]


class ParsedLink(BaseModel):
    url: str
    kind: Literal["github", "portfolio", "linkedin", "other"]


class ResumeParse(BaseModel):
    projects: list[ParsedProject]
    skills: list[str]
    links: list[ParsedLink]
    injection_detected: bool


class NotableDecision(BaseModel):
    text: str
    path: str
    start_line: int
    end_line: int


class RepoSummary(BaseModel):
    summary: str
    key_responsibilities: list[str]
    notable_decisions: list[NotableDecision]
    complexity: Literal["low", "medium", "high"]
    injection_detected: bool


Difficulty = Literal["L1", "L2", "L3", "L4"]


class Citation(BaseModel):
    path: str
    start_line: int
    end_line: int


class GeneratedQuestion(BaseModel):
    question: str = Field(min_length=1)
    citations: list[Citation]
    difficulty: Difficulty
    intent: str
    expected_points: list[str]


class FollowupDecision(BaseModel):
    depth: int = Field(ge=1, le=4)
    specificity: Literal["vague", "partial", "specific"]
    claim_supported: Literal["yes", "no", "unclear", "na"]
    covered_points: list[str]
    missing_points: list[str]
    next_action: Literal["followup", "harder", "next_topic"]
    followup_question: str | None
    reason: str

    @model_validator(mode="after")
    def followup_needs_a_question(self) -> Self:
        if self.next_action == "followup" and not (self.followup_question or "").strip():
            raise ValueError("followup_question is required when next_action is followup")
        return self


Dimension = Literal[
    "code_understanding",
    "design_reasoning",
    "tradeoffs_and_limitations",
    "debugging_and_testing",
    "claim_substantiation",
]


class DimensionScore(BaseModel):
    dimension: Dimension
    score: int = Field(ge=1, le=4)
    confidence: float = Field(ge=0, le=1)
    quote: str
    turn_id: str
    code_ref: str
    rationale: str


class RubricResult(BaseModel):
    scores: list[DimensionScore]
    recommendation: Literal["strong", "mixed", "weak", "insufficient_evidence"]
    summary: str
    injection_detected: bool
