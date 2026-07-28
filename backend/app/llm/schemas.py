"""Structured outputs. Gemini receives these as JSON Schema; Pydantic re-validates the reply."""

from typing import Literal

from pydantic import BaseModel, Field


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
