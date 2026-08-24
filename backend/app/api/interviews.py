import asyncio
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CurrentUser,
    EngineDep,
    QueueDep,
    SessionDep,
    SettingsDep,
    limit_by_user,
)
from app.api.schemas import (
    AnswerMessage,
    AuthMessage,
    EndedMessage,
    EndMessage,
    ErrorMessage,
    FeedbackMessage,
    InterviewCreateIn,
    InterviewDetailOut,
    InterviewOut,
    QuestionMessage,
    StatusMessage,
    TurnOut,
)
from app.core.security import InvalidTokenError, read_token
from app.db.models import Interview, Project, Role, User
from app.llm.provider import LLMError
from app.services.interview.engine import InterviewEngine, Step, time_left_s
from app.services.interview.inputs import has_authored_code
from app.services.jobs import JobQueue

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/interviews", tags=["interviews"])

AUTH_TIMEOUT_S = 10
LOCK_TIMEOUT_S = 300  # longer than any single engine step
CLIENT_MESSAGE: TypeAdapter[AnswerMessage | EndMessage] = TypeAdapter(AnswerMessage | EndMessage)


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


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_by_user("interviews", 10, 3600))],
)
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


@router.post("/{interview_id}/end")
async def end_interview(
    interview: ReadableInterview,
    user: CurrentUser,
    session: SessionDep,
    engine: EngineDep,
    queue: QueueDep,
) -> InterviewOut:
    if interview.candidate_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Interview not found")
    if interview.status in ("created", "active"):
        await engine.end(interview.id)
        await queue.score_interview(interview.id)
        await session.refresh(interview)
    return to_out(interview)


@router.websocket("/{interview_id}/ws")
async def interview_socket(websocket: WebSocket, interview_id: UUID) -> None:
    await websocket.accept()
    app = websocket.app
    async with app.state.session_factory() as session:
        interview = await _authenticate(websocket, session, interview_id)
    if interview is None:
        return
    lazy_engine = app.state.interview_engine
    connection = _Connection(websocket, interview_id, await lazy_engine(), app.state)
    try:
        await connection.run()
    except WebSocketDisconnect:
        pass  # the interview is checkpointed; the candidate can reconnect


async def _authenticate(
    websocket: WebSocket, session: AsyncSession, interview_id: UUID
) -> Interview | None:
    """The token travels in the first message, because URLs end up in access logs."""
    try:
        async with asyncio.timeout(AUTH_TIMEOUT_S):
            message = AuthMessage.model_validate_json(await websocket.receive_text())
        user_id = read_token(message.token, "access", websocket.app.state.settings)
    except (TimeoutError, ValidationError, InvalidTokenError):
        await _send(websocket, ErrorMessage(code="unauthorized", message="Please sign in again."))
        await websocket.close(status.WS_1008_POLICY_VIOLATION)
        return None
    except WebSocketDisconnect:
        return None
    interview = await session.get(Interview, interview_id)
    if (
        interview is None
        or interview.candidate_id != user_id
        or not await session.get(User, user_id)
    ):
        await _send(websocket, ErrorMessage(code="not_found", message="Interview not found."))
        await websocket.close(status.WS_1008_POLICY_VIOLATION)
        return None
    return interview


async def _send(websocket: WebSocket, message: BaseModel) -> None:
    await websocket.send_text(message.model_dump_json())


class _Connection:
    """One browser tab taking part in one interview."""

    def __init__(
        self, websocket: WebSocket, interview_id: UUID, engine: InterviewEngine, state: Any
    ) -> None:
        self._websocket = websocket
        self._id = interview_id
        self._engine = engine
        self._state = state

    async def run(self) -> None:
        step = await self._advance(None)
        while step is None or not step.ended:
            message = await self._receive()
            if message is not None:
                step = await self._advance(message) or step
        await _send(
            self._websocket, EndedMessage(report_url=f"/api/v1/interviews/{self._id}/report")
        )
        await self._websocket.close()

    async def _receive(self) -> AnswerMessage | EndMessage | None:
        """The next valid message, or the end of the interview once its time is up."""
        interview = await self._load()
        try:
            async with asyncio.timeout(time_left_s(interview, datetime.now(UTC))):
                raw = await self._websocket.receive_text()
        except TimeoutError:
            return EndMessage(type="end")
        try:
            return CLIENT_MESSAGE.validate_json(raw)
        except ValidationError:
            await _send(
                self._websocket,
                ErrorMessage(code="bad_message", message="That message was not understood."),
            )
            return None

    async def _advance(self, message: AnswerMessage | EndMessage | None) -> Step | None:
        """Run the engine, then tell the client where things stand. None if the AI failed."""
        try:
            # One step at a time per interview, even with two tabs open
            async with self._state.redis.lock(f"interview:{self._id}", timeout=LOCK_TIMEOUT_S):
                interview = await self._load()
                if interview.status not in ("created", "active"):
                    return Step(question=None, feedback=None, ended=True)
                if isinstance(message, AnswerMessage):
                    step = await self._engine.answer(
                        self._id,
                        str(message.turn_id),
                        message.text,
                        spoken=message.spoken,
                        stt_confidence=message.stt_confidence,
                    )
                elif message is not None:
                    step = await self._engine.end(self._id)
                else:
                    step = await self._engine.resume(self._id)
        except LLMError:
            logger.exception("interview %s: the AI failed", self._id)
            text = (
                "The AI did not respond. Your answer is saved. Send it again to continue."
                if isinstance(message, AnswerMessage)
                else "The AI did not respond. Reload the page to try again."
            )
            await _send(self._websocket, ErrorMessage(code="ai_unavailable", message=text))
            return None
        if step.ended:
            queue: JobQueue = self._state.queue
            await queue.score_interview(self._id)
        await self._report(step, is_answer=isinstance(message, AnswerMessage))
        return step

    async def _report(self, step: Step, *, is_answer: bool) -> None:
        interview = await self._load()
        if is_answer and step.feedback and interview.mode == "practice":
            await _send(self._websocket, FeedbackMessage.model_validate(step.feedback))
        await _send(
            self._websocket,
            StatusMessage(
                time_left_s=time_left_s(interview, datetime.now(UTC)),
                topics_covered=interview.topics_covered,
                topics_total=len(interview.topic_plan),
            ),
        )
        if step.question:
            await _send(self._websocket, QuestionMessage.model_validate(step.question))

    async def _load(self) -> Interview:
        async with self._state.session_factory() as session:
            interview: Interview = await session.get_one(Interview, self._id)
            return interview
