import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

import jwt
from pwdlib import PasswordHash

from app.core.config import Settings

ALGORITHM = "HS256"
TokenType = Literal["access", "refresh"]

_password_hash = PasswordHash.recommended()  # argon2id
# Verified when the email is unknown, so login takes equally long either way
DUMMY_PASSWORD_HASH = _password_hash.hash("no-such-user")


class InvalidTokenError(Exception):
    """The token is malformed, expired, of the wrong type or has a bad signature."""


@dataclass(frozen=True)
class IssuedToken:
    value: str
    expires_at: datetime


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return _password_hash.verify(password, hashed)


def hash_token(token: str) -> str:
    """Refresh tokens are random and long, so a fast hash is enough to store them."""
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(user_id: UUID, token_type: TokenType, settings: Settings) -> IssuedToken:
    now = datetime.now(UTC)
    ttl = {"access": settings.access_token_ttl, "refresh": settings.refresh_token_ttl}[token_type]
    claims = {"sub": str(user_id), "type": token_type, "iat": now, "exp": now + ttl}
    claims["jti"] = uuid4().hex  # two tokens issued in the same second must still differ
    value = jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)
    return IssuedToken(value=value, expires_at=now + ttl)


def read_token(token: str, token_type: TokenType, settings: Settings) -> UUID:
    """Return the user id, or raise InvalidTokenError."""
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp", "type"]},
        )
        if claims["type"] != token_type:
            raise InvalidTokenError(f"expected a {token_type} token")
        return UUID(claims["sub"])
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise InvalidTokenError(str(exc)) from exc
