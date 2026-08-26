"""Groundedness and evidence validity, measured on scripted candidates."""

from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Score
from app.runtime import Runtime
from app.services.interview.checkpoints import open_checkpointer
from evals.runners import groundedness, scenario


@pytest.fixture
async def checkpointer(runtime: Runtime) -> AsyncIterator[Any]:
    async with open_checkpointer(runtime.settings.database_url) as saver:
        yield saver


async def run(
    runtime: Runtime, checkpointer: Any, item: scenario.Scenario, where: Path
) -> scenario.Outcome:
    return await scenario.run(runtime, checkpointer, item, scenario.checkout(item, where))


async def test_a_scripted_candidate_is_grounded_and_scored(
    runtime: Runtime, checkpointer: Any, session: AsyncSession, tmp_path: Path
) -> None:
    tap = scenario.QuestionTap(runtime.llm)
    clean = scenario.load_all(["sample-strong"])[0]

    outcome = await run(replace(runtime, llm=tap), checkpointer, clean, tmp_path / "repo")

    ids = [outcome.interview_id]
    written = await groundedness.written_questions(session, tap.written)
    asked = await groundedness.asked_questions(session, ids)
    evidence = await groundedness.evidence_validity(session, ids)
    assert written.n >= asked.n > 0
    assert (written.value, asked.value, evidence.value) == (1.0, 1.0, 1.0)
    assert written.passed and asked.passed and evidence.passed


async def test_evidence_that_does_not_check_out_is_counted_as_invalid(
    runtime: Runtime, checkpointer: Any, session: AsyncSession, tmp_path: Path
) -> None:
    outcome = await run(
        runtime, checkpointer, scenario.load_all(["sample-partial"])[0], tmp_path / "repo"
    )
    score = (await session.scalars(select(Score).limit(1))).one()
    score.quote = "words the candidate never said"
    await session.commit()

    evidence = await groundedness.evidence_validity(session, [outcome.interview_id])

    assert evidence.value is not None and evidence.value < 1
    assert evidence.passed is False


async def test_finished_interviews_are_found_for_the_app_database_report(
    runtime: Runtime, checkpointer: Any, session: AsyncSession, tmp_path: Path
) -> None:
    outcome = await run(
        runtime, checkpointer, scenario.load_all(["sample-strong"])[0], tmp_path / "repo"
    )
    assert await groundedness.finished_interviews(session) == [outcome.interview_id]
