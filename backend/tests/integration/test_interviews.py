from collections.abc import Callable
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from app.llm.fake import FakeLLMProvider
from app.llm.provider import LLMError
from tests.support.replies import GOOD_ANSWER, interview_replies
from tests.support.seed import Seeded

INTERVIEWS = "/api/v1/interviews"
Headers = dict[str, str]
SignIn = Callable[..., Headers]
Seed = Callable[..., Seeded]
UseLLM = Callable[[FakeLLMProvider], None]


def create(client: TestClient, headers: Headers, seeded: Seeded, **body: Any) -> str:
    payload = {"project_ids": [str(seeded.project_id)], "time_limit_s": 900} | body
    response = client.post(INTERVIEWS, json=payload, headers=headers)
    assert response.status_code == 201, response.text
    interview_id: str = response.json()["id"]
    return interview_id


def connect(client: TestClient, interview_id: str) -> Any:
    return client.websocket_connect(f"{INTERVIEWS}/{interview_id}/ws")


def authenticate(ws: WebSocketTestSession, headers: Headers) -> None:
    ws.send_json({"type": "auth", "token": headers["Authorization"].removeprefix("Bearer ")})


def receive_until(ws: WebSocketTestSession, *types: str) -> list[dict[str, Any]]:
    """Messages up to and including the first of one of these types."""
    messages = []
    while not messages or messages[-1]["type"] not in types:
        messages.append(ws.receive_json())
    return messages


def answer(ws: WebSocketTestSession, question: dict[str, Any], text: str = GOOD_ANSWER) -> None:
    ws.send_json({"type": "answer", "turn_id": question["turn_id"], "text": text})


def test_a_full_text_interview_over_websocket(
    client: TestClient, sign_in: SignIn, seed: Seed, use_llm: UseLLM, run_jobs: Callable[..., None]
) -> None:
    headers = sign_in()
    interview_id = create(client, headers, seed())
    use_llm(FakeLLMProvider(interview_replies("followup", "next_topic", "harder", "next_topic")))

    questions = []
    with connect(client, interview_id) as ws:
        authenticate(ws, headers)
        last = receive_until(ws, "question")[-1]
        while last["type"] == "question":
            questions.append(last)
            answer(ws, last)
            messages = receive_until(ws, "question", "ended")
            assert messages[0]["type"] == "status"
            assert "feedback" not in {message["type"] for message in messages}
            last = messages[-1]

    assert len(questions) == 5
    assert all(question["citations"] for question in questions)
    assert "expected_points" not in questions[0]
    assert last["report_url"] == f"{INTERVIEWS}/{interview_id}/report"

    detail = client.get(f"{INTERVIEWS}/{interview_id}", headers=headers).json()
    assert detail["status"] == "scoring"
    assert (detail["topics_covered"], detail["topics_total"]) == (3, 3)
    assert len(detail["turns"]) == 10
    assert not {"expected_points", "followup_json"} & set(detail["turns"][0])

    run_jobs()
    assert client.get(f"{INTERVIEWS}/{interview_id}", headers=headers).json()["status"] == "done"
    assert client.get(last["report_url"], headers=headers).status_code == 200


def test_reconnecting_repeats_the_current_question(
    client: TestClient, sign_in: SignIn, seed: Seed, use_llm: UseLLM
) -> None:
    headers = sign_in()
    interview_id = create(client, headers, seed())
    use_llm(FakeLLMProvider(interview_replies("next_topic")))
    with connect(client, interview_id) as ws:
        authenticate(ws, headers)
        answer(ws, receive_until(ws, "question")[-1])
        second = receive_until(ws, "question")[-1]
    with connect(client, interview_id) as ws:
        authenticate(ws, headers)
        assert receive_until(ws, "question")[-1] == second


def test_practice_mode_gives_feedback_after_each_answer(
    client: TestClient, sign_in: SignIn, seed: Seed, use_llm: UseLLM
) -> None:
    headers = sign_in()
    interview_id = create(client, headers, seed(), mode="practice")
    use_llm(FakeLLMProvider(interview_replies("next_topic")))
    with connect(client, interview_id) as ws:
        authenticate(ws, headers)
        question = receive_until(ws, "question")[-1]
        answer(ws, question)
        feedback = ws.receive_json()
    assert feedback == {
        "type": "feedback",
        "turn_id": question["turn_id"],
        "covered_points": ["what it does"],
        "missing_points": ["why"],
    }


def test_ending_early_goes_to_scoring(
    client: TestClient, sign_in: SignIn, seed: Seed, run_jobs: Callable[..., None]
) -> None:
    headers = sign_in()
    seeded = seed()
    over_ws, over_http = create(client, headers, seeded), create(client, headers, seeded)
    with connect(client, over_ws) as ws:
        authenticate(ws, headers)
        receive_until(ws, "question")
        ws.send_json({"type": "end"})
        receive_until(ws, "ended")
    response = client.post(f"{INTERVIEWS}/{over_http}/end", headers=headers)
    assert response.json()["status"] == "scoring"

    run_jobs()
    for interview_id in (over_ws, over_http):
        report = client.get(f"{INTERVIEWS}/{interview_id}/report", headers=headers).json()
        assert report["scores"] == []
        assert "nothing to assess" in report["summary"]


def test_bad_messages_do_not_end_the_interview(
    client: TestClient, sign_in: SignIn, seed: Seed
) -> None:
    headers = sign_in()
    with connect(client, create(client, headers, seed())) as ws:
        authenticate(ws, headers)
        question = receive_until(ws, "question")[-1]
        for text in ("not json", '{"type": "answer"}', '{"type": "hack"}'):
            ws.send_text(text)
            assert ws.receive_json()["code"] == "bad_message"
        answer(ws, question)
        assert receive_until(ws, "question")[-1]["turn_id"] != question["turn_id"]


def test_an_ai_outage_is_reported_and_the_answer_is_kept(
    client: TestClient, sign_in: SignIn, seed: Seed, use_llm: UseLLM
) -> None:
    class Down(FakeLLMProvider):
        async def generate_json(self, **kwargs: Any) -> Any:
            if kwargs["prompt_id"] == "followup_decide":
                raise LLMError("503 with internal details")
            return await super().generate_json(**kwargs)

    headers = sign_in()
    interview_id = create(client, headers, seed())
    use_llm(Down(interview_replies("next_topic")))
    with connect(client, interview_id) as ws:
        authenticate(ws, headers)
        question = receive_until(ws, "question")[-1]
        answer(ws, question)
        error = ws.receive_json()
        assert error["code"] == "ai_unavailable"
        assert "internal details" not in error["message"]

        use_llm(FakeLLMProvider(interview_replies("next_topic")))
    with connect(client, interview_id) as ws:
        authenticate(ws, headers)
        assert receive_until(ws, "question")[-1]["turn_id"] != question["turn_id"]


@pytest.mark.parametrize("token", ["garbage", None])
def test_socket_needs_a_valid_token(
    client: TestClient, sign_in: SignIn, seed: Seed, token: str | None
) -> None:
    interview_id = create(client, sign_in(), seed())
    with connect(client, interview_id) as ws:
        ws.send_json({"type": "auth", "token": token})
        assert ws.receive_json()["code"] == "unauthorized"


def test_interviews_are_private(client: TestClient, sign_in: SignIn, seed: Seed) -> None:
    owner = sign_in()
    seeded = seed()
    interview_id = create(client, owner, seeded)
    practice_id = create(client, owner, seeded, mode="practice")
    other, reviewer = sign_in("ravi@example.com"), sign_in("meera@example.com", role="reviewer")

    assert client.get(f"{INTERVIEWS}/{interview_id}", headers=other).status_code == 404
    assert client.post(f"{INTERVIEWS}/{interview_id}/end", headers=other).status_code == 404
    assert client.get(INTERVIEWS, headers=other).json() == []
    with connect(client, interview_id) as ws:
        authenticate(ws, other)
        assert ws.receive_json()["code"] == "not_found"

    assert client.get(f"{INTERVIEWS}/{interview_id}", headers=reviewer).status_code == 200
    assert client.post(f"{INTERVIEWS}/{interview_id}/end", headers=reviewer).status_code == 404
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
