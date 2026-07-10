"""Structured outputs. Gemini receives these as JSON Schema; Pydantic re-validates the reply."""

from typing import Literal

from pydantic import BaseModel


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
