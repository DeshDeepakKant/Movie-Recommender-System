from collections.abc import Callable
from typing import Any
from uuid import uuid4

from fastapi.testclient import TestClient

from tests.support.seed import Seeded

INTERVIEWS = "/api/v1/interviews"
Headers = dict[str, str]
SignIn = Callable[..., Headers]
Seed = Callable[..., Seeded]


def create(client: TestClient, headers: Headers, seeded: Seeded, **body: Any) -> str:
    payload = {"project_ids": [str(seeded.project_id)], "time_limit_s": 900} | body
    response = client.post(INTERVIEWS, json=payload, headers=headers)
    assert response.status_code == 201, response.text
    interview_id: str = response.json()["id"]
    return interview_id


def test_interviews_are_private(client: TestClient, sign_in: SignIn, seed: Seed) -> None:
    owner = sign_in()
    seeded = seed()
    interview_id = create(client, owner, seeded)
    practice_id = create(client, owner, seeded, mode="practice")
    other, reviewer = sign_in("ravi@example.com"), sign_in("meera@example.com", role="reviewer")

    assert client.get(f"{INTERVIEWS}/{interview_id}", headers=other).status_code == 404
    assert client.get(INTERVIEWS, headers=other).json() == []
    assert client.get(f"{INTERVIEWS}/{interview_id}", headers=reviewer).status_code == 200
    assert client.get(f"{INTERVIEWS}/{practice_id}", headers=reviewer).status_code == 404


def test_an_interview_needs_analysed_code_written_by_the_candidate(
    client: TestClient, sign_in: SignIn, seed: Seed
) -> None:
    headers = sign_in()

    def attempt(project_id: object) -> Any:
        return client.post(INTERVIEWS, json={"project_ids": [str(project_id)]}, headers=headers)

    assert attempt(uuid4()).status_code == 404

    body = {"name": "New", "repo_url": "https://github.com/asha/new"}
    project = client.post("/api/v1/projects", json=body, headers=headers).json()
    assert attempt(project["id"]).status_code == 409
    assert "Analyse the repository" in attempt(project["id"]).json()["detail"]

    someone_elses_code = seed(name="Fork", authored_share=0.1)
    assert "matches your git emails" in attempt(someone_elses_code.project_id).json()["detail"]
