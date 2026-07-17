"""Background jobs. Each one leaves its row in a final state, whatever happens."""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select

from app.db.models import Repo, RepoJob, Resume
from app.llm.provider import LLMError
from app.runtime import Runtime
from app.services.repo_analyzer.clone import CloneError
from app.services.resume_parser import parse_resume as run_resume_parser

logger = logging.getLogger(__name__)
Context = dict[str, Any]
Analyzer = Callable[[Runtime, UUID], Awaitable[None]]


def describe_failure(exc: BaseException) -> str:
    """A message that is safe and useful to show the candidate."""
    if isinstance(exc, CloneError):
        return str(exc)
    if isinstance(exc, LLMError):
        return "The AI service did not give a usable answer. Try again in a few minutes."
    if isinstance(exc, TimeoutError):
        return "This took too long and was stopped."
    return "Something went wrong on our side. Try again."


async def parse_resume(ctx: Context, resume_id: str) -> None:
    runtime: Runtime = ctx["runtime"]
    async with runtime.session_factory() as session:
        resume = await session.get(Resume, UUID(resume_id))
        if resume is None or resume.status == "parsed":
            return
        resume.status = "parsing"
        await session.commit()
        try:
            await run_resume_parser(session, resume.id, runtime.llm, runtime.cipher)
        except Exception as exc:
            logger.exception("resume %s could not be parsed", resume_id)
            await session.rollback()
            resume = await session.get_one(Resume, UUID(resume_id))
            resume.status, resume.error = "failed", describe_failure(exc)
            await session.commit()


async def analyze_repo(ctx: Context, repo_id: str) -> None:
    runtime: Runtime = ctx["runtime"]
    analyze: Analyzer = ctx["analyze"]
    job_id: str = ctx["job_id"]

    async def update(status: str, error: str | None = None, **job_fields: Any) -> bool:
        async with runtime.session_factory() as session:
            repo = await session.get(Repo, UUID(repo_id))
            job = await session.scalar(select(RepoJob).where(RepoJob.arq_job_id == job_id))
            if repo is None or job is None:
                return False  # deleted or relinked while the job was waiting
            repo.status, repo.error, repo.stage = status, error, None
            job.status, job.error = status, error
            for field, value in job_fields.items():
                setattr(job, field, value)
            await session.commit()
            return True

    if not await update("running", started_at=datetime.now(UTC), attempts=ctx["job_try"]):
        return
    try:
        await analyze(runtime, UUID(repo_id))
    except BaseException as exc:  # includes cancellation, which is how arq enforces its timeout
        logger.exception("analysis of repo %s failed", repo_id)
        await update("failed", describe_failure(exc), finished_at=datetime.now(UTC))
        if not isinstance(exc, Exception):
            raise
    else:
        await update("done", finished_at=datetime.now(UTC))


async def delete_expired_resumes(ctx: Context) -> None:
    runtime: Runtime = ctx["runtime"]
    cutoff = datetime.now(UTC) - runtime.settings.resume_retention
    async with runtime.session_factory() as session:
        await session.execute(delete(Resume).where(Resume.created_at < cutoff))
        await session.commit()
