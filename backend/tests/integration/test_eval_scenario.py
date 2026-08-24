"""A scripted candidate, run through the real analysis, interview and scoring."""

from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import RepoJob, Score
from app.runtime import Runtime
from app.services.interview.checkpoints import open_checkpointer
from evals.runners import scenario


@pytest.fixture
async def checkpointer(runtime: Runtime) -> AsyncIterator[Any]:
    async with open_checkpointer(runtime.settings.database_url) as saver:
        yield saver


async def run(
    runtime: Runtime, checkpointer: Any, item: scenario.Scenario, where: Path
) -> scenario.Outcome:
    return await scenario.run(runtime, checkpointer, item, scenario.checkout(item, where))


async def test_a_scripted_candidate_is_analysed_interviewed_and_scored(
    runtime: Runtime, checkpointer: Any, session: AsyncSession, tmp_path: Path
) -> None:
    tap = scenario.QuestionTap(runtime.llm)
    clean = scenario.load_all(["sample-strong"])[0]

    outcome = await run(replace(runtime, llm=tap), checkpointer, clean, tmp_path / "repo")

    assert len(outcome.answer_seconds) == clean.max_answers
    assert tap.written and {id_ for id_, _ in tap.written} == {outcome.interview_id}
    scores = await session.scalar(
        select(func.count()).where(Score.interview_id == outcome.interview_id)
    )
    assert scores
    job = (await session.scalars(select(RepoJob))).one()
    assert job.status == "done" and job.finished_at and job.started_at
    assert job.finished_at >= job.started_at
