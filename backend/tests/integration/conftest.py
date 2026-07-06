"""Integration tests need Postgres and Redis: run `make up` first."""

import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from sqlalchemy import make_url, pool, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings


@pytest.fixture(scope="session")
def settings() -> Settings:
    """Defaults match docker-compose.yml; CI overrides them through TEST_* variables."""
    return Settings(
        database_url=os.environ.get(
            "TEST_DATABASE_URL",
            "postgresql+asyncpg://interviewer:interviewer@127.0.0.1:5433/interviewer",
        ),
        redis_url=os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6380/0"),
    )


@pytest.fixture
async def empty_database_url(settings: Settings) -> AsyncIterator[str]:
    """A brand new database, dropped afterwards, so tests never touch the dev data."""
    name = f"test_{uuid4().hex}"
    admin = create_async_engine(
        settings.database_url, isolation_level="AUTOCOMMIT", poolclass=pool.NullPool
    )
    async with admin.connect() as conn:
        await conn.execute(text(f"CREATE DATABASE {name}"))
    try:
        url = make_url(settings.database_url).set(database=name)
        yield url.render_as_string(hide_password=False)
    finally:
        async with admin.connect() as conn:
            await conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        await admin.dispose()
