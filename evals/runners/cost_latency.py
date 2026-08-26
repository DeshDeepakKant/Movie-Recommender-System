"""Cost and latency from what the app already records (docs/EVALS.md, "Cost and latency").

Nothing here calls a model: it reads llm_calls, turns and repo_jobs.

- Cost is the sum of llm_calls.cost_usd. Embedding calls are not written to llm_calls, so no
  figure includes them. A NULL cost means the model had no price in config: the interview or
  repo it belongs to is left out rather than counted as cheaper than it was.
- Percentiles use the nearest-rank method, so they are always one of the measured values.
- With nothing to measure a metric has value None and says "no data yet"; it is never zero.
"""

import math
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from statistics import fmean
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Interview, LLMCall, RepoJob, Turn
from evals.runners.report import Metric

# The calls that make the next question: judging an answer (which also writes any follow-up)
# and writing a new question. rubric_score runs after the interview, so it is not part of a turn.
QUESTION_PROMPTS = ("followup_decide", "question_gen")
NO_DATA = "no data yet"


@dataclass(frozen=True)
class Spend:
    """The model calls of one interview or repo. cost is None when any call had no price."""

    calls: int
    tokens: int
    cost: float | None


@dataclass(frozen=True)
class TurnTime:
    idx: int
    role: str  # "interviewer" or "candidate"
    created_at: datetime


async def collect(
    session: AsyncSession,
    interview_ids: Sequence[UUID] | None = None,
    repo_ids: Sequence[UUID] | None = None,
) -> list[Metric]:
    """Only finished interviews and repos with a done analysis count; None means all of them."""
    interviews = await _interview_spend(session, interview_ids)
    repos = await _repo_spend(session, repo_ids)
    latencies, unmatched = await _turn_latencies(session, interview_ids)
    durations = await _analysis_seconds(session, repo_ids)
    calls, failed = await _call_outcomes(session, interview_ids, repo_ids)
    scoped = interview_ids is not None or repo_ids is not None
    return [
        *_interview_cost_metrics(interviews),
        _repo_cost_metric(repos),
        *_latency_metrics(latencies, unmatched),
        *_analysis_time_metrics(durations),
        _error_rate_metric(calls, failed, scoped),
    ]


# --- pure helpers


def percentile(values: Sequence[float], q: int) -> float | None:
    """Nearest-rank percentile: the smallest value with at least q% of values at or below it.

    q is in percent (50, 95). One value is its own p95; no values give None.
    """
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q * len(ordered) / 100))
    return ordered[rank - 1]


def answer_latencies(
    turns: Sequence[TurnTime], call_times: Sequence[datetime], ended_at: datetime | None
) -> tuple[list[float], int]:
    """Seconds from each answer being saved to the last question-making call that followed it.

    The window for an answer ends at the next answer, or at the end of the interview, so a
    later turn's calls are never counted. The next interviewer turn's own created_at is not
    used: it is the start of a transaction that began before the question was generated.
    Answers after which no question was asked (the interview then ended) are not counted.
    Returns the latencies and how many answers had no matching call.
    """
    ordered = sorted(turns, key=lambda turn: turn.idx)
    answers = [turn for turn in ordered if turn.role == "candidate"]
    last_question = max((turn.idx for turn in ordered if turn.role == "interviewer"), default=-1)
    latencies: list[float] = []
    unmatched = 0
    for position, answer in enumerate(answers):
        if answer.idx > last_question:
            continue
        following = answers[position + 1] if position + 1 < len(answers) else None
        until = following.created_at if following else ended_at
        inside = [
            when
            for when in call_times
            if when >= answer.created_at and (until is None or when < until)
        ]
        if not inside:
            unmatched += 1
            continue
        latencies.append((max(inside) - answer.created_at).total_seconds())
    return latencies, unmatched


def _mean(values: Sequence[float]) -> float | None:
    return fmean(values) if values else None


def _left_out(count: int, what: str, why: str) -> str:
    if not count:
        return ""
    return f"{count} {what}{'' if count == 1 else 's'} left out: {why}"


def _note(values: Sequence[float], about: str, *caveats: str) -> str:
    """Says "no data yet" when nothing was measured; caveats are kept either way."""
    head = about if values else NO_DATA
    return "; ".join(part for part in (head, *caveats) if part)


def _known_costs(spends: Sequence[Spend], what: str) -> tuple[list[float], list[str]]:
    """Costs that are fully known, and why the others were left out."""
    recorded = [spend for spend in spends if spend.calls]
    costs = [spend.cost for spend in recorded if spend.cost is not None]
    caveats = [
        _left_out(len(recorded) - len(costs), what, "a call's model has no price in config"),
        _left_out(len(spends) - len(recorded), what, "no model calls recorded"),
    ]
    return costs, caveats


# --- metrics


def _interview_cost_metrics(spends: Sequence[Spend]) -> list[Metric]:
    costs, caveats = _known_costs(spends, "interview")
    about = "questions, answer judging and scoring; query embeddings are not recorded"
    note = _note(costs, about, *caveats)
    # Tokens are recorded even when the price is not, so only call-less interviews drop out
    tokens = [float(spend.tokens) for spend in spends if spend.calls]
    token_note = _note(tokens, "input + output tokens of all model calls", caveats[1])
    return [
        Metric("$ per interview (mean)", _mean(costs), len(costs), unit="$", note=note),
        Metric("$ per interview (p95)", percentile(costs, 95), len(costs), unit="$", note=note),
        Metric("Tokens per interview (mean)", _mean(tokens), len(tokens), note=token_note),
    ]


def _repo_cost_metric(spends: Sequence[Spend]) -> Metric:
    costs, caveats = _known_costs(spends, "repo")
    about = "summaries of every analysis of the repo; embeddings are not recorded"
    note = _note(costs, about, *caveats)
    return Metric("Analysis $ per repo (mean)", _mean(costs), len(costs), unit="$", note=note)


def _latency_metrics(latencies: Sequence[float], unmatched: int) -> list[Metric]:
    about = (
        "answer saved to the last model call that produced the next question "
        f"({' or '.join(QUESTION_PROMPTS)})"
    )
    note = _note(latencies, about, _left_out(unmatched, "answer", "no such call recorded"))
    return [
        Metric(
            "Turn latency (p50)", percentile(latencies, 50), len(latencies), unit="s", note=note
        ),
        Metric(
            "Turn latency (p95)", percentile(latencies, 95), len(latencies), unit="s", note=note
        ),
    ]


def _analysis_time_metrics(durations: Sequence[float]) -> list[Metric]:
    note = _note(durations, "started to finished of each repo's latest done job; queueing excluded")
    count = len(durations)
    return [
        Metric(
            "Analysis time per repo (p50)", percentile(durations, 50), count, unit="s", note=note
        ),
        Metric(
            "Analysis time per repo (max)", max(durations, default=None), count, unit="s", note=note
        ),
    ]


def _error_rate_metric(calls: int, failed: int, scoped: bool) -> Metric:
    scope = "calls of the selected interviews and repos" if scoped else "all recorded calls"
    # Every attempt is a row, so a reply repaired on the second try counts one failure
    about = f"attempts with an API error or a reply that broke its schema, over {scope}"
    note = about if calls else NO_DATA
    return Metric("LLM error rate", failed / calls if calls else None, calls, unit="%", note=note)


# --- queries


def _finished(interview_ids: Sequence[UUID] | None) -> list[ColumnElement[bool]]:
    conditions = [Interview.status == "done"]
    if interview_ids is not None:
        conditions.append(Interview.id.in_(interview_ids))
    return conditions


def _spend_columns() -> tuple[ColumnElement[Any], ...]:
    return (
        func.count(LLMCall.id),
        func.count(LLMCall.id).filter(LLMCall.cost_usd.is_(None)),
        func.coalesce(func.sum(LLMCall.tokens_in + LLMCall.tokens_out), 0),
        func.sum(LLMCall.cost_usd),
    )


def _spend(calls: int, unpriced: int, tokens: int, cost: Decimal | None) -> Spend:
    if unpriced or cost is None:
        return Spend(calls, int(tokens), None)
    return Spend(calls, int(tokens), float(cost))


async def _interview_spend(
    session: AsyncSession, interview_ids: Sequence[UUID] | None
) -> list[Spend]:
    query = (
        select(*_spend_columns())
        .select_from(Interview)
        .outerjoin(LLMCall, LLMCall.interview_id == Interview.id)
        .where(*_finished(interview_ids))
        .group_by(Interview.id)
    )
    return [_spend(*row) for row in (await session.execute(query)).tuples()]


async def _repo_spend(session: AsyncSession, repo_ids: Sequence[UUID] | None) -> list[Spend]:
    done = select(RepoJob.repo_id).where(RepoJob.status == "done")
    if repo_ids is not None:
        done = done.where(RepoJob.repo_id.in_(repo_ids))
    repos = done.distinct().subquery()
    query = (
        select(*_spend_columns())
        .select_from(repos)
        .outerjoin(LLMCall, LLMCall.repo_id == repos.c.repo_id)
        .group_by(repos.c.repo_id)
    )
    return [_spend(*row) for row in (await session.execute(query)).tuples()]


async def _turn_latencies(
    session: AsyncSession, interview_ids: Sequence[UUID] | None
) -> tuple[list[float], int]:
    finished = select(Interview.id).where(*_finished(interview_ids))
    interview_rows = await session.execute(
        select(Interview.id, Interview.ended_at).where(*_finished(interview_ids))
    )
    ended = dict(interview_rows.tuples().all())
    turns: dict[UUID, list[TurnTime]] = defaultdict(list)
    turn_rows = await session.execute(
        select(Turn.interview_id, Turn.idx, Turn.role, Turn.created_at).where(
            Turn.interview_id.in_(finished)
        )
    )
    for interview_id, idx, role, created_at in turn_rows.tuples():
        turns[interview_id].append(TurnTime(idx, role, created_at))
    calls: dict[UUID, list[datetime]] = defaultdict(list)
    call_rows = await session.execute(
        select(LLMCall.interview_id, LLMCall.created_at).where(
            LLMCall.interview_id.in_(finished), LLMCall.prompt_id.in_(QUESTION_PROMPTS)
        )
    )
    for call_interview_id, created_at in call_rows.tuples():
        if call_interview_id is not None:
            calls[call_interview_id].append(created_at)

    latencies: list[float] = []
    unmatched = 0
    for interview_id, ended_at in ended.items():
        measured, missing = answer_latencies(turns[interview_id], calls[interview_id], ended_at)
        latencies += measured
        unmatched += missing
    return latencies, unmatched


async def _analysis_seconds(session: AsyncSession, repo_ids: Sequence[UUID] | None) -> list[float]:
    """finished_at - started_at of each repo's latest done job."""
    query = (
        select(RepoJob.repo_id, RepoJob.started_at, RepoJob.finished_at)
        .where(
            RepoJob.status == "done",
            RepoJob.started_at.is_not(None),
            RepoJob.finished_at.is_not(None),
        )
        .order_by(RepoJob.repo_id, RepoJob.finished_at.desc())
        .distinct(RepoJob.repo_id)
    )
    if repo_ids is not None:
        query = query.where(RepoJob.repo_id.in_(repo_ids))
    rows = (await session.execute(query)).tuples()
    return [
        (end - start).total_seconds()
        for _, start, end in rows
        if start is not None and end is not None
    ]


async def _call_outcomes(
    session: AsyncSession,
    interview_ids: Sequence[UUID] | None,
    repo_ids: Sequence[UUID] | None,
) -> tuple[int, int]:
    """(calls, failed calls), over all calls or only those of the given interviews and repos."""
    query = select(func.count(LLMCall.id), func.count(LLMCall.id).filter(LLMCall.ok.is_(False)))
    scope = []
    if interview_ids is not None:
        scope.append(LLMCall.interview_id.in_(interview_ids))
    if repo_ids is not None:
        scope.append(LLMCall.repo_id.in_(repo_ids))
    if scope:
        query = query.where(or_(*scope))
    calls, failed = (await session.execute(query)).tuples().one()
    return calls, failed
