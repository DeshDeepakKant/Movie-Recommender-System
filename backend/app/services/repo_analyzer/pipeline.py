"""Repo analysis. Each stage is added by its own step of docs/PLAN.md."""

from uuid import UUID

from app.runtime import Runtime


async def analyze(runtime: Runtime, repo_id: UUID) -> None:
    """Nothing to do yet: cloning comes next."""
