from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.api.deps import CurrentUser, SessionDep, SettingsDep
from app.core.rate_limit import limit_by_ip
from app.core.security import InvalidTokenError
from app.db.models import Role, User
from app.services.auth import AuthService, EmailTakenError, InvalidCredentialsError, TokenPair

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class TokensOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    access_token: str
    refresh_token: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str
    role: Role
    git_emails: list[str]


class ProfileIn(BaseModel):
    git_emails: list[EmailStr] = Field(max_length=10)


def get_auth_service(session: SessionDep, settings: SettingsDep) -> AuthService:
    return AuthService(session, settings)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=UserOut,
    dependencies=[Depends(limit_by_ip("register", 10, 60))],
)
async def register(body: RegisterIn, service: AuthServiceDep) -> User:
    try:
        return await service.register(body.email, body.password)
    except EmailTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email is already registered") from exc


@router.post(
    "/login", response_model=TokensOut, dependencies=[Depends(limit_by_ip("login", 10, 60))]
)
async def login(body: LoginIn, service: AuthServiceDep) -> TokenPair:
    try:
        return await service.login(body.email, body.password)
    except InvalidCredentialsError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password") from exc


@router.post("/refresh", response_model=TokensOut)
async def refresh(body: RefreshIn, service: AuthServiceDep) -> TokenPair:
    try:
        return await service.refresh(body.refresh_token)
    except InvalidTokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid refresh token") from exc


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> User:
    return user


@router.patch("/me", response_model=UserOut)
async def update_me(body: ProfileIn, user: CurrentUser, session: SessionDep) -> User:
    user.git_emails = sorted({email.lower() for email in body.git_emails})
    await session.commit()
    return user
