"""What the API may ask the worker to do."""

from typing import Protocol
from uuid import UUID, uuid4

from arq.connections import ArqRedis


class JobQueue(Protocol):
    async def parse_resume(self, resume_id: UUID) -> None: ...

    async def analyze_repo(self, repo_id: UUID, job_id: str) -> None: ...

    async def score_interview(self, interview_id: UUID) -> None: ...


class ArqJobQueue:
    def __init__(self, redis: ArqRedis) -> None:
        self._redis = redis

    async def parse_resume(self, resume_id: UUID) -> None:
        await self._redis.enqueue_job("parse_resume", str(resume_id), _job_id=uuid4().hex)

    async def analyze_repo(self, repo_id: UUID, job_id: str) -> None:
        await self._redis.enqueue_job("analyze_repo", str(repo_id), _job_id=job_id)

    async def score_interview(self, interview_id: UUID) -> None:
        await self._redis.enqueue_job("score_interview", str(interview_id), _job_id=uuid4().hex)
