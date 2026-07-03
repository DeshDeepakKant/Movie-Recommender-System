import asyncio
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import create_async_engine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


@pytest.fixture
def alembic_config(empty_database_url: str) -> Config:
    config = Config(ALEMBIC_INI)
    config.attributes["database_url"] = empty_database_url
    return config


async def has_vector_extension(url: str) -> bool:
    engine = create_async_engine(url, poolclass=pool.NullPool)
    async with engine.connect() as conn:
        result = await conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
        return result.scalar() is not None


# Alembic's commands are synchronous and start their own event loop, hence to_thread


async def test_upgrade_enables_pgvector_on_an_empty_database(
    alembic_config: Config, empty_database_url: str
) -> None:
    assert not await has_vector_extension(empty_database_url)
    await asyncio.to_thread(command.upgrade, alembic_config, "head")
    assert await has_vector_extension(empty_database_url)


async def test_migrations_can_be_reversed_and_reapplied(
    alembic_config: Config, empty_database_url: str
) -> None:
    await asyncio.to_thread(command.upgrade, alembic_config, "head")
    await asyncio.to_thread(command.downgrade, alembic_config, "base")
    assert not await has_vector_extension(empty_database_url)
    await asyncio.to_thread(command.upgrade, alembic_config, "head")
    assert await has_vector_extension(empty_database_url)


async def test_models_and_migrations_are_in_sync(alembic_config: Config) -> None:
    await asyncio.to_thread(command.upgrade, alembic_config, "head")
    await asyncio.to_thread(command.check, alembic_config)
