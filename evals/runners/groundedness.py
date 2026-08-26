"""Are questions about code the candidate wrote, and does every score point at real evidence?"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.db.models import CodeChunk, Interview, Project, Repo, Score, Turn
from app.llm.schemas import Citation, DimensionScore, GeneratedQuestion
from app.services.interview.questions import citation_problems
from app.services.scoring import evidence_problems
from evals.runners.report import Metric

GROUNDED_TARGET = 0.95
EVIDENCE_TARGET = 0.98


def share(passed: int, total: int, name: str, target: float, note: str = "") -> Metric:
    wanted = "100%" if target == 1 else f">= {target:.0%}"
    if total == 0:
        return Metric(name, None, 0, wanted, None, "%", note or "nothing to measure")
    value = passed / total
    return Metric(name, value, total, wanted, value >= target, "%", note)


async def repo_ids(session: AsyncSession, interview_id: UUID) -> list[UUID]:
    interview = await session.get_one(Interview, interview_id)
    rows = await session.scalars(
        select(Repo.id)
        .join(Project, Repo.project_id == Project.id)
        .where(Project.id.in_(interview.project_ids))
    )
    return list(rows)


async def chunks_of(session: AsyncSession, repos: Sequence[UUID]) -> list[CodeChunk]:
    """Only what a citation check needs: not the text, and not the vectors."""
    fields = (CodeChunk.path, CodeChunk.start_line, CodeChunk.end_line, CodeChunk.authored_share)
    rows = await session.scalars(
        select(CodeChunk).options(load_only(*fields)).where(CodeChunk.repo_id.in_(repos))
    )
    return list(rows)


async def written_questions(
    session: AsyncSession, written: Sequence[tuple[UUID | None, GeneratedQuestion]]
) -> Metric:
    """Questions as the model wrote them, before the interview drops the ungrounded ones."""
    grounded = 0
    chunks: dict[UUID, list[CodeChunk]] = {}
    for interview_id, question in written:
        if interview_id is None:
            continue
        if interview_id not in chunks:
            chunks[interview_id] = await chunks_of(session, await repo_ids(session, interview_id))
        grounded += not citation_problems(question.citations, chunks[interview_id])
    return share(
        grounded,
        sum(interview_id is not None for interview_id, _ in written),
        "Groundedness: questions the model wrote",
        GROUNDED_TARGET,
        "before the interview drops ungrounded ones; authored share >= 0.5",
    )


async def asked_questions(session: AsyncSession, interview_ids: Sequence[UUID]) -> Metric:
    """Questions the candidate saw. The interview checks these, so anything below 100% is a bug."""
    grounded = total = 0
    for interview_id in interview_ids:
        chunks = await chunks_of(session, await repo_ids(session, interview_id))
        turns = await session.scalars(
            select(Turn).where(Turn.interview_id == interview_id, Turn.role == "interviewer")
        )
        for turn in turns:
            citations = [Citation.model_validate(raw) for raw in turn.citations]
            total += 1
            grounded += not citation_problems(citations, chunks)
    return share(grounded, total, "Groundedness: questions asked", 1.0)


async def evidence_validity(session: AsyncSession, interview_ids: Sequence[UUID]) -> Metric:
    """AI scores whose quote is word for word in the answer it names, and whose code exists."""
    valid = total = 0
    for interview_id in interview_ids:
        turns = (
            await session.scalars(
                select(Turn).where(Turn.interview_id == interview_id).order_by(Turn.idx)
            )
        ).all()
        scores = await session.scalars(
            select(Score).where(Score.interview_id == interview_id, Score.source == "ai")
        )
        repos = await repo_ids(session, interview_id)
        for score in scores:
            claimed = DimensionScore.model_validate(
                {
                    "dimension": score.dimension,
                    "score": score.score,
                    "confidence": score.confidence,
                    "quote": score.quote,
                    "turn_id": str(score.turn_id) if score.turn_id else "",
                    "code_ref": score.code_ref or "",
                    "rationale": score.rationale,
                }
            )
            total += 1
            valid += not await evidence_problems(session, repos, turns, [claimed])
    return share(
        valid, total, "Evidence validity", EVIDENCE_TARGET, "quote verbatim, code_ref exists"
    )


async def finished_interviews(session: AsyncSession) -> list[UUID]:
    rows = await session.scalars(
        select(Interview.id).where(Interview.status == "done").order_by(Interview.created_at)
    )
    return list(rows)
