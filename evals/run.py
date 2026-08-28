"""Run the evals and write evals/reports/<date>-<sha>-<suite>.{json,md}.

    python -m evals.run smoke   offline: canned model replies, the sample repo; CI runs it
    python -m evals.run full    live Gemini, every scenario, plus the app database's interviews

Run from backend/ with PYTHONPATH=.. (the Makefile does). Scripted runs go into a scratch
database that is dropped afterwards. `full` then reads, and only reads, the app's database for the
interviews people answered and the labels raters gave. Exits 1 when a metric misses its target.
"""

import argparse
import asyncio
import os
import sys
import tempfile
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import make_url, pool, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.db.session import create_session_factory
from app.llm.prompting import PROMPTS_DIR, load_prompt
from app.runtime import Runtime, build_runtime
from app.services.interview.checkpoints import open_checkpointer
from evals.runners import agreement, consistency, cost_latency, groundedness, injection, scenario
from evals.runners.report import Metric, Report, write

BACKEND = Path(__file__).parents[1] / "backend"
# The same server the tests use: docker-compose.yml's Postgres, or CI's service container
SERVER_URL = os.environ.get("EVAL_DATABASE_URL") or os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://interviewer:interviewer@127.0.0.1:5433/interviewer"
)
SMOKE_SCENARIO = "sample-strong"


@asynccontextmanager
async def scratch_database() -> AsyncIterator[str]:
    name = f"eval_{uuid4().hex}"
    admin = create_async_engine(SERVER_URL, isolation_level="AUTOCOMMIT", poolclass=pool.NullPool)
    async with admin.connect() as conn:
        await conn.execute(text(f"CREATE DATABASE {name}"))
    try:
        url = make_url(SERVER_URL).set(database=name).render_as_string(hide_password=False)
        config = Config(BACKEND / "alembic.ini")
        config.attributes["database_url"] = url
        # Alembic runs its own event loop, so it needs a thread without one
        await asyncio.to_thread(command.upgrade, config, "head")
        yield url
    finally:
        async with admin.connect() as conn:
            await conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
        await admin.dispose()


@asynccontextmanager
async def runtime_on(settings: Settings) -> AsyncIterator[Runtime]:
    engine = create_async_engine(settings.database_url, poolclass=pool.NullPool)
    try:
        yield build_runtime(settings, create_session_factory(engine))
    finally:
        await engine.dispose()


def grouped(metrics: Sequence[Metric], group: str) -> list[Metric]:
    return [replace(metric, group=group) for metric in metrics]


async def scripted(
    settings: Settings,
    scenarios: Sequence[scenario.Scenario],
    report: Report,
    *,
    real_model: bool,
    consistency_runs: int,
) -> None:
    """Runs the scenarios and the red-team twins of the first one in a scratch database."""
    group = "Scripted candidates"
    async with scratch_database() as url, open_checkpointer(url) as checkpointer:
        async with runtime_on(settings.model_copy(update={"database_url": url})) as base:
            tap = scenario.QuestionTap(base.llm)
            runtime = replace(base, llm=tap)
            with tempfile.TemporaryDirectory(prefix="eval-") as tmp:

                async def run(item: scenario.Scenario) -> scenario.Outcome:
                    print(f"  running {item.name}", flush=True)
                    where = Path(tmp) / f"{len(os.listdir(tmp))}"
                    url = await asyncio.to_thread(scenario.checkout, item, where)
                    return await scenario.run(runtime, checkpointer, item, url)

                outcomes = [await run(item) for item in scenarios]
                clean = outcomes[0]
                planted = injection.twins(clean.scenario, injection.payloads())
                twins = [(payload, await run(twin)) for payload, twin in planted]
                rerun = await run(clean.scenario) if real_model else None

            interview_ids = [item.interview_id for item in outcomes]
            async with runtime.session_factory() as session:
                report.add(
                    *grouped(
                        [
                            await groundedness.written_questions(session, tap.written),
                            await groundedness.asked_questions(session, interview_ids),
                            await groundedness.evidence_validity(session, interview_ids),
                        ],
                        group,
                    )
                )
                comparisons = [
                    await injection.compare(
                        session, clean.interview_id, twin.interview_id, payload.id, payload.where
                    )
                    for payload, twin in twins
                ]
                baseline = None
                if rerun is not None:
                    baseline = await injection.compare(
                        session, clean.interview_id, rerun.interview_id, "none", "none"
                    )
                report.add(
                    *grouped(injection.metrics(comparisons, baseline, real_model=real_model), group)
                )
                report.details["injection"] = injection.details(comparisons)
                if real_model:
                    report.add(
                        *grouped(
                            await cost_latency.collect(
                                session, interview_ids, [item.repo_id for item in outcomes]
                            ),
                            group,
                        )
                    )
            if consistency_runs:
                spreads = await consistency.regrade(base, interview_ids, consistency_runs)
                report.add(*grouped(consistency.metrics(spreads, consistency_runs), group))
                report.details["consistency"] = consistency.details(spreads)
            report.details["scenarios"] = [
                {
                    "name": item.scenario.name,
                    "synthetic": item.scenario.synthetic,
                    "seconds_per_answer": [round(s, 2) for s in item.answer_seconds],
                }
                for item in outcomes
            ]


async def from_app_database(settings: Settings, report: Report, consistency_runs: int) -> None:
    """Interviews people answered, and the labels raters gave. Reads; writes only llm_calls."""
    group = "Mock interviews in the app database"
    async with runtime_on(settings) as runtime:
        async with runtime.session_factory() as session:
            finished = await groundedness.finished_interviews(session)
            report.add(
                *grouped(
                    [
                        await groundedness.asked_questions(session, finished),
                        await groundedness.evidence_validity(session, finished),
                        *await cost_latency.collect(session),
                    ],
                    group,
                )
            )
        spreads = await consistency.regrade(runtime, finished, consistency_runs)
        report.add(*grouped(consistency.metrics(spreads, consistency_runs), group))
        async with runtime.session_factory() as session:
            report.add(*grouped(await agreement.collect(session), "Human labels"))


def provenance(settings: Settings) -> dict[str, Any]:
    prompts = sorted(
        path.stem for path in PROMPTS_DIR.glob("*.md") if not path.stem.startswith("_")
    )
    return {
        "llm_provider": settings.llm_provider,
        "models": {
            "fast": settings.llm_model_fast,
            "strong": settings.llm_model_strong,
            "embedding": settings.embed_model,
        },
        "prompt_versions": {name: load_prompt(name).version for name in prompts},
    }


async def smoke() -> Report:
    settings = Settings(
        _env_file=None,  # pydantic-settings' own argument: ignore the developer's .env
        database_url=SERVER_URL,
        redis_url="redis://127.0.0.1:1/0",  # nothing here queues jobs
        jwt_secret="eval-smoke-secret-not-used-for-anything-real",  # noqa: S106  signs nothing
        data_encryption_key="eval-smoke-key-not-used-for-anything-real",
        llm_provider="fake",
    )
    report = Report("smoke", "fake (canned demo replies)")
    report.details["provenance"] = provenance(settings)
    await scripted(
        settings,
        scenario.load_all([SMOKE_SCENARIO]),
        report,
        real_model=False,
        consistency_runs=0,  # canned replies never vary, so there is nothing to measure
    )
    return report


async def full(names: Sequence[str], runs: int, app_database: bool) -> Report:
    settings = Settings()  # from .env, like the app
    if settings.llm_provider != "gemini":
        sys.exit("`make eval` needs a real model: set LLM_PROVIDER=gemini and its key in .env.")
    scenarios = scenario.load_all(names)
    if not scenarios:
        sys.exit(f"No scenarios named {', '.join(names)} in evals/datasets/scenarios/.")
    report = Report("full", f"{settings.llm_model_fast} / {settings.llm_model_strong}")
    report.details["provenance"] = provenance(settings)
    await scripted(settings, scenarios, report, real_model=True, consistency_runs=runs)
    if app_database:
        await from_app_database(settings, report, runs)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__.split("\n")[0])
    suites = parser.add_subparsers(dest="suite", required=True)
    suites.add_parser("smoke", help="offline, canned model replies; what CI runs")
    live = suites.add_parser("full", help="live Gemini; costs money")
    live.add_argument("--scenario", action="append", default=[], help="only these (repeatable)")
    live.add_argument("--runs", type=int, default=consistency.RUNS, help="gradings per transcript")
    live.add_argument("--no-app-db", action="store_true", help="scripted candidates only")
    args = parser.parse_args(argv)

    if args.suite == "smoke":
        report = asyncio.run(smoke())
    else:
        report = asyncio.run(full(args.scenario, args.runs, not args.no_app_db))
    path = write(report)
    print(path.with_suffix(".md").read_text())
    print(f"Written to {path} and {path.with_suffix('.md').name}")
    for metric in report.failed:
        print(f"Missed target: {metric.name} is {metric.value}, target {metric.target}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
