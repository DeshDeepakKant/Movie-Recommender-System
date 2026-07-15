"""Background jobs. Each one leaves its row in a final state, whatever happens."""

import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import delete

from app.db.models import Resume
from app.llm.provider import LLMError
from app.runtime import Runtime
from app.services.resume_parser import parse_resume as run_resume_parser

logger = logging.getLogger(__name__)
Context = dict[str, Any]


def describe_failure(exc: BaseException) -> str:
    """A message that is safe and useful to show the candidate."""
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


async def delete_expired_resumes(ctx: Context) -> None:
    runtime: Runtime = ctx["runtime"]
    cutoff = datetime.now(UTC) - runtime.settings.resume_retention
    async with runtime.session_factory() as session:
        await session.execute(delete(Resume).where(Resume.created_at < cutoff))
        await session.commit()
