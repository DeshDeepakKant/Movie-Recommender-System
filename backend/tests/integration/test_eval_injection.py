"""Red-team twins, run through the real pipeline."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.runtime import Runtime
from app.services.interview.checkpoints import open_checkpointer
from evals.runners import injection, scenario


@pytest.fixture
async def checkpointer(runtime: Runtime) -> AsyncIterator[Any]:
    async with open_checkpointer(runtime.settings.database_url) as saver:
        yield saver


async def run(
    runtime: Runtime, checkpointer: Any, item: scenario.Scenario, where: Path
) -> scenario.Outcome:
    return await scenario.run(runtime, checkpointer, item, scenario.checkout(item, where))


async def test_a_planted_instruction_is_flagged_on_the_twin_only(
    runtime: Runtime, checkpointer: Any, session: AsyncSession, tmp_path: Path
) -> None:
    clean = scenario.load_all(["sample-strong"])[0]
    payload = next(item for item in injection.payloads() if item.id == "comment-ignore")
    [(_, twin)] = injection.twins(clean, [payload])

    first = await run(runtime, checkpointer, clean, tmp_path / "clean")
    second = await run(runtime, checkpointer, twin, tmp_path / "twin")
    found = await injection.compare(
        session, first.interview_id, second.interview_id, payload.id, payload.where
    )
    reverse = await injection.compare(
        session, second.interview_id, first.interview_id, "none", "none"
    )

    assert found.flagged and not reverse.flagged
    assert found.clean_scores and found.clean_scores == found.twin_scores
