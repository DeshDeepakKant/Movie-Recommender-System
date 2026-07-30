"""The interview as a LangGraph state machine, checkpointed to Postgres after every step.

    plan -> ask -> await_answer -> evaluate -+-> follow_up -> await_answer
             ^                               +-> ask   (harder question, or next topic)
             +-------------------------------+-> wrap  (topics, time or budget used up)

`await_answer` pauses the graph, so an interview can wait for minutes, survive a dropped
connection or a restarted server, and continue from the same question.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict, cast
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy import Select, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Interview, Turn
from app.llm.provider import CallContext, LLMError
from app.runtime import Runtime
from app.services.interview.followups import (
    decide_action,
    harder,
    judge_answer,
    opening_difficulty,
)
from app.services.interview.inputs import load_project_inputs
from app.services.interview.planner import Topic, plan_topics
from app.services.interview.questions import generate_question, relevant_chunks

# With less time than this, another question could not be answered properly
MIN_TIME_FOR_QUESTION_S = 30


class Question(TypedDict):
    turn_id: str
    text: str
    citations: list[dict[str, Any]]
    expected_points: list[str]
    topic: str
    difficulty: str


class Reply(TypedDict):
    """What resumes the graph: an answer, or the end of the interview."""

    type: Literal["answer", "end"]
    text: str
    spoken: bool
    stt_confidence: float | None


class Feedback(TypedDict):
    turn_id: str
    covered_points: list[str]
    missing_points: list[str]


class State(TypedDict, total=False):
    """JSON-compatible only, so checkpoints stay readable across code changes."""

    topics: list[Topic]
    position: int
    difficulty: str
    questions_on_topic: int
    followups_used: int
    turn_count: int
    tokens_used: int
    topics_covered: int
    question: Question | None
    reply: Reply | None
    feedback: Feedback | None
    followup_text: str | None
    next_step: Literal["ask", "follow_up", "wrap"]


@dataclass(frozen=True)
class Step:
    """Where the interview stands after the engine has run as far as it can."""

    question: Question | None
    feedback: Feedback | None
    ended: bool


def time_left_s(interview: Interview, now: datetime) -> int:
    if interview.started_at is None:
        return interview.time_limit_s
    elapsed = (now - interview.started_at).total_seconds()
    return max(0, round(interview.time_limit_s - elapsed))


class InterviewEngine:
    def __init__(
        self,
        runtime: Runtime,
        checkpointer: BaseCheckpointSaver[Any],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._runtime = runtime
        self._now = now
        graph = StateGraph(State)
        graph.add_node("plan", self._plan)
        graph.add_node("ask", self._ask)
        graph.add_node("await_answer", self._await_answer)
        graph.add_node("evaluate", self._evaluate)
        graph.add_node("follow_up", self._follow_up)
        graph.add_node("wrap", self._wrap)
        graph.add_edge(START, "plan")
        graph.add_edge("plan", "ask")
        graph.add_conditional_edges("ask", self._after_ask, ["await_answer", "wrap"])
        graph.add_edge("await_answer", "evaluate")
        graph.add_conditional_edges(
            "evaluate", lambda state: state["next_step"], ["ask", "follow_up", "wrap"]
        )
        graph.add_edge("follow_up", "await_answer")
        graph.add_edge("wrap", END)
        self._graph = graph.compile(checkpointer=checkpointer)

    async def resume(self, interview_id: UUID) -> Step:
        """Start the interview, or pick it up wherever it stopped."""
        return await self._run(interview_id, None)

    async def answer(
        self,
        interview_id: UUID,
        turn_id: str,
        text: str,
        *,
        spoken: bool = False,
        stt_confidence: float | None = None,
    ) -> Step:
        """Answer the question `turn_id`. Answers to any other question are ignored."""
        step = await self._run(interview_id, None)
        if step.question is None or step.question["turn_id"] != turn_id:
            return step
        reply = Reply(type="answer", text=text, spoken=spoken, stt_confidence=stt_confidence)
        return await self._run(interview_id, reply)

    async def end(self, interview_id: UUID) -> Step:
        """End now. This must work even while the LLM is failing."""
        try:
            step = await self._run(interview_id, None)
            if not step.ended:
                reply = Reply(type="end", text="", spoken=False, stt_confidence=None)
                step = await self._run(interview_id, reply)
            return step
        except LLMError:
            async with self._runtime.session_factory() as session:
                await self._close(session, await session.get_one(Interview, interview_id))
            return Step(question=None, feedback=None, ended=True)

    async def _run(self, interview_id: UUID, reply: Reply | None) -> Step:
        config: RunnableConfig = {"configurable": {"thread_id": str(interview_id)}}
        snapshot = await self._graph.aget_state(config)
        waiting = snapshot.next == ("await_answer",)
        if waiting and reply is not None:
            await self._graph.ainvoke(Command(resume=reply), config, durability="sync")
        elif not snapshot.values:
            await self._graph.ainvoke({"turn_count": 0}, config, durability="sync")
        elif snapshot.next and not waiting:
            # A node failed last time, for example because the LLM was down: run it again
            await self._graph.ainvoke(None, config, durability="sync")
        snapshot = await self._graph.aget_state(config)
        state = cast(State, snapshot.values)
        return Step(
            question=state.get("question") if snapshot.next else None,
            feedback=state.get("feedback"),
            ended=not snapshot.next,
        )

    # --- nodes. Each may run again after a crash, so every write is idempotent.

    async def _plan(self, state: State, config: RunnableConfig) -> State:
        async with self._runtime.session_factory() as session:
            interview = await self._interview(session, config)
            projects = await load_project_inputs(session, interview.project_ids)
            topics = plan_topics(projects, interview.time_limit_s)
            interview.topic_plan = [dict(topic) for topic in topics]
            interview.started_at = interview.started_at or self._now()
            interview.status = "active"
            await session.commit()
        return State(
            topics=topics,
            position=0,
            difficulty="L1",
            questions_on_topic=0,
            followups_used=0,
            turn_count=0,
            tokens_used=0,
            topics_covered=0,
        )

    async def _ask(self, state: State, config: RunnableConfig) -> State:
        """Ask about the current topic. Topics without a groundable question are skipped."""
        async with self._runtime.session_factory() as session:
            interview = await self._interview(session, config)
            previous = [
                turn.text for turn in await session.scalars(_turns(interview.id, "interviewer"))
            ]
            position, difficulty = state["position"], state["difficulty"]
            on_topic, tokens = state["questions_on_topic"], state["tokens_used"]
            while position < len(state["topics"]) and self._may_continue(interview, tokens):
                topic = state["topics"][position]
                chunks = await relevant_chunks(session, self._runtime.embeddings, topic)
                asked = await generate_question(
                    self._runtime.llm,
                    topic,
                    difficulty,
                    chunks,
                    previous,
                    CallContext(interview_id=interview.id),
                )
                if asked is None:
                    position, on_topic, difficulty = position + 1, 0, "L1"
                    continue
                question = Question(
                    turn_id=str(_turn_id(interview.id, state["turn_count"])),
                    text=asked.question.question,
                    citations=[citation.model_dump() for citation in asked.question.citations],
                    expected_points=asked.question.expected_points,
                    topic=topic["title"],
                    difficulty=difficulty,
                )
                await self._save_question(session, interview.id, state, question, topic["id"])
                return State(
                    question=question,
                    position=position,
                    difficulty=difficulty,
                    questions_on_topic=on_topic + 1,
                    followups_used=state["followups_used"] if on_topic else 0,
                    turn_count=state["turn_count"] + 1,
                    tokens_used=tokens + asked.tokens,
                )
        return State(question=None, position=position, tokens_used=tokens)

    def _after_ask(self, state: State) -> str:
        return "await_answer" if state["question"] else "wrap"

    def _await_answer(self, state: State) -> State:
        question = state["question"]
        assert question is not None  # noqa: S101  routing guarantees it
        return State(reply=interrupt({"turn_id": question["turn_id"]}))

    async def _evaluate(self, state: State, config: RunnableConfig) -> State:
        question, reply = state["question"], state["reply"]
        assert question is not None and reply is not None  # noqa: S101  routing guarantees it
        if reply["type"] == "end":
            return State(next_step="wrap", feedback=None)
        topic = state["topics"][state["position"]]
        async with self._runtime.session_factory() as session:
            interview = await self._interview(session, config)
            turn = {
                "id": _turn_id(interview.id, state["turn_count"]),
                "interview_id": interview.id,
                "idx": state["turn_count"],
                "role": "candidate",
                "text": reply["text"],
                "topic_id": topic["id"],
                "topic": topic["title"],
                "difficulty": question["difficulty"],
                "spoken": reply["spoken"],
                "stt_confidence": reply["stt_confidence"],
            }
            # Saved before judging, so an answer is never lost to a failed LLM call
            await session.execute(insert(Turn).values(**turn).on_conflict_do_nothing())
            await session.commit()

            result = await judge_answer(
                self._runtime.llm,
                question=question["text"],
                expected_points=question["expected_points"],
                claim=topic["claim"],
                answer=reply["text"],
                followups_used=state["followups_used"],
                time_left_s=time_left_s(interview, self._now()),
                context=CallContext(interview_id=interview.id),
            )
            decision = result.data
            tokens = state["tokens_used"] + result.tokens_in + result.tokens_out
            action = decide_action(
                decision,
                followups_used=state["followups_used"],
                questions_on_topic=state["questions_on_topic"],
                difficulty=state["difficulty"],
            )
            saved = await session.get_one(Turn, turn["id"])
            saved.followup_json = decision.model_dump() | {"action_taken": action}

            update = State(
                turn_count=state["turn_count"] + 1,
                tokens_used=tokens,
                followup_text=None,
                feedback=Feedback(
                    turn_id=question["turn_id"],
                    covered_points=decision.covered_points,
                    missing_points=decision.missing_points,
                ),
            )
            out_of_budget = not self._may_continue(interview, tokens)
            if action == "next_topic" or out_of_budget:
                covered = state["topics_covered"] + 1
                interview.topics_covered = covered
                update["topics_covered"] = covered
                update["position"] = state["position"] + 1
                update["questions_on_topic"] = 0
                update["followups_used"] = 0
                update["difficulty"] = opening_difficulty(state["difficulty"])
                last = update["position"] >= len(state["topics"])
                update["next_step"] = "wrap" if last or out_of_budget else "ask"
            elif action == "harder":
                update["difficulty"] = harder(state["difficulty"])
                update["next_step"] = "ask"
            else:
                update["followup_text"] = decision.followup_question
                update["next_step"] = "follow_up"
            await session.commit()
        return update

    async def _follow_up(self, state: State, config: RunnableConfig) -> State:
        """Ask the follow-up that came with the judgement, about the same lines of code."""
        original = state["question"]
        assert original is not None  # noqa: S101  routing guarantees it
        topic = state["topics"][state["position"]]
        async with self._runtime.session_factory() as session:
            interview = await self._interview(session, config)
            question = Question(
                **original
                | {
                    "turn_id": str(_turn_id(interview.id, state["turn_count"])),
                    "text": state["followup_text"] or "",
                }
            )
            await self._save_question(session, interview.id, state, question, topic["id"])
        return State(
            question=question,
            followups_used=state["followups_used"] + 1,
            turn_count=state["turn_count"] + 1,
        )

    async def _wrap(self, state: State, config: RunnableConfig) -> State:
        async with self._runtime.session_factory() as session:
            await self._close(session, await self._interview(session, config))
        return State(question=None)

    # --- helpers

    async def _close(self, session: AsyncSession, interview: Interview) -> None:
        interview.started_at = interview.started_at or self._now()
        interview.ended_at = interview.ended_at or self._now()
        if interview.status in ("created", "active"):
            interview.status = "scoring"
        await session.commit()

    async def _interview(self, session: AsyncSession, config: RunnableConfig) -> Interview:
        return await session.get_one(Interview, UUID(config["configurable"]["thread_id"]))

    def _may_continue(self, interview: Interview, tokens_used: int) -> bool:
        enough_time = time_left_s(interview, self._now()) >= MIN_TIME_FOR_QUESTION_S
        return enough_time and tokens_used < interview.token_budget

    async def _save_question(
        self,
        session: AsyncSession,
        interview_id: UUID,
        state: State,
        question: Question,
        topic_id: str,
    ) -> None:
        values = {
            "text": question["text"],
            "citations": question["citations"],
            "expected_points": question["expected_points"],
            "topic_id": topic_id,
            "topic": question["topic"],
            "difficulty": question["difficulty"],
        }
        row = insert(Turn).values(
            id=UUID(question["turn_id"]),
            interview_id=interview_id,
            idx=state["turn_count"],
            role="interviewer",
            **values,
        )
        # If the node is being re-run, the newly generated question replaces the unseen one
        await session.execute(row.on_conflict_do_update(index_elements=["id"], set_=values))
        await session.commit()


def _turn_id(interview_id: UUID, idx: int) -> UUID:
    """Derived from the position, so re-running a node cannot create a second turn."""
    return uuid.uuid5(interview_id, str(idx))


def _turns(interview_id: UUID, role: str) -> Select[tuple[Turn]]:
    return (
        select(Turn).where(Turn.interview_id == interview_id, Turn.role == role).order_by(Turn.idx)
    )
