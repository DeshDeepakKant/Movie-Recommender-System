from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy import make_url


class LazyCheckpointer:
    """Opens its pool and creates LangGraph's tables on first use.

    The API can therefore start, and report itself as degraded, while Postgres is down.
    """

    def __init__(self, database_url: str) -> None:
        url = make_url(database_url).set(drivername="postgresql")
        self._pool: AsyncConnectionPool[AsyncConnection[DictRow]] = AsyncConnectionPool(
            url.render_as_string(hide_password=False),
            min_size=0,
            max_size=10,
            open=False,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        self._saver: AsyncPostgresSaver | None = None

    async def get(self) -> AsyncPostgresSaver:
        if self._saver is None:
            await self._pool.open()
            saver = AsyncPostgresSaver(self._pool)
            await saver.setup()
            self._saver = saver
        return self._saver

    async def close(self) -> None:
        await self._pool.close()


@asynccontextmanager
async def open_checkpointer(database_url: str) -> AsyncIterator[Any]:
    lazy = LazyCheckpointer(database_url)
    try:
        yield await lazy.get()
    finally:
        await lazy.close()
