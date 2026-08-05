from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, SessionDep, require_role
from app.api.interviews import ReadableInterview
from app.api.schemas import DecisionIn, ReportOut, ReviewerInterviewOut, ScoreOut, ScoreOverrideIn
from app.db.models import Interview, Report, Role, Score, User
from app.services.reports import build_report, override_score

router = APIRouter()

Reviewer = Annotated[User, Depends(require_role(Role.REVIEWER))]
NOT_FOUND = HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")


@router.get("/interviews/{interview_id}/report", tags=["reports"])
async def get_report(
    interview: ReadableInterview, user: CurrentUser, session: SessionDep
) -> ReportOut:
    report = await session.scalar(select(Report).where(Report.interview_id == interview.id))
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The report is not ready yet")
    # A reviewer looking at their own interview is a candidate there
    reviewing = user.role in (Role.REVIEWER, Role.ADMIN) and interview.candidate_id != user.id
    return await build_report(session, report, interview, for_reviewer=reviewing)


async def get_reviewable_report(
    report_id: UUID, reviewer: Reviewer, session: SessionDep
) -> tuple[Report, Interview]:
    report = await session.get(Report, report_id)
    interview = await session.get(Interview, report.interview_id) if report else None
    if report is None or interview is None or interview.mode != "interview":
        raise NOT_FOUND
    if interview.candidate_id == reviewer.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You cannot review your own interview")
    return report, interview


ReviewableReport = Annotated[tuple[Report, Interview], Depends(get_reviewable_report)]


@router.patch("/reports/{report_id}/scores/{score_id}", tags=["reports"])
async def patch_score(
    score_id: UUID,
    body: ScoreOverrideIn,
    target: ReviewableReport,
    reviewer: Reviewer,
    session: SessionDep,
) -> ScoreOut:
    report, interview = target
    score = await session.get(Score, score_id)
    if score is None or score.interview_id != interview.id or score.source != "ai":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Score not found")
    await override_score(session, score, reviewer.id, body.score, body.rationale)
    updated = await build_report(session, report, interview, for_reviewer=True)
    return next(item for item in updated.scores if item.id == score_id)


@router.patch("/reports/{report_id}/decision", tags=["reports"])
async def patch_decision(
    body: DecisionIn, target: ReviewableReport, reviewer: Reviewer, session: SessionDep
) -> ReportOut:
    report, interview = target
    report.decision, report.decided_by = body.decision, reviewer.id
    await session.commit()
    return await build_report(session, report, interview, for_reviewer=True)


@router.get("/reviewer/interviews", tags=["reviewer"])
async def list_reviewer_interviews(
    reviewer: Reviewer, session: SessionDep
) -> list[ReviewerInterviewOut]:
    rows = await session.execute(
        select(Interview, User.email, Report)
        .join(User, Interview.candidate_id == User.id)
        .outerjoin(Report, Report.interview_id == Interview.id)
        .where(Interview.mode == "interview")
        .order_by(Interview.id.desc())
        .limit(200)
    )
    return [
        ReviewerInterviewOut.model_validate(
            {
                "id": interview.id,
                "candidate_email": email,
                "mode": interview.mode,
                "status": interview.status,
                "project_names": interview.project_names,
                "recommendation": report.recommendation if report else None,
                "decision": report.decision if report else None,
                "created_at": interview.created_at,
            }
        )
        for interview, email, report in rows
    ]
