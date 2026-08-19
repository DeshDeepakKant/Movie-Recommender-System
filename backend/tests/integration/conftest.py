"""Integration tests need Postgres and Redis: run `make up` first."""

import asyncio
import os
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from arq import Worker
from arq.connections import RedisSettings
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from sqlalchemy import make_url, pool, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.core.config import Settings
from app.db.models import User
from app.db.session import create_session_factory
from app.llm.fake import FakeLLMProvider
from app.llm.recorder import DbCallRecorder
from app.main import create_app
from app.runtime import Runtime, build_runtime
from app.workers import tasks
from app.workers.tasks import Analyzer
from tests.support.seed import Seeded, seed_project

# Defaults match docker-compose.yml and the CI service containers
SERVER_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://interviewer:interviewer@127.0.0.1:5433/interviewer"
)
REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6380/1")
PASSWORD = "correct horse battery"


@asynccontextmanager
async def temporary_database() -> AsyncIterator[str]:
    """A brand new database, dropped afterwards, so tests never touch the dev data."""
    name = f"test_{uuid4().hex}"
    admin = create_async_engine(SERVER_URL, isolation_level="AUTOCOMMIT", poolclass=pool.NullPool)
    async with admin.connect() as conn:
        await conn.execute(text(f"CREATE DATABASE {name}"))
    try:
        yield make_url(SERVER_URL).set(database=name).render_as_string(hide_password=False)
    finally:
        async with admin.connect() as conn:
            await conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        await admin.dispose()


def alembic_config_for(url: str) -> Config:
    config = Config(Path(__file__).resolve().parents[2] / "alembic.ini")
    config.attributes["database_url"] = url
    return config


@pytest.fixture
async def empty_database_url() -> AsyncIterator[str]:
    async with temporary_database() as url:
        yield url


@pytest.fixture(scope="session")
def migrated_database_url() -> Iterator[str]:
    """One migrated database for the whole run; `settings` empties it between tests."""
    with asyncio.Runner() as runner:
        database = temporary_database()
        url = runner.run(database.__aenter__())
        try:
            command.upgrade(alembic_config_for(url), "head")
            yield url
        finally:
            runner.run(database.__aexit__(None, None, None))


@pytest.fixture
async def engine(migrated_database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(migrated_database_url, poolclass=pool.NullPool)
    yield engine
    async with engine.begin() as conn:
        # Includes LangGraph's checkpoint tables, which are not in our metadata
        tables = await conn.scalars(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename NOT IN ('alembic_version', 'checkpoint_migrations')"
            )
        )
        await conn.execute(text(f"TRUNCATE {', '.join(tables)} CASCADE"))
    await engine.dispose()


@pytest.fixture
async def session(engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    async with create_session_factory(engine)() as session:
        yield session


@pytest.fixture
def settings(
    make_settings: Callable[..., Settings], migrated_database_url: str, engine: AsyncEngine
) -> Settings:
    return make_settings(database_url=migrated_database_url, redis_url=REDIS_URL)


@pytest.fixture
def empty_redis() -> Iterator[None]:
    """Jobs, locks and request limits from one test must not reach the next."""

    async def flush() -> None:
        redis = Redis.from_url(REDIS_URL)
        await redis.flushdb()  # REDIS_URL points at a database used only by these tests
        await redis.aclose()

    asyncio.run(flush())
    yield
    asyncio.run(flush())


@pytest.fixture
def client(settings: Settings, empty_redis: None) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as client:
        yield client


@pytest.fixture
def sign_in(client: TestClient, migrated_database_url: str) -> Callable[..., dict[str, str]]:
    """Create a user with the given role and return their auth headers."""

    async def set_role(email: str, role: str) -> None:
        engine = create_async_engine(migrated_database_url, poolclass=pool.NullPool)
        async with engine.begin() as conn:
            await conn.execute(update(User).where(User.email == email).values(role=role))
        await engine.dispose()

    def factory(email: str = "asha@example.com", role: str = "candidate") -> dict[str, str]:
        credentials = {"email": email, "password": PASSWORD}
        assert client.post("/api/v1/auth/register", json=credentials).status_code == 201
        if role != "candidate":
            asyncio.run(set_role(email, role))
        tokens = client.post("/api/v1/auth/login", json=credentials).json()
        return {"Authorization": f"Bearer {tokens['access_token']}"}

    return factory


@pytest.fixture
async def runtime(settings: Settings, engine: AsyncEngine) -> Runtime:
    return build_runtime(settings, create_session_factory(engine))


@pytest.fixture
def run_jobs(settings: Settings, empty_redis: None) -> Callable[..., None]:
    """Process everything in the queue, like the worker container would, then stop."""

    async def process(analyze: Analyzer | None, replies: dict[str, Any] | None) -> None:
        engine = create_async_engine(settings.database_url, poolclass=pool.NullPool)
        runtime = build_runtime(settings, create_session_factory(engine))
        if replies is not None:
            recorder = DbCallRecorder(runtime.session_factory)
            runtime = replace(runtime, llm=FakeLLMProvider(replies, recorder))
        worker = Worker(
            functions=[tasks.parse_resume, tasks.analyze_repo, tasks.score_interview],
            redis_settings=RedisSettings.from_dsn(settings.redis_url),
            ctx={"runtime": runtime, "analyze": analyze},
            burst=True,
            poll_delay=0,
            handle_signals=False,
        )
        await worker.main()
        await worker.close()
        await engine.dispose()

    def run(analyze: Analyzer | None = None, replies: dict[str, Any] | None = None) -> None:
        asyncio.run(process(analyze, replies))

    return run


@pytest.fixture
def seed(settings: Settings) -> Callable[..., Seeded]:
    """seed_project for tests that are not async."""

    def run(email: str = "asha@example.com", **options: Any) -> Seeded:
        async def insert() -> Seeded:
            engine = create_async_engine(settings.database_url, poolclass=pool.NullPool)
            async with create_session_factory(engine)() as session:
                seeded = await seed_project(session, email, **options)
            await engine.dispose()
            return seeded

        return asyncio.run(insert())

    return run


@pytest.fixture
def use_llm(client: TestClient) -> Callable[[FakeLLMProvider], None]:
    """Swap the model the running app talks to. Its calls are logged like real ones."""

    def swap(llm: FakeLLMProvider) -> None:
        app = client.app
        llm.recorder = DbCallRecorder(app.state.session_factory)  # type: ignore[attr-defined]
        app.state.runtime = replace(app.state.runtime, llm=llm)  # type: ignore[attr-defined]

    return swap
