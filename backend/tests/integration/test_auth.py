from collections.abc import Callable
from datetime import timedelta

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

AUTH = "/api/v1/auth"
CREDENTIALS = {"email": "asha@example.com", "password": "correct horse battery"}


def register(client: TestClient) -> None:
    assert client.post(f"{AUTH}/register", json=CREDENTIALS).status_code == 201


def login(client: TestClient) -> dict[str, str]:
    response = client.post(f"{AUTH}/login", json=CREDENTIALS)
    assert response.status_code == 200
    tokens: dict[str, str] = response.json()
    return tokens


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_creates_a_candidate_without_leaking_the_hash(client: TestClient) -> None:
    response = client.post(f"{AUTH}/register", json=CREDENTIALS | {"role": "admin"})
    body = response.json()
    assert response.status_code == 201
    assert body["role"] == "candidate"
    assert set(body) == {"id", "email", "role", "git_emails"}


def test_duplicate_email_is_rejected_ignoring_case(client: TestClient) -> None:
    register(client)
    again = CREDENTIALS | {"email": "ASHA@example.com"}
    assert client.post(f"{AUTH}/register", json=again).status_code == 409


def test_login_gives_access_to_me(client: TestClient) -> None:
    register(client)
    me = client.get(f"{AUTH}/me", headers=bearer(login(client)["access_token"]))
    assert me.status_code == 200
    assert me.json()["email"] == CREDENTIALS["email"]


def test_wrong_password_and_unknown_email_get_the_same_answer(client: TestClient) -> None:
    register(client)
    wrong = client.post(f"{AUTH}/login", json=CREDENTIALS | {"password": "not the password"})
    unknown = client.post(f"{AUTH}/login", json=CREDENTIALS | {"email": "nobody@example.com"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_me_needs_a_token(client: TestClient) -> None:
    assert client.get(f"{AUTH}/me").status_code == 401
    assert client.get(f"{AUTH}/me", headers=bearer("garbage")).status_code == 401


def test_expired_access_token_gets_401(settings: Settings) -> None:
    expired = settings.model_copy(update={"access_token_ttl": timedelta(seconds=-1)})
    with TestClient(create_app(expired)) as client:
        register(client)
        me = client.get(f"{AUTH}/me", headers=bearer(login(client)["access_token"]))
    assert me.status_code == 401


def test_refresh_rotates_the_token(client: TestClient) -> None:
    register(client)
    first = login(client)
    response = client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]})
    second = response.json()
    assert response.status_code == 200
    assert second["refresh_token"] != first["refresh_token"]
    assert client.get(f"{AUTH}/me", headers=bearer(second["access_token"])).status_code == 200


def test_reusing_a_refresh_token_ends_every_session(client: TestClient) -> None:
    register(client)
    first = login(client)
    second = client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]}).json()
    for token in (first["refresh_token"], second["refresh_token"]):
        response = client.post(f"{AUTH}/refresh", json={"refresh_token": token})
        assert response.status_code == 401


def test_access_token_cannot_refresh(client: TestClient) -> None:
    register(client)
    token = login(client)["access_token"]
    assert client.post(f"{AUTH}/refresh", json={"refresh_token": token}).status_code == 401


def test_git_emails_can_be_updated(
    client: TestClient, sign_in: Callable[..., dict[str, str]]
) -> None:
    headers = sign_in()
    body = {"git_emails": ["Asha@Work.com", "asha@work.com", "asha@home.org"]}
    response = client.patch(f"{AUTH}/me", json=body, headers=headers)
    assert response.json()["git_emails"] == ["asha@home.org", "asha@work.com"]
