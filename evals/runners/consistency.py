"""Does the same transcript get the same scores when it is graded again?"""

import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.db.models import Interview, Turn
from app.llm.provider import CallContext, LLMProvider, LLMResult, ModelTier
from app.llm.schemas import RubricResult
from app.runtime import Runtime
from app.services.scoring import grade
from evals.runners.report import Metric

RUNS = 5
STD_TARGET = 0.5


class Unbilled:
    """Grades again without billing the calls to the interview, so its cost stays what it was."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner

    async def generate_json[T: BaseModel](
        self,
        *,
        prompt_id: str,
        system: str,
        user: str,
        schema: type[T],
        model_tier: ModelTier,
        temperature: float = 0.2,
        context: CallContext | None = None,
    ) -> LLMResult[T]:
        return await self.inner.generate_json(
            prompt_id=prompt_id,
            system=system,
            user=user,
            schema=schema,
            model_tier=model_tier,
            temperature=temperature,
            context=CallContext(),
        )


@dataclass(frozen=True)
class Spread:
    interview_id: UUID
    std_by_dimension: dict[str, float]
    recommendations: list[str]

    @property
    def same_recommendation(self) -> bool:
        return len(set(self.recommendations)) == 1


def spread(interview_id: UUID, results: Sequence[RubricResult]) -> Spread:
    """Population std of each dimension's score over the runs that scored it at all."""
    by_dimension: dict[str, list[int]] = {}
    for result in results:
        for item in result.scores:
            by_dimension.setdefault(item.dimension, []).append(item.score)
    return Spread(
        interview_id,
        {name: statistics.pstdev(values) for name, values in by_dimension.items()},
        [result.recommendation for result in results],
    )


async def regrade(
    runtime: Runtime, interview_ids: Sequence[UUID], runs: int = RUNS
) -> list[Spread]:
    llm = Unbilled(runtime.llm)
    spreads = []
    for interview_id in interview_ids:
        async with runtime.session_factory() as session:
            interview = await session.get_one(Interview, interview_id)
            turns = (
                await session.scalars(
                    select(Turn).where(Turn.interview_id == interview_id).order_by(Turn.idx)
                )
            ).all()
            if not any(turn.role == "candidate" for turn in turns):
                continue
            results = [(await grade(session, llm, interview, turns))[0] for _ in range(runs)]
        spreads.append(spread(interview_id, results))
    return spreads


def metrics(spreads: Sequence[Spread], runs: int = RUNS) -> list[Metric]:
    stds = [std for item in spreads for std in item.std_by_dimension.values()]
    if not stds:
        return [
            Metric(
                "Consistency: mean per-dimension std",
                None,
                0,
                f"< {STD_TARGET}",
                note="no data yet",
            ),
            Metric(
                "Consistency: same recommendation every time", None, 0, unit="%", note="no data yet"
            ),
        ]
    mean_std = statistics.fmean(stds)
    same = sum(item.same_recommendation for item in spreads) / len(spreads)
    note = f"each transcript graded {runs} times"
    return [
        Metric(
            "Consistency: mean per-dimension std",
            mean_std,
            len(spreads),
            f"< {STD_TARGET}",
            mean_std < STD_TARGET,
            note=note,
        ),
        Metric(
            "Consistency: same recommendation every time", same, len(spreads), unit="%", note=note
        ),
    ]


def details(spreads: Sequence[Spread]) -> list[dict[str, Any]]:
    return [
        {
            "interview_id": str(item.interview_id),
            "std_by_dimension": item.std_by_dimension,
            "recommendations": item.recommendations,
        }
        for item in spreads
    ]
