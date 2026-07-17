from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

PROJECTS = "/api/v1/projects"
Headers = dict[str, str]
URL = "https://github.com/asha/docchat"


def create(client: TestClient, headers: Headers, **body: object) -> dict[str, object]:
    response = client.post(PROJECTS, json={"name": "DocChat", **body}, headers=headers)
    assert response.status_code == 201, response.text
    project: dict[str, object] = response.json()
    return project


def test_create_with_a_github_url_links_the_repo(
    client: TestClient, sign_in: Callable[..., Headers]
) -> None:
    project = create(client, sign_in(), repo_url=f"{URL}.git")
    assert project["repo"]["url"] == URL
    assert project["confirmed"] is True


@pytest.mark.parametrize(
    "url", ["https://gitlab.com/a/b", "https://github.com/asha", "file:///etc/passwd", "--help"]
)
def test_invalid_url_is_rejected_and_nothing_is_created(
    client: TestClient, sign_in: Callable[..., Headers], url: str
) -> None:
    headers = sign_in()
    response = client.post(PROJECTS, json={"name": "X", "repo_url": url}, headers=headers)
    assert response.status_code == 422
    assert client.get(PROJECTS, headers=headers).json() == []


def test_the_same_repo_cannot_back_two_projects(
    client: TestClient, sign_in: Callable[..., Headers]
) -> None:
    headers = sign_in()
    create(client, headers, repo_url=URL)
    second = create(client, headers, name="Copy")
    body = {"url": "github.com/asha/docchat/"}
    response = client.post(f"{PROJECTS}/{second['id']}/repo", json=body, headers=headers)
    assert response.status_code == 409
    # Another candidate may use it: people do build things together
    create(client, sign_in("ravi@example.com"), repo_url=URL)


def test_relinking_replaces_the_repo(client: TestClient, sign_in: Callable[..., Headers]) -> None:
    headers = sign_in()
    project = create(client, headers, repo_url=URL)
    body = {"url": "https://github.com/asha/docchat-v2"}
    repo = client.post(f"{PROJECTS}/{project['id']}/repo", json=body, headers=headers).json()
    assert repo["url"].endswith("docchat-v2")
    assert repo["id"] != project["repo"]["id"]
    [listed] = client.get(PROJECTS, headers=headers).json()
    assert listed["repo"]["id"] == repo["id"]


def test_edit_confirm_and_delete(client: TestClient, sign_in: Callable[..., Headers]) -> None:
    headers = sign_in()
    url = f"{PROJECTS}/{create(client, headers)['id']}"
    updated = client.patch(url, json={"stack": ["Python"], "confirmed": True}, headers=headers)
    assert updated.json()["stack"] == ["Python"]
    assert updated.json()["name"] == "DocChat"
    assert client.delete(url, headers=headers).status_code == 204
    assert client.get(PROJECTS, headers=headers).json() == []


def test_projects_and_repos_are_private_but_reviewers_can_read_repos(
    client: TestClient, sign_in: Callable[..., Headers]
) -> None:
    project = create(client, sign_in(), repo_url=URL)
    repo_url = f"/api/v1/repos/{project['repo']['id']}"
    other, reviewer = sign_in("ravi@example.com"), sign_in("meera@example.com", role="reviewer")

    assert client.delete(f"{PROJECTS}/{project['id']}", headers=other).status_code == 404
    assert client.get(repo_url, headers=other).status_code == 404
    assert client.post(f"{repo_url}/analyze", headers=other).status_code == 404
    assert client.get(repo_url, headers=reviewer).status_code == 200


def test_config_is_public(client: TestClient) -> None:
    assert client.get("/api/v1/config").json() == {"demo_mode": True, "voice_enabled": False}
