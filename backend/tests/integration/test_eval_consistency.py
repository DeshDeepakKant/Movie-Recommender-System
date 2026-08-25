"""Grading a finished interview again, as the consistency eval does."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LLMCall, Score
from app.runtime import Runtime
from app.services.interview.checkpoints import open_checkpointer
from evals.runners import consistency, scenario


@pytest.fixture
async def checkpointer(runtime: Runtime) -> AsyncIterator[Any]:
    async with open_checkpointer(runtime.settings.database_url) as saver:
        yield saver


async def run(
    runtime: Runtime, checkpointer: Any, item: scenario.Scenario, where: Path
) -> scenario.Outcome:
    return await scenario.run(runtime, checkpointer, item, scenario.checkout(item, where))


async def test_regrading_writes_no_scores_and_bills_no_interview(
    runtime: Runtime, checkpointer: Any, session: AsyncSession, tmp_path: Path
) -> None:
    outcome = await run(
        runtime, checkpointer, scenario.load_all(["sample-strong"])[0], tmp_path / "repo"
    )
    scores_before = await session.scalar(select(func.count()).select_from(Score))
    billed_before = await session.scalar(
        select(func.count()).where(LLMCall.interview_id == outcome.interview_id)
    )

    spreads = await consistency.regrade(runtime, [outcome.interview_id], runs=3)

    assert [item.std_by_dimension for item in spreads] == [
        {"code_understanding": 0.0, "design_reasoning": 0.0}
    ]
    assert spreads[0].recommendations == ["mixed"] * 3
    assert await session.scalar(select(func.count()).select_from(Score)) == scores_before
    billed_after = await session.scalar(
        select(func.count()).where(LLMCall.interview_id == outcome.interview_id)
    )
    assert billed_after == billed_before
    unbilled = await session.scalar(
        select(func.count()).where(
            LLMCall.prompt_id == "rubric_score", LLMCall.interview_id.is_(None)
        )
    )
    assert unbilled == 3
