"""Run with: arq app.workers.settings.WorkerSettings"""

from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.db.session import create_session_factory
from app.runtime import build_runtime
from app.services.repo_analyzer.pipeline import analyze
from app.workers import tasks


async def startup(ctx: tasks.Context) -> None:
    settings = Settings()
    ctx["engine"] = create_async_engine(settings.database_url, pool_pre_ping=True)
    ctx["runtime"] = build_runtime(settings, create_session_factory(ctx["engine"]))
    ctx["analyze"] = analyze
    await ctx["runtime"].embeddings.verify_dimension()


async def shutdown(ctx: tasks.Context) -> None:
    await ctx["engine"].dispose()


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        tasks.parse_resume,
        tasks.analyze_repo,
        tasks.score_interview,
    ]
    cron_jobs: ClassVar[list[Any]] = [
        cron(tasks.delete_expired_resumes, hour=3, minute=0),
        cron(tasks.finish_abandoned_interviews, minute=set(range(0, 60, 5))),
    ]
    redis_settings = RedisSettings.from_dsn(Settings().redis_url)
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 2  # analyses are CPU and memory heavy
    job_timeout = 900
    max_tries = 2  # only used when a worker dies mid-job; failures are handled in the tasks
    keep_result = 0  # results live in Postgres
