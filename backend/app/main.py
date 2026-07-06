from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import create_async_engine

from app.api import health
from app.core.config import Settings
from app.db.session import create_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = create_async_engine(config.database_url, pool_pre_ping=True)
        app.state.session_factory = create_session_factory(app.state.engine)
        app.state.redis = Redis.from_url(config.redis_url)
        try:
            yield
        finally:
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(title="AI Interviewer", lifespan=lifespan)
    app.include_router(health.router)
    return app
