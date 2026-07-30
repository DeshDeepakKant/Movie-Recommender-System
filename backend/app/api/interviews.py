from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.api.deps import (
    CurrentUser,
    SessionDep,
    SettingsDep,
)
from app.api.schemas import (
    InterviewCreateIn,
    InterviewDetailOut,
    InterviewOut,
    TurnOut,
)
from app.db.models import Interview, Project, Role
from app.services.interview.engine import time_left_s
from app.services.interview.inputs import has_authored_code

router = APIRouter(prefix="/interviews", tags=["interviews"])


def to_out(interview: Interview) -> InterviewOut:
    return InterviewOut.model_validate(
        {
            "id": interview.id,
            "mode": interview.mode,
            "status": interview.status,
            "error": interview.error,
            "time_limit_s": interview.time_limit_s,
            "time_left_s": time_left_s(interview, datetime.now(UTC)),
            "project_names": interview.project_names,
            "topics_covered": interview.topics_covered,
            "topics_total": len(interview.topic_plan),
            "started_at": interview.started_at,
            "ended_at": interview.ended_at,
            "created_at": interview.created_at,
        }
    )


async def get_readable_interview(
    interview_id: UUID, user: CurrentUser, session: SessionDep
) -> Interview:
    """For the candidate who took it, and for reviewers."""
    interview = await session.get(Interview, interview_id)
    reviewing = user.role in (Role.REVIEWER, Role.ADMIN)
    # Practice runs are private to the candidate
    if interview is None or not (
        interview.candidate_id == user.id or (reviewing and interview.mode == "interview")
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview not found")
    return interview


ReadableInterview = Annotated[Interview, Depends(get_readable_interview)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_interview(
    body: InterviewCreateIn, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> InterviewOut:
    ids = list(dict.fromkeys(body.project_ids))
    rows = await session.scalars(
        select(Project).where(Project.id.in_(ids), Project.user_id == user.id)
    )
    projects = {project.id: project for project in rows}
    if len(projects) != len(ids):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    for project in projects.values():
        if project.repo is None or project.repo.status != "done":
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Analyse the repository of “{project.name}” first"
            )
        if not await has_authored_code(session, project.repo.id):
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"No code in “{project.name}” matches your git emails. Add the email you "
                "commit with to your profile, then analyse the repository again.",
            )
    interview = Interview(
        candidate_id=user.id,
        mode=body.mode,
        time_limit_s=body.time_limit_s,
        token_budget=settings.interview_token_budget,
        project_ids=ids,
        project_names=[projects[id_].name for id_ in ids],
    )
    session.add(interview)
    await session.commit()
    return to_out(interview)


@router.get("")
async def list_interviews(user: CurrentUser, session: SessionDep) -> list[InterviewOut]:
    rows: Sequence[Interview] = (
        await session.scalars(
            select(Interview).where(Interview.candidate_id == user.id).order_by(Interview.id.desc())
        )
    ).all()
    return [to_out(interview) for interview in rows]


@router.get("/{interview_id}")
async def get_interview(interview: ReadableInterview, session: SessionDep) -> InterviewDetailOut:
    await session.refresh(interview, ["turns"])
    return InterviewDetailOut(
        **to_out(interview).model_dump(),
        turns=[TurnOut.model_validate(turn) for turn in interview.turns],
    )
