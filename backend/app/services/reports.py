"""Reading and reviewing reports. Only a person can set a decision."""

from typing import get_args
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.schemas import HumanScoreOut, ReportOut, ScoreOut, SignalOut
from app.db.models import EvalLabel, Interview, Report, Score, Turn, User
from app.llm.schemas import Dimension

DIMENSIONS = get_args(Dimension)


async def build_report(
    session: AsyncSession, report: Report, interview: Interview, *, for_reviewer: bool
) -> ReportOut:
    """What this reader may see. Candidates get the AI's assessment, not the review of it."""
    rows = (await session.scalars(select(Score).where(Score.interview_id == interview.id))).all()
    emails = {
        user.id: user.email
        for user in await session.scalars(
            select(User).where(
                User.id.in_([row.grader_id for row in rows if row.grader_id] + [report.decided_by])
            )
        )
    }
    latest_human: dict[str, Score] = {}
    for row in sorted(rows, key=lambda row: row.updated_at):
        if row.source == "human":
            latest_human[row.dimension] = row

    scores = []
    for row in sorted(rows, key=lambda row: DIMENSIONS.index(row.dimension)):
        if row.source != "ai":
            continue
        human = latest_human.get(row.dimension) if for_reviewer else None
        out = ScoreOut.model_validate(
            {**{f: getattr(row, f) for f in ScoreOut.model_fields if f != "human"}, "human": None}
        )
        if human and human.grader_id:
            out.human = HumanScoreOut(
                score=human.score,
                rationale=human.rationale,
                grader_email=emails.get(human.grader_id, ""),
            )
        scores.append(out)

    stt_used = await session.scalar(
        select(Turn.id).where(Turn.interview_id == interview.id, Turn.spoken).limit(1)
    )
    # A practice run has no reviewer, so its candidate sees everything
    full = for_reviewer or interview.mode == "practice"
    return ReportOut.model_validate(
        {
            "id": report.id,
            "interview_id": interview.id,
            "mode": interview.mode,
            "summary": report.summary,
            "scores": scores,
            "recommendation": report.recommendation if full else None,
            "signals": [SignalOut.model_validate(s) for s in report.signals] if full else None,
            "decision": report.decision if for_reviewer else None,
            "decided_by": emails.get(report.decided_by)
            if for_reviewer and report.decided_by
            else None,
            "stt_used": stt_used is not None,
            "models": report.models if full else None,
            "prompt_versions": report.prompt_versions if full else None,
        }
    )


async def override_score(
    session: AsyncSession, ai_score: Score, reviewer_id: UUID, score: int, rationale: str
) -> None:
    """Add or update this reviewer's grade beside the AI's, and keep it as an eval label."""
    human = await session.scalar(
        select(Score).where(
            Score.interview_id == ai_score.interview_id,
            Score.dimension == ai_score.dimension,
            Score.grader_id == reviewer_id,
        )
    )
    if human is None:
        human = Score(
            interview_id=ai_score.interview_id,
            dimension=ai_score.dimension,
            confidence=1.0,
            source="human",
            grader_id=reviewer_id,
        )
        session.add(human)
    human.score, human.rationale = score, rationale

    label = await session.scalar(
        select(EvalLabel).where(
            EvalLabel.item_type == "score",
            EvalLabel.item_id == ai_score.id,
            EvalLabel.grader_id == reviewer_id,
        )
    )
    if label is None:
        label = EvalLabel(item_type="score", item_id=ai_score.id, grader_id=reviewer_id)
        session.add(label)
    label.labels = {
        "dimension": ai_score.dimension,
        "ai_score": ai_score.score,
        "human_score": score,
    }
    await session.commit()
