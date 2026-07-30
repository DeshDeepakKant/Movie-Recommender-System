from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq.connections import ArqRedis
from fastapi import APIRouter, FastAPI
from redis.asyncio import ConnectionPool
from sqlalchemy.ext.asyncio import create_async_engine

from app.api import auth, config, health, interviews, projects, resumes
from app.core.config import Settings
from app.db.session import create_session_factory
from app.runtime import build_runtime
from app.services.jobs import ArqJobQueue


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        app.state.session_factory = create_session_factory(app.state.engine)
        app.state.runtime = build_runtime(settings, app.state.session_factory)
        # Connects lazily, so the API can start and report "degraded" while Redis is down
        app.state.redis = ArqRedis(ConnectionPool.from_url(settings.redis_url))
        app.state.queue = ArqJobQueue(app.state.redis)
        try:
            yield
        finally:
            await app.state.redis.aclose()
            await app.state.engine.dispose()

    app = FastAPI(title="AI Interviewer", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(health.router)

    api = APIRouter(prefix="/api/v1")
    for module in (auth, config, resumes, projects, interviews):
        api.include_router(module.router)
    app.include_router(api)
    return app
