from collections.abc import Sequence
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, QueueDep, SessionDep, limit_by_user
from app.api.schemas import ProjectCreateIn, ProjectOut, ProjectUpdateIn, RepoLinkIn, RepoOut
from app.db.models import Project, Repo, Role
from app.services.projects import DuplicateRepoError, ProjectService, RepoBusyError
from app.services.repo_analyzer.clone import InvalidRepoUrlError

router = APIRouter(tags=["projects"])


async def get_own_project(project_id: UUID, user: CurrentUser, session: SessionDep) -> Project:
    project = await session.get(Project, project_id)
    if project is None or project.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


def get_project_service(session: SessionDep, queue: QueueDep) -> ProjectService:
    return ProjectService(session, queue)


OwnProject = Annotated[Project, Depends(get_own_project)]
ServiceDep = Annotated[ProjectService, Depends(get_project_service)]


async def _link(service: ProjectService, project: Project, url: str) -> Repo:
    try:
        return await service.link_repo(project, url)
    except InvalidRepoUrlError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except DuplicateRepoError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Another of your projects already uses this repository"
        ) from exc
    except RepoBusyError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Wait for the current analysis to finish"
        ) from exc


@router.get("/projects", response_model=list[ProjectOut])
async def list_projects(user: CurrentUser, session: SessionDep) -> Sequence[Project]:
    query = select(Project).where(Project.user_id == user.id).order_by(Project.id)
    return (await session.scalars(query)).all()


@router.post("/projects", status_code=status.HTTP_201_CREATED, response_model=ProjectOut)
async def create_project(
    body: ProjectCreateIn, user: CurrentUser, session: SessionDep, service: ServiceDep
) -> Project:
    project = Project(
        user_id=user.id, name=body.name, description=body.description, confirmed=True, claims=[]
    )
    project.repo = None
    session.add(project)
    await session.flush()
    if body.repo_url:
        await _link(service, project, body.repo_url)  # an error rolls the project back too
    await session.commit()
    return project


@router.patch("/projects/{project_id}", response_model=ProjectOut)
async def update_project(
    body: ProjectUpdateIn, project: OwnProject, session: SessionDep
) -> Project:
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(project, field, value)
    await session.commit()
    return project


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project: OwnProject, session: SessionDep) -> None:
    await session.delete(project)
    await session.commit()


@router.post(
    "/projects/{project_id}/repo", status_code=status.HTTP_201_CREATED, response_model=RepoOut
)
async def link_repo(body: RepoLinkIn, project: OwnProject, service: ServiceDep) -> Repo:
    return await _link(service, project, body.url)


async def _get_repo(repo_id: UUID, user: CurrentUser, session: SessionDep, *, read: bool) -> Repo:
    repo = await session.get(Repo, repo_id)
    owner = await session.scalar(select(Project.user_id).join(Repo).where(Repo.id == repo_id))
    reviewing = read and user.role in (Role.REVIEWER, Role.ADMIN)
    if repo is None or not (owner == user.id or reviewing):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Repository not found")
    return repo


@router.get("/repos/{repo_id}", response_model=RepoOut, tags=["repos"])
async def get_repo(repo_id: UUID, user: CurrentUser, session: SessionDep) -> Repo:
    return await _get_repo(repo_id, user, session, read=True)


@router.post(
    "/repos/{repo_id}/analyze",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RepoOut,
    tags=["repos"],
    dependencies=[Depends(limit_by_user("analyses", 20, 3600))],
)
async def analyze_repo(
    repo_id: UUID, user: CurrentUser, session: SessionDep, service: ServiceDep
) -> Repo:
    repo = await _get_repo(repo_id, user, session, read=False)
    await service.start_analysis(repo)
    return repo
