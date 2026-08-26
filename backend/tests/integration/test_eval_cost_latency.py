"""The cost and latency runner, on rows written straight to the database."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Interview, LLMCall, Project, Repo, RepoJob, Turn, User
from evals.runners.cost_latency import TurnTime, answer_latencies, collect, percentile
from evals.runners.report import Metric

T0 = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def by_name(metrics: list[Metric]) -> dict[str, Metric]:
    return {metric.name: metric for metric in metrics}


async def add_user(session: AsyncSession) -> User:
    user = User(email="asha@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    return user


async def add_interview(
    session: AsyncSession, user: User, *, status: str = "done", ended: float = 600
) -> Interview:
    interview = Interview(
        candidate_id=user.id,
        mode="interview",
        status=status,
        time_limit_s=900,
        token_budget=100_000,
        project_ids=[],
        project_names=[],
        started_at=at(0),
        ended_at=at(ended),
    )
    session.add(interview)
    await session.flush()
    return interview


async def add_repo(session: AsyncSession, user: User, name: str) -> Repo:
    project = Project(user_id=user.id, name=name)
    project.repo = Repo(url=f"https://github.com/asha/{name}")
    session.add(project)
    await session.flush()
    return project.repo


def call(
    prompt_id: str,
    when: float,
    *,
    interview: Interview | None = None,
    repo: Repo | None = None,
    cost: str | None = "0.01",
    ok: bool = True,
) -> LLMCall:
    return LLMCall(
        interview_id=interview.id if interview else None,
        repo_id=repo.id if repo else None,
        prompt_id=prompt_id,
        prompt_version=1,
        model="gemini-test",
        tokens_in=100,
        tokens_out=50,
        cost_usd=None if cost is None else Decimal(cost),
        latency_ms=500,
        ok=ok,
        created_at=at(when),
    )


def turn(interview: Interview, idx: int, when: float) -> Turn:
    """Even positions are questions, odd ones answers, as the engine writes them."""
    return Turn(
        interview_id=interview.id,
        idx=idx,
        role="interviewer" if idx % 2 == 0 else "candidate",
        text="...",
        topic_id="t1",
        topic="Caching",
        difficulty="L1",
        created_at=at(when),
    )


def job(repo: Repo, started: float, finished: float, status: str = "done") -> RepoJob:
    return RepoJob(
        repo_id=repo.id,
        arq_job_id=f"job-{repo.id}-{started}",
        status=status,
        started_at=at(started),
        finished_at=at(finished),
    )


# --- pure helpers


def test_percentile_uses_nearest_rank() -> None:
    assert percentile([], 95) is None
    assert percentile([7.0], 95) == 7.0
    assert percentile([7.0], 50) == 7.0
    assert percentile([3.0, 1.0, 2.0], 50) == 2.0
    twenty = [float(value) for value in range(1, 21)]
    assert percentile(twenty, 50) == 10.0
    assert percentile(twenty, 95) == 19.0
    assert percentile(twenty, 100) == 20.0


def test_answer_latency_window_stops_at_the_end_and_skips_answers_without_a_call() -> None:
    turns = [
        TurnTime(0, "interviewer", at(0)),
        TurnTime(1, "candidate", at(100)),
        TurnTime(2, "interviewer", at(101)),
        TurnTime(3, "candidate", at(200)),
        TurnTime(4, "interviewer", at(201)),
    ]
    # Nothing between the second answer and the end; a call after the end must not count
    calls = [at(0), at(103), at(107), at(400)]
    assert answer_latencies(turns, calls, ended_at=at(300)) == ([7.0], 1)
    # No end recorded: the window stays open
    assert answer_latencies(turns, calls, ended_at=None) == ([7.0, 200.0], 0)


# --- against the database


async def test_empty_database_has_no_numbers(session: AsyncSession) -> None:
    metrics = await collect(session)
    assert len(metrics) == 9
    for metric in metrics:
        assert metric.value is None, metric.name
        assert metric.n == 0
        assert metric.note == "no data yet"
        assert metric.target == ""
        assert metric.passed is None


async def test_cost_per_interview_leaves_out_interviews_with_unpriced_calls(
    session: AsyncSession,
) -> None:
    user = await add_user(session)
    cheap, dear, middle, unpriced = [await add_interview(session, user) for _ in range(4)]
    unfinished = await add_interview(session, user, status="active")
    session.add_all(
        [
            call("question_gen", 10, interview=cheap, cost="0.01"),
            call("rubric_score", 700, interview=cheap, cost="0.01"),
            call("question_gen", 10, interview=dear, cost="0.05"),
            call("question_gen", 10, interview=middle, cost="0.03"),
            call("question_gen", 10, interview=unpriced, cost="0.02"),
            call("rubric_score", 700, interview=unpriced, cost=None),
            call("question_gen", 10, interview=unfinished, cost="9.99"),
        ]
    )
    await session.commit()

    metrics = by_name(await collect(session))

    mean, p95 = metrics["$ per interview (mean)"], metrics["$ per interview (p95)"]
    assert mean.value is not None
    assert abs(mean.value - 0.10 / 3) < 1e-9
    assert p95.value == 0.05
    assert mean.n == p95.n == 3
    assert mean.unit == p95.unit == "$"
    assert "1 interview left out: a call's model has no price in config" in mean.note
    # Tokens are known even without a price: 150 per call, cheap and unpriced made two calls
    tokens = metrics["Tokens per interview (mean)"]
    assert tokens.n == 4
    assert tokens.value == (300 + 150 + 150 + 300) / 4


async def test_turn_latency_ends_at_the_last_call_that_made_the_next_question(
    session: AsyncSession,
) -> None:
    user = await add_user(session)
    # Asked, answered at 100, asked a new question, answered at 200, got a follow-up,
    # answered at 300 and the interview wrapped up
    steady = await add_interview(session, user, ended=310)
    session.add_all(
        [turn(steady, idx, when) for idx, when in enumerate([0, 100, 101, 200, 201, 300])]
    )
    session.add_all(
        [
            call("question_gen", 5, interview=steady),  # the first question: no answer before it
            call("followup_decide", 103, interview=steady),
            call("question_gen", 106, interview=steady),  # a topic without a groundable question
            call("question_gen", 108, interview=steady),
            call("followup_decide", 204, interview=steady),  # wrote the follow-up itself
            call("followup_decide", 303, interview=steady),  # no question after it: not a turn
            call("rubric_score", 400, interview=steady),
        ]
    )
    # Answered once, saw the next question, then ended the interview
    ended_early = await add_interview(session, user, ended=150)
    session.add_all([turn(ended_early, idx, when) for idx, when in enumerate([0, 100, 101])])
    session.add_all(
        [
            call("followup_decide", 102, interview=ended_early),
            call("question_gen", 110, interview=ended_early),
            call("rubric_score", 200, interview=ended_early),
        ]
    )
    await session.commit()

    metrics = by_name(await collect(session))

    p50, p95 = metrics["Turn latency (p50)"], metrics["Turn latency (p95)"]
    # Latencies are 8, 4 and 10 seconds
    assert p50.value == 8.0
    assert p95.value == 10.0
    assert p50.n == p95.n == 3
    assert p50.unit == "s"
    assert "answer saved to the last model call" in p50.note


async def test_analysis_time_and_cost_per_repo(session: AsyncSession) -> None:
    user = await add_user(session)
    reanalysed = await add_repo(session, user, "docchat")
    slow = await add_repo(session, user, "shop")
    never_done = await add_repo(session, user, "blog")
    session.add_all(
        [
            job(reanalysed, 0, 30, status="failed"),
            job(reanalysed, 100, 220),
            job(reanalysed, 1000, 1060),  # the latest done job is the one that counts
            job(slow, 0, 300),
            job(never_done, 0, 5, status="failed"),
            call("repo_summarize", 110, repo=reanalysed, cost="0.10"),
            call("repo_summarize", 1010, repo=reanalysed, cost="0.20"),
            call("repo_summarize", 10, repo=slow, cost="0.10"),
            call("repo_summarize", 20, repo=slow, cost=None),
            call("repo_summarize", 1, repo=never_done, cost="1.00"),
        ]
    )
    await session.commit()

    metrics = by_name(await collect(session))

    p50, longest = metrics["Analysis time per repo (p50)"], metrics["Analysis time per repo (max)"]
    assert p50.value == 60.0
    assert longest.value == 300.0
    assert p50.n == longest.n == 2
    cost = metrics["Analysis $ per repo (mean)"]
    assert cost.value is not None
    assert abs(cost.value - 0.30) < 1e-9
    assert cost.n == 1
    assert "1 repo left out" in cost.note
    assert "embeddings are not recorded" in cost.note


async def test_error_rate_counts_failed_attempts(session: AsyncSession) -> None:
    user = await add_user(session)
    interview = await add_interview(session, user)
    session.add_all(
        [
            call("question_gen", 10, interview=interview, ok=False),
            call("question_gen", 11, interview=interview),
            call("followup_decide", 20, interview=interview),
            call("resume_parse", 1),
        ]
    )
    await session.commit()

    rate = by_name(await collect(session))["LLM error rate"]

    assert rate.value == 0.25
    assert rate.n == 4
    assert rate.unit == "%"
    assert "all recorded calls" in rate.note


async def test_interview_ids_narrow_every_interview_metric(session: AsyncSession) -> None:
    user = await add_user(session)
    chosen = await add_interview(session, user)
    other = await add_interview(session, user)
    for interview, cost, ok in [(chosen, "0.02", True), (other, "0.50", False)]:
        session.add_all([turn(interview, idx, when) for idx, when in enumerate([0, 100, 101])])
        session.add_all(
            [
                call("followup_decide", 102, interview=interview, cost=cost, ok=ok),
                call("question_gen", 105 if interview is chosen else 150, interview=interview),
            ]
        )
    await session.commit()

    metrics = by_name(await collect(session, interview_ids=[chosen.id]))

    mean = metrics["$ per interview (mean)"]
    assert mean.value is not None
    assert abs(mean.value - 0.03) < 1e-9
    assert mean.n == 1
    assert metrics["Turn latency (p95)"].value == 5.0
    assert metrics["Turn latency (p95)"].n == 1
    rate = metrics["LLM error rate"]
    assert rate.value == 0.0
    assert rate.n == 2
    assert "selected interviews" in rate.note
