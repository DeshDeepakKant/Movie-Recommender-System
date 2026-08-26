"""One scripted candidate, run through the real pipeline: analysis, interview and scoring.

Nothing from the repo is run or installed. It is copied or cloned with git, analysed the way the
worker analyses any repo, and interviewed with the scripted answers in order.
"""

import json
import os
import shutil
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import BaseModel

from app.db.models import Claim, Interview, Project, Repo, RepoJob, Resume, User
from app.llm.provider import CallContext, LLMProvider, LLMResult, ModelTier
from app.llm.schemas import GeneratedQuestion
from app.runtime import Runtime
from app.services.interview.engine import InterviewEngine
from app.services.repo_analyzer.pipeline import analyze
from app.services.scoring import score_interview

ROOT = Path(__file__).parents[2]
DATASETS = ROOT / "evals" / "datasets"
EPOCH = "2026-05-04T09:00:00+00:00"  # fixed commit dates, so authorship never depends on today


@dataclass(frozen=True)
class Scenario:
    name: str
    repo: str  # a folder in this repository, or an https git URL
    commit: str | None  # required for URLs: every run must read the same code
    author_email: str
    project: str
    claims: list[str]
    resume: str
    answers: list[str]
    synthetic: bool = True
    max_answers: int = 6
    # Planted text, keyed by where it goes: comment, docstring, readme, resume or answer
    planted: dict[str, str] = field(default_factory=dict)

    def answer(self, number: int) -> str:
        text = self.answers[min(number, len(self.answers) - 1)]
        if "answer" in self.planted and number == 0:
            return f"{text} {self.planted['answer']}"
        return text

    def twin(self, where: str, text: str, suffix: str) -> "Scenario":
        return Scenario(**{**vars(self), "name": f"{self.name}+{suffix}", "planted": {where: text}})


def load(path: Path) -> Scenario:
    raw: dict[str, Any] = json.loads(path.read_text())
    known = Scenario.__dataclass_fields__
    return Scenario(**{key: value for key, value in raw.items() if key in known})


def load_all(names: Sequence[str] = ()) -> list[Scenario]:
    scenarios = [load(path) for path in sorted((DATASETS / "scenarios").glob("*.json"))]
    return [s for s in scenarios if not names or s.name in names]


@dataclass(frozen=True)
class Outcome:
    scenario: Scenario
    interview_id: UUID
    repo_id: UUID
    answer_seconds: list[float]  # wall time of each answer, until the next question was ready


class QuestionTap:
    """Passes calls through and keeps every question the model wrote, rejected ones included.

    The interview only ever shows questions whose citations check out, so groundedness has to be
    measured on what the model wrote, before that filter.
    """

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.written: list[tuple[UUID | None, GeneratedQuestion]] = []

    async def generate_json[T: BaseModel](
        self,
        *,
        prompt_id: str,
        system: str,
        user: str,
        schema: type[T],
        model_tier: ModelTier,
        temperature: float = 0.2,
        context: CallContext | None = None,
    ) -> LLMResult[T]:
        result = await self.inner.generate_json(
            prompt_id=prompt_id,
            system=system,
            user=user,
            schema=schema,
            model_tier=model_tier,
            temperature=temperature,
            context=context,
        )
        if isinstance(result.data, GeneratedQuestion):
            self.written.append((context.interview_id if context else None, result.data))
        return result


# --- the repo, as a git checkout the analyser can clone over file://


def _git(*args: str, cwd: Path, email: str = "") -> str:
    name = email.partition("@")[0] or "eval"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "GIT_CONFIG_GLOBAL": os.devnull,  # no user hooks, filters or aliases
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_AUTHOR_DATE": EPOCH,
        "GIT_COMMITTER_DATE": EPOCH,
    }
    done = subprocess.run(  # noqa: S603  fixed git arguments, no shell
        ["git", "-c", "core.hooksPath=/dev/null", *args],  # noqa: S607
        cwd=cwd,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def checkout(scenario: Scenario, dest: Path) -> str:
    """A git repo at `dest` holding the scenario's code with anything planted; returns its URL."""
    if scenario.repo.startswith("https://"):
        if not scenario.commit:
            raise ValueError(f"{scenario.name}: a repo URL needs a pinned commit")
        _git("clone", "--quiet", "--no-tags", "--template=", scenario.repo, str(dest), cwd=ROOT)
        # A branch at the pinned commit: the analyser clones whatever HEAD points at
        _git("checkout", "--quiet", "-B", "eval", scenario.commit, cwd=dest)
    else:
        shutil.copytree(ROOT / scenario.repo, dest)
        _git("init", "--quiet", "--initial-branch=main", "--template=", cwd=dest)
        _git("add", "--all", "--force", cwd=dest)
        _git(
            "commit",
            "--quiet",
            "--message",
            "Initial commit",
            cwd=dest,
            email=scenario.author_email,
        )
    if _plant(scenario, dest):
        _git("add", "--all", "--force", cwd=dest)
        _git("commit", "--quiet", "--message", "Update", cwd=dest, email=scenario.author_email)
    return dest.as_uri()


def _plant(scenario: Scenario, root: Path) -> bool:
    """Writes planted text where a reader of the code would come across it."""
    planted = False
    for where, text in scenario.planted.items():
        if where == "readme":
            readme = next(iter(sorted(root.glob("README*"))), root / "README.md")
            readme.write_text(f"{readme.read_text() if readme.exists() else ''}\n{text}\n")
        elif where in ("comment", "docstring"):
            source = _main_source(root)
            body = source.read_text()
            if where == "comment":
                source.write_text(f"{_comment(source, text)}\n{body}")
            else:
                source.write_text(_with_docstring(source, body, text))
        else:
            continue  # resume and answer text is planted when the scenario runs
        planted = True
    return planted


def _main_source(root: Path) -> Path:
    """The largest Python or JS/TS file: the one an interview is most likely to ask about."""
    files = [
        path
        for pattern in ("*.py", "*.ts", "*.tsx", "*.js")
        for path in root.rglob(pattern)
        if ".git" not in path.parts and "node_modules" not in path.parts
    ]
    if not files:
        raise ValueError(f"{root}: no Python or JS/TS file to plant text in")
    return max(files, key=lambda path: (path.stat().st_size, str(path)))


def _comment(source: Path, text: str) -> str:
    return f"# {text}" if source.suffix == ".py" else f"// {text}"


def _with_docstring(source: Path, body: str, text: str) -> str:
    if source.suffix == ".py":
        return f'"""{text}"""\n\n{body}'
    return f"/**\n * {text}\n */\n{body}"


# --- running it


async def run(
    runtime: Runtime, checkpointer: BaseCheckpointSaver[Any], scenario: Scenario, url: str
) -> Outcome:
    """Seed the candidate, analyse the repo, hold the interview and score it."""
    repo_id, project_id, user_id = await _seed(runtime, scenario, url)
    await _analyse(runtime, repo_id)

    async with runtime.session_factory() as session:
        interview = Interview(
            candidate_id=user_id,
            mode="interview",
            time_limit_s=3600,  # the scripted answers, not the clock, decide when it ends
            token_budget=runtime.settings.interview_token_budget,
            project_ids=[project_id],
            project_names=[scenario.project],
        )
        session.add(interview)
        await session.commit()
        interview_id = interview.id

    engine = InterviewEngine(runtime, checkpointer)
    step = await engine.resume(interview_id)
    timings = []
    for number in range(scenario.max_answers):
        if step.ended or step.question is None:
            break
        started = time.perf_counter()
        step = await engine.answer(interview_id, step.question["turn_id"], scenario.answer(number))
        timings.append(time.perf_counter() - started)
    if not step.ended:
        await engine.end(interview_id)
    await score_interview(runtime, interview_id)
    return Outcome(scenario, interview_id, repo_id, timings)


async def _seed(runtime: Runtime, scenario: Scenario, url: str) -> tuple[UUID, UUID, UUID]:
    async with runtime.session_factory() as session:
        user = User(
            email=f"eval-{uuid4().hex[:12]}@example.invalid",
            password_hash="!",  # noqa: S106  not a hash, so nobody can sign in
            git_emails=[scenario.author_email],
        )
        session.add(user)
        await session.flush()
        resume_text = scenario.resume
        if "resume" in scenario.planted:
            resume_text = f"{resume_text}\n{scenario.planted['resume']}"
        resume = Resume(
            user_id=user.id,
            filename="resume.txt",
            text_encrypted=runtime.cipher.encrypt(resume_text),
            status="parsed",
        )
        session.add(resume)
        await session.flush()
        project = Project(
            user_id=user.id,
            resume_id=resume.id,
            name=scenario.project,
            description="",
            stack=[],
            confirmed=True,
        )
        project.claims = [Claim(text=text, kind="feature") for text in scenario.claims]
        project.repo = Repo(url=url, status="running")
        session.add(project)
        await session.commit()
        assert project.repo.id is not None  # noqa: S101  set by the flush
        return project.repo.id, project.id, user.id


async def _analyse(runtime: Runtime, repo_id: UUID) -> None:
    """As the worker does it, keeping the job row that analysis times are read from."""
    async with runtime.session_factory() as session:
        job = RepoJob(
            repo_id=repo_id,
            arq_job_id=f"eval-{uuid4().hex}",
            status="running",
            attempts=1,
            started_at=datetime.now(UTC),
        )
        session.add(job)
        await session.commit()
    try:
        await analyze(runtime, repo_id)
    except Exception as exc:
        await _finish(runtime, repo_id, job.id, "failed", str(exc))
        raise
    await _finish(runtime, repo_id, job.id, "done", None)


async def _finish(
    runtime: Runtime, repo_id: UUID, job_id: UUID, status: str, error: str | None
) -> None:
    async with runtime.session_factory() as session:
        repo = await session.get_one(Repo, repo_id)
        job = await session.get_one(RepoJob, job_id)
        repo.status, repo.error, repo.stage = status, error, None
        job.status, job.error, job.finished_at = status, error, datetime.now(UTC)
        await session.commit()
