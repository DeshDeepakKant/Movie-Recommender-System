import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    InvalidTokenError,
    hash_password,
    hash_token,
    issue_token,
    read_token,
    verify_password,
)
from app.db.models import RefreshToken, User


class EmailTakenError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings

    async def register(self, email: str, password: str) -> User:
        # argon2 is deliberately slow, so keep it off the event loop
        password_hash = await asyncio.to_thread(hash_password, password)
        user = User(email=email.lower(), password_hash=password_hash)
        self._session.add(user)
        try:
            await self._session.commit()
        except IntegrityError as exc:
            raise EmailTakenError from exc
        return user

    async def login(self, email: str, password: str) -> TokenPair:
        user = await self._session.scalar(select(User).where(User.email == email.lower()))
        expected = user.password_hash if user else DUMMY_PASSWORD_HASH
        matches = await asyncio.to_thread(verify_password, password, expected)
        if user is None or not matches:
            raise InvalidCredentialsError
        return await self._issue_pair(user)

    async def refresh(self, refresh_token: str) -> TokenPair:
        """Swap a refresh token for a new pair. Each refresh token works once."""
        user_id = read_token(refresh_token, "refresh", self._settings)
        now = datetime.now(UTC)
        # A single conditional UPDATE, so two concurrent requests cannot both succeed
        rotated = await self._session.scalar(
            update(RefreshToken)
            .where(
                RefreshToken.token_hash == hash_token(refresh_token),
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
            .returning(RefreshToken.id)
        )
        user = await self._session.get(User, user_id)
        if rotated is None or user is None:
            # A validly signed token that was already used may have been stolen: end all sessions
            await self._session.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=now)
            )
            await self._session.commit()
            raise InvalidTokenError("refresh token already used")
        return await self._issue_pair(user)

    async def _issue_pair(self, user: User) -> TokenPair:
        access = issue_token(user.id, "access", self._settings)
        refresh = issue_token(user.id, "refresh", self._settings)
        self._session.add(
            RefreshToken(
                user_id=user.id,
                token_hash=hash_token(refresh.value),
                expires_at=refresh.expires_at,
            )
        )
        await self._session.commit()
        return TokenPair(access_token=access.value, refresh_token=refresh.value)
