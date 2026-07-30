from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Interview, Turn, User
from app.llm.fake import FakeLLMProvider
from app.llm.provider import LLMError
from app.runtime import Runtime
from app.services.interview.checkpoints import open_checkpointer
from app.services.interview.engine import InterviewEngine, Step
from tests.support.replies import GOOD_ANSWER, interview_replies
from tests.support.seed import seed_project

EMAIL = "asha@example.com"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 7, 27, 20, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
async def checkpointer(runtime: Runtime) -> AsyncIterator[Any]:
    async with open_checkpointer(runtime.settings.database_url) as saver:
        yield saver


@pytest.fixture
async def interview_id(session: AsyncSession) -> UUID:
    session.add(User(email=EMAIL, password_hash="x"))
    await session.commit()
    seeded = await seed_project(session, EMAIL)
    user_id = (await session.scalars(select(User.id))).one()
    interview = Interview(
        candidate_id=user_id,
        mode="interview",
        time_limit_s=900,
        token_budget=1_000_000,
        project_ids=[seeded.project_id],
        project_names=["DocChat"],
    )
    session.add(interview)
    await session.commit()
    return interview.id


@pytest.fixture
def make_engine(runtime: Runtime, checkpointer: Any) -> Callable[..., InterviewEngine]:
    def factory(llm: Any, clock: Clock | None = None) -> InterviewEngine:
        return InterviewEngine(replace(runtime, llm=llm), checkpointer, clock or Clock())

    return factory


async def reply(engine: InterviewEngine, interview_id: UUID, step: Step) -> Step:
    assert step.question is not None
    return await engine.answer(interview_id, step.question["turn_id"], GOOD_ANSWER)


async def turns(session: AsyncSession, interview_id: UUID) -> list[Turn]:
    query = select(Turn).where(Turn.interview_id == interview_id).order_by(Turn.idx)
    return list(await session.scalars(query))


async def test_a_scripted_six_answer_interview_reaches_the_end(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID, session: AsyncSession
) -> None:
    script = ["followup", "harder", "next_topic", "next_topic", "followup", "next_topic"]
    engine = make_engine(FakeLLMProvider(interview_replies(*script)))
    step = await engine.resume(interview_id)
    levels = []
    while not step.ended:
        assert step.question is not None
        levels.append((step.question["topic"], step.question["difficulty"]))
        step = await reply(engine, interview_id, step)

    first, second, third = "DocChat: search (app/search.py)", "DocChat: Caches", "DocChat: chunker"
    assert [topic.startswith((first, second, third)) for topic, _ in levels] == [True] * 6
    assert [level for _, level in levels] == ["L1", "L1", "L2", "L1", "L1", "L1"]

    saved = await turns(session, interview_id)
    assert [turn.role for turn in saved] == ["interviewer", "candidate"] * 6
    assert [turn.idx for turn in saved] == list(range(12))
    assert saved[2].text == "Can you say more?"
    assert saved[2].citations == saved[0].citations
    assert saved[1].followup_json is not None
    assert saved[1].followup_json["action_taken"] == "followup"
    interview = await session.get_one(Interview, interview_id)
    assert (interview.status, interview.topics_covered) == ("scoring", 3)


async def test_a_restarted_server_continues_from_the_same_question(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID, session: AsyncSession
) -> None:
    before = make_engine(FakeLLMProvider(interview_replies("next_topic")))
    step = await reply(before, interview_id, await before.resume(interview_id))

    llm = FakeLLMProvider(interview_replies("next_topic"))
    resumed = await make_engine(llm).resume(interview_id)
    assert resumed.question == step.question
    assert llm.calls == []  # nothing was generated again
    assert len(await turns(session, interview_id)) == 3


async def test_a_late_duplicate_answer_is_ignored(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID, session: AsyncSession
) -> None:
    engine = make_engine(FakeLLMProvider(interview_replies("next_topic")))
    first = await engine.resume(interview_id)
    second = await reply(engine, interview_id, first)
    again = await reply(engine, interview_id, first)
    assert again.question == second.question
    assert len(await turns(session, interview_id)) == 3


async def test_the_interview_ends_when_time_is_up(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID
) -> None:
    clock = Clock()
    engine = make_engine(FakeLLMProvider(interview_replies("harder")), clock)
    step = await engine.resume(interview_id)
    clock.now += timedelta(seconds=890)
    assert (await reply(engine, interview_id, step)).ended


async def test_the_interview_ends_when_the_token_budget_is_spent(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID, session: AsyncSession
) -> None:
    interview = await session.get_one(Interview, interview_id)
    interview.token_budget = 1
    await session.commit()
    engine = make_engine(FakeLLMProvider(interview_replies("harder")))
    assert (await reply(engine, interview_id, await engine.resume(interview_id))).ended


async def test_topics_without_a_grounded_question_are_skipped(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID, session: AsyncSession
) -> None:
    bad = {
        "question": "Why?",
        "citations": [{"path": "made/up.py", "start_line": 1, "end_line": 2}],
        "difficulty": "L1",
        "intent": "i",
        "expected_points": [],
    }
    engine = make_engine(FakeLLMProvider({"question_gen": [bad]}))
    assert (await engine.resume(interview_id)).ended
    assert await turns(session, interview_id) == []


class Flaky(FakeLLMProvider):
    """Fails on one prompt while `down` is set."""

    down = True

    async def generate_json(self, **kwargs: Any) -> Any:
        if self.down and kwargs["prompt_id"] == "followup_decide":
            raise LLMError("503")
        return await super().generate_json(**kwargs)


async def test_an_answer_survives_an_ai_outage(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID, session: AsyncSession
) -> None:
    llm = Flaky(interview_replies("next_topic"))
    engine = make_engine(llm)
    first = await engine.resume(interview_id)
    with pytest.raises(LLMError):
        await reply(engine, interview_id, first)
    assert (await turns(session, interview_id))[1].text == GOOD_ANSWER

    llm.down = False
    second = await reply(engine, interview_id, first)
    assert second.question is not None
    assert second.question["turn_id"] != first.question["turn_id"]  # type: ignore[index]
    assert [turn.role for turn in await turns(session, interview_id)] == [
        "interviewer",
        "candidate",
        "interviewer",
    ]


async def test_ending_works_during_an_ai_outage(
    make_engine: Callable[..., InterviewEngine], interview_id: UUID, session: AsyncSession
) -> None:
    engine = make_engine(Flaky(interview_replies("next_topic")))
    with pytest.raises(LLMError):
        await reply(engine, interview_id, await engine.resume(interview_id))
    assert (await engine.end(interview_id)).ended
    assert (await session.get_one(Interview, interview_id)).status == "scoring"
