import time
from collections.abc import Callable
from datetime import timedelta
from uuid import RFC_4122, uuid4

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import InvalidTokenError, issue_token, read_token
from app.db.base import uuid7

MakeSettings = Callable[..., Settings]


def test_token_round_trip(make_settings: MakeSettings) -> None:
    settings, user_id = make_settings(), uuid4()
    assert read_token(issue_token(user_id, "access", settings).value, "access", settings) == user_id


def test_expired_token_is_rejected(make_settings: MakeSettings) -> None:
    settings = make_settings(access_token_ttl=timedelta(seconds=-1))
    with pytest.raises(InvalidTokenError):
        read_token(issue_token(uuid4(), "access", settings).value, "access", settings)


def test_refresh_token_cannot_be_used_as_access_token(make_settings: MakeSettings) -> None:
    settings = make_settings()
    with pytest.raises(InvalidTokenError):
        read_token(issue_token(uuid4(), "refresh", settings).value, "access", settings)


def test_token_signed_with_another_secret_is_rejected(make_settings: MakeSettings) -> None:
    token = issue_token(uuid4(), "access", make_settings(jwt_secret="x" * 40)).value
    with pytest.raises(InvalidTokenError):
        read_token(token, "access", make_settings())


def test_short_jwt_secret_is_refused(make_settings: MakeSettings) -> None:
    with pytest.raises(ValidationError):
        make_settings(jwt_secret="short")


def test_uuid7_is_valid_and_sorts_by_creation() -> None:
    ids = []
    for _ in range(200):
        ids.append(uuid7())
        time.sleep(1e-6)  # one step of the sub-millisecond counter is 0.24 microseconds
    assert {(id_.version, id_.variant) for id_ in ids} == {(7, RFC_4122)}
    assert ids == sorted(ids)
    assert len(set(ids)) == 200
