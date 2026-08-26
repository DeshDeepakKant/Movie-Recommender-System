"""Dependencies shared by the routers."""

from collections.abc import Awaitable, Callable
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.rate_limit import check_limit
from app.core.security import InvalidTokenError, read_token
from app.db.models import Role, User
from app.db.session import get_session
from app.runtime import Runtime
from app.services.interview.checkpoints import LazyCheckpointer
from app.services.interview.engine import InterviewEngine
from app.services.jobs import JobQueue

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_runtime(request: Request) -> Runtime:
    return cast(Runtime, request.app.state.runtime)


def get_queue(request: Request) -> JobQueue:
    return cast(JobQueue, request.app.state.queue)


def get_checkpointer(request: Request) -> LazyCheckpointer:
    return cast(LazyCheckpointer, request.app.state.checkpointer)


async def get_engine(request: Request) -> InterviewEngine:
    return cast(InterviewEngine, await request.app.state.interview_engine())


SettingsDep = Annotated[Settings, Depends(get_settings)]
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
QueueDep = Annotated[JobQueue, Depends(get_queue)]
CheckpointerDep = Annotated[LazyCheckpointer, Depends(get_checkpointer)]
EngineDep = Annotated[InterviewEngine, Depends(get_engine)]
_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Not authenticated", {"WWW-Authenticate": "Bearer"}
    )
    if credentials is None:
        raise unauthorized
    try:
        user_id = read_token(credentials.credentials, "access", settings)
    except InvalidTokenError as exc:
        raise unauthorized from exc
    user = await session.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def limit_by_user(name: str, limit: int, window_s: int) -> Callable[..., Awaitable[None]]:
    """For requests that cost money or worker time."""

    async def guard(request: Request, user: CurrentUser) -> None:
        await check_limit(request.app.state.redis, name, str(user.id), limit, window_s)

    return guard


def require_role(*roles: Role) -> Callable[[User], Awaitable[User]]:
    """Allow the given roles. Admins pass every check."""

    async def guard(user: CurrentUser) -> User:
        if user.role != Role.ADMIN and user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Not allowed for your role")
        return user

    return guard
