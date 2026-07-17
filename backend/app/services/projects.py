from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Project, Repo, RepoJob
from app.services.jobs import JobQueue
from app.services.repo_analyzer.clone import parse_github_url

# Longer than the worker's own job timeout: past this, the worker must have died
STALE_AFTER = timedelta(minutes=20)


class DuplicateRepoError(Exception):
    pass


class RepoBusyError(Exception):
    pass


class ProjectService:
    def __init__(self, session: AsyncSession, queue: JobQueue) -> None:
        self._session = session
        self._queue = queue

    async def link_repo(self, project: Project, url: str) -> Repo:
        """Raises InvalidRepoUrlError, DuplicateRepoError or RepoBusyError."""
        canonical = parse_github_url(url).url
        if project.repo and project.repo.url == canonical:
            return project.repo
        if project.repo and await self._is_busy(project.repo):
            raise RepoBusyError
        taken = await self._session.scalar(
            select(Repo.id)
            .join(Project)
            .where(Project.user_id == project.user_id, Repo.url == canonical)
        )
        if taken:
            raise DuplicateRepoError
        project.repo = None  # drops the old analysis with it
        await self._session.flush()
        project.repo = Repo(url=canonical)
        for claim in project.claims:
            claim.status, claim.evidence, claim.evidence_chunk_ids = "unverified", [], []
        await self._session.commit()
        await self._session.refresh(project.repo)
        return project.repo

    async def start_analysis(self, repo: Repo) -> None:
        """Queue an analysis, unless one is already under way."""
        # Lock the row, so a double click cannot start two analyses
        await self._session.refresh(repo, with_for_update=True)
        if await self._is_busy(repo):
            await self._session.commit()
            return
        job = RepoJob(repo_id=repo.id, arq_job_id=uuid4().hex)
        self._session.add(job)
        repo.status, repo.stage, repo.error = "queued", None, None
        await self._session.commit()
        try:
            await self._queue.analyze_repo(repo.id, job.arq_job_id)
        except Exception:
            repo.status, repo.error = "failed", "The analysis could not be queued. Try again."
            job.status = "failed"
            await self._session.commit()
            raise

    async def _is_busy(self, repo: Repo) -> bool:
        if repo.status not in ("queued", "running"):
            return False
        latest: UUID | None = await self._session.scalar(
            select(RepoJob.id)
            .where(
                RepoJob.repo_id == repo.id,
                RepoJob.status.in_(("queued", "running")),
                RepoJob.updated_at > datetime.now(UTC) - STALE_AFTER,
            )
            .limit(1)
        )
        return latest is not None
