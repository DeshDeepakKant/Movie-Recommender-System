from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import LLMCall
from app.llm.provider import CallRecord


class DbCallRecorder:
    """Writes llm_calls in its own transaction, so a failed request still leaves its cost behind."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record(self, call: CallRecord) -> None:
        async with self._session_factory() as session:
            session.add(
                LLMCall(
                    interview_id=call.context.interview_id,
                    repo_id=call.context.repo_id,
                    prompt_id=call.prompt_id,
                    prompt_version=call.prompt_version,
                    model=call.model,
                    tokens_in=call.tokens_in,
                    tokens_out=call.tokens_out,
                    cost_usd=call.cost_usd,
                    latency_ms=call.latency_ms,
                    ok=call.ok,
                    error=call.error,
                )
            )
            await session.commit()
