"""Integration tests need Postgres and Redis: run `make up` first."""

import os

import pytest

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
