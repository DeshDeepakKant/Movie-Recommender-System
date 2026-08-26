"""The admin command, request limits and the job that tidies up abandoned interviews."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cli import set_role
from app.core.rate_limit import check_limit
from app.db.models import Interview, Report, Role, User
from app.runtime import Runtime
from app.workers.tasks import finish_abandoned_interviews


async def test_set_role(session: AsyncSession) -> None:
    session.add(User(email="meera@example.com", password_hash="x"))
    await session.commit()
    assert await set_role(session, " Meera@Example.com ", Role.REVIEWER)
    assert (await session.scalars(select(User.role))).one() == Role.REVIEWER
    assert not await set_role(session, "nobody@example.com", Role.ADMIN)


def test_password_guessing_is_slowed_down(client: TestClient) -> None:
    body = {"email": "asha@example.com", "password": "wrong password"}
    responses = [client.post("/api/v1/auth/login", json=body) for _ in range(11)]
    assert [response.status_code for response in responses] == [401] * 10 + [429]
    assert 1 <= int(responses[-1].headers["Retry-After"]) <= 60


async def test_limits_do_not_apply_while_redis_is_down() -> None:
    redis = Redis.from_url("redis://127.0.0.1:1/0")
    await check_limit(redis, "x", "someone", 0, 60)
    await redis.aclose()


async def test_abandoned_interviews_are_closed_and_scored(
    runtime: Runtime, session: AsyncSession
) -> None:
    user = User(email="asha@example.com", password_hash="x")
    session.add(user)
    await session.flush()
    now = datetime.now(UTC)

    def interview(status: str, minutes_ago: int) -> Interview:
        return Interview(
            candidate_id=user.id,
            mode="interview",
            status=status,
            time_limit_s=900,
            token_budget=1,
            project_ids=[],
            project_names=[],
            started_at=now - timedelta(minutes=minutes_ago),
            ended_at=now - timedelta(minutes=minutes_ago) if status == "scoring" else None,
        )

    running, abandoned = interview("active", 20), interview("active", 60)
    just_ended, lost = interview("scoring", 1), interview("scoring", 30)
    session.add_all([running, abandoned, just_ended, lost])
    await session.commit()

    await finish_abandoned_interviews({"runtime": runtime})

    for row in (running, abandoned, just_ended, lost):
        await session.refresh(row)
    assert [row.status for row in (running, abandoned)] == ["active", "done"]
    assert [row.status for row in (just_ended, lost)] == ["scoring", "done"]
    assert abandoned.ended_at == abandoned.started_at + timedelta(minutes=15)  # type: ignore[operator]
    reported = set(await session.scalars(select(Report.interview_id)))
    assert reported == {abandoned.id, lost.id}
