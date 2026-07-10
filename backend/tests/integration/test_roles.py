from collections.abc import Callable

import pytest
from fastapi import Depends
from fastapi.testclient import TestClient

from app.api.deps import require_role
from app.core.config import Settings
from app.db.models import Role
from app.main import create_app


@pytest.fixture
def client(settings: Settings) -> TestClient:
    app = create_app(settings)
    app.get("/reviewers-only", dependencies=[Depends(require_role(Role.REVIEWER))])(lambda: "ok")
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize(
    ("role", "expected"), [("candidate", 403), ("reviewer", 200), ("admin", 200)]
)
def test_reviewer_route(
    client: TestClient, sign_in: Callable[..., dict[str, str]], role: str, expected: int
) -> None:
    assert client.get("/reviewers-only", headers=sign_in(role=role)).status_code == expected


def test_reviewer_route_needs_authentication(client: TestClient) -> None:
    assert client.get("/reviewers-only").status_code == 401
