from fastapi import APIRouter, status
from sqlalchemy import delete, select

from app.api.deps import CheckpointerDep, CurrentUser, SessionDep
from app.db.models import Interview, Project, Resume

router = APIRouter(prefix="/me", tags=["me"])


@router.delete("/data", status_code=status.HTTP_204_NO_CONTENT)
async def delete_my_data(
    user: CurrentUser, session: SessionDep, checkpointer: CheckpointerDep
) -> None:
    """Deletes resumes, projects, code indexes, interviews and reports. The account stays."""
    interviews = await session.scalars(
        select(Interview.id).where(Interview.candidate_id == user.id)
    )
    for interview_id in interviews:
        # LangGraph's own tables hold the answers too
        await (await checkpointer.get()).adelete_thread(str(interview_id))
    for model, owner in (
        (Interview, Interview.candidate_id),
        (Project, Project.user_id),
        (Resume, Resume.user_id),
    ):
        await session.execute(delete(model).where(owner == user.id))
    user.git_emails = []
    await session.commit()
