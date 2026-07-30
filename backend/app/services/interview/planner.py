"""Topic planning. Pure and deterministic: the same inputs always give the same plan."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from textwrap import shorten
from typing import Literal, TypedDict

SECONDS_PER_TOPIC = 300
MIN_TOPICS = 2
MAX_TOPICS = 8
MAX_TITLE = 80
MIN_AUTHORED_SHARE = 0.5


class Topic(TypedDict):
    """Stored as JSON in the interview and in the graph's checkpoints."""

    id: str
    project_id: str
    repo_id: str
    title: str
    kind: Literal["claim", "hotspot", "stack_gap"]
    claim: str | None
    chunk_ids: list[str]  # where to start looking; more is retrieved by searching


@dataclass(frozen=True)
class ClaimInput:
    text: str
    supported: bool
    chunk_ids: list[str]  # evidence, limited to chunks the candidate wrote


@dataclass(frozen=True)
class HotspotInput:
    name: str
    path: str
    chunk_id: str


@dataclass(frozen=True)
class ProjectInput:
    project_id: str
    repo_id: str
    name: str
    claims: Sequence[ClaimInput] = field(default_factory=list)
    hotspots: Sequence[HotspotInput] = field(default_factory=list)  # best first
    missing_stack: Sequence[str] = field(default_factory=list)  # listed, but not found in the code


def topic_count(time_limit_s: int) -> int:
    return max(MIN_TOPICS, min(MAX_TOPICS, time_limit_s // SECONDS_PER_TOPIC))


def plan_topics(projects: Sequence[ProjectInput], time_limit_s: int) -> list[Topic]:
    """Take topics from each project in turn, so that every project gets covered."""
    per_project = [_project_topics(project) for project in projects]
    in_turn = [topic for row in zip_longest(*per_project) for topic in row if topic is not None]
    chosen = in_turn[: topic_count(time_limit_s)]
    for number, topic in enumerate(chosen, start=1):
        topic["id"] = f"t{number}"
    return chosen


def _project_topics(project: ProjectInput) -> list[Topic]:
    """Alternate real code with resume claims; end with technologies the code does not show."""

    def topic(
        title: str,
        kind: Literal["claim", "hotspot", "stack_gap"],
        chunk_ids: list[str],
        claim: str | None = None,
    ) -> Topic:
        return Topic(
            id="",
            project_id=project.project_id,
            repo_id=project.repo_id,
            title=f"{project.name}: {title}",
            kind=kind,
            claim=claim,
            chunk_ids=chunk_ids,
        )

    supported = [claim for claim in project.claims if claim.supported and claim.chunk_ids]
    unverified = [claim for claim in project.claims if claim not in supported]
    # A hotspot that already backs a claim would be asked about twice
    used = {chunk_id for claim in supported for chunk_id in claim.chunk_ids}
    code = [
        topic(f"{hotspot.name} ({hotspot.path})", "hotspot", [hotspot.chunk_id])
        for hotspot in project.hotspots
        if hotspot.chunk_id not in used
    ]
    claims = [
        topic(shorten(claim.text, MAX_TITLE, placeholder="…"), "claim", claim.chunk_ids, claim.text)
        for claim in [*supported, *unverified]
    ]
    gaps = [
        topic(f"how {name} is used", "stack_gap", [], f"The resume lists {name} for this project")
        for name in project.missing_stack
    ]
    mixed = [item for pair in zip_longest(code, claims) for item in pair if item is not None]
    return mixed + gaps
