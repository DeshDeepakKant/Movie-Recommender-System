import asyncio
from collections.abc import Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy import select

from app.api.deps import CurrentUser, QueueDep, RuntimeDep, SessionDep, limit_by_user
from app.api.schemas import ResumeOut
from app.db.models import Resume
from app.services.pdf import UnreadablePdfError, extract_text

router = APIRouter(prefix="/resumes", tags=["resumes"])

MAX_BYTES = 5 * 1024 * 1024


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ResumeOut,
    dependencies=[Depends(limit_by_user("resumes", 10, 3600))],
)
async def upload_resume(
    file: UploadFile, user: CurrentUser, session: SessionDep, queue: QueueDep, runtime: RuntimeDep
) -> Resume:
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The file is larger than 5 MB")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF file")
    try:
        text = await asyncio.to_thread(extract_text, data)
    except UnreadablePdfError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc

    resume = Resume(
        user_id=user.id,
        filename=(file.filename or "resume.pdf")[-255:],
        text_encrypted=runtime.cipher.encrypt(text),
    )
    session.add(resume)
    await session.commit()
    await queue.parse_resume(resume.id)
    return resume


@router.get("", response_model=list[ResumeOut])
async def list_resumes(user: CurrentUser, session: SessionDep) -> Sequence[Resume]:
    query = select(Resume).where(Resume.user_id == user.id).order_by(Resume.id.desc())
    return (await session.scalars(query)).all()


@router.get("/{resume_id}", response_model=ResumeOut)
async def get_resume(resume_id: UUID, user: CurrentUser, session: SessionDep) -> Resume:
    resume = await session.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Resume not found")
    return resume
