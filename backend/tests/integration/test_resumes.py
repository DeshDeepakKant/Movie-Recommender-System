import asyncio
from collections.abc import Callable

from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import LLMCall, Resume
from tests.support.pdf import make_pdf

RESUMES = "/api/v1/resumes"
Headers = dict[str, str]
PARSED = {
    "projects": [
        {
            "name": "DocChat",
            "description": "A RAG chatbot over PDF manuals.",
            "stack": ["Python", "FastAPI"],
            "repo_urls": ["https://github.com/asha/docchat.git"],
            "claims": [{"text": "90% answer accuracy", "kind": "metric"}],
        },
        {
            "name": "Rate Limiter",
            "description": "",
            "stack": ["Go"],
            "repo_urls": [],
            "claims": [],
        },
        {"name": "Thesis", "description": "", "stack": [], "repo_urls": [], "claims": []},
    ],
    "skills": ["Python", "SQL"],
    "links": [
        {"url": "https://github.com/asha", "kind": "github"},
        {"url": "https://github.com/asha/rate-limiter", "kind": "github"},
        {"url": "https://linkedin.com/in/asha", "kind": "linkedin"},
    ],
    "injection_detected": False,
}


def upload(client: TestClient, headers: Headers, data: bytes) -> Response:
    files = {"file": ("cv.pdf", data, "application/pdf")}
    return client.post(RESUMES, files=files, headers=headers)


async def test_upload_stores_the_text_encrypted(
    client: TestClient, sign_in: Callable[..., Headers], session: AsyncSession
) -> None:
    response = upload(client, sign_in(), make_pdf("Asha Rao built DocChat"))
    assert response.status_code == 201
    assert response.json()["status"] == "uploaded"

    row = (await session.scalars(select(Resume))).one()
    assert b"DocChat" not in row.text_encrypted


def test_bad_uploads_are_refused(client: TestClient, sign_in: Callable[..., Headers]) -> None:
    headers = sign_in()
    assert upload(client, headers, b"PK\x03\x04 a docx renamed to pdf").status_code == 415
    assert upload(client, headers, b"%PDF-" + b"0" * (5 * 1024 * 1024)).status_code == 413
    assert upload(client, headers, make_pdf()).status_code == 422
    assert upload(client, {}, make_pdf("text")).status_code == 401


async def test_parsing_creates_projects_claims_and_repo_suggestions(
    client: TestClient,
    sign_in: Callable[..., Headers],
    run_jobs: Callable[..., None],
    session: AsyncSession,
) -> None:
    headers = sign_in()
    resume_id = upload(client, headers, make_pdf("Asha Rao built DocChat")).json()["id"]
    await _in_thread(run_jobs, replies={"resume_parse": [PARSED]})

    resume = client.get(f"{RESUMES}/{resume_id}", headers=headers).json()
    assert (resume["status"], resume["skills"]) == ("parsed", ["Python", "SQL"])

    docchat, limiter, thesis = client.get("/api/v1/projects", headers=headers).json()
    assert docchat["repo"]["url"] == "https://github.com/asha/docchat"
    assert docchat["repo"]["status"] == "pending"
    assert docchat["confirmed"] is False
    assert docchat["claims"][0]["status"] == "unverified"
    # No URL next to this project, but a linked repo has nearly the same name
    assert limiter["repo"]["url"] == "https://github.com/asha/rate-limiter"
    assert thesis["repo"] is None

    call = (await session.scalars(select(LLMCall))).one()
    assert (call.prompt_id, call.ok) == ("resume_parse", True)


async def test_uploading_again_does_not_duplicate_projects(
    client: TestClient, sign_in: Callable[..., Headers], run_jobs: Callable[..., None]
) -> None:
    headers = sign_in()
    for _ in range(2):
        upload(client, headers, make_pdf("Asha Rao built DocChat"))
        await _in_thread(run_jobs, replies={"resume_parse": [PARSED]})
    assert len(client.get("/api/v1/projects", headers=headers).json()) == 3


async def test_unusable_model_output_marks_the_resume_failed(
    client: TestClient, sign_in: Callable[..., Headers], run_jobs: Callable[..., None]
) -> None:
    headers = sign_in()
    resume_id = upload(client, headers, make_pdf("text")).json()["id"]
    await _in_thread(run_jobs, replies={"resume_parse": [{"nonsense": True}]})
    resume = client.get(f"{RESUMES}/{resume_id}", headers=headers).json()
    assert resume["status"] == "failed"
    assert "AI service" in resume["error"]


def test_resumes_are_private(client: TestClient, sign_in: Callable[..., Headers]) -> None:
    resume_id = upload(client, sign_in(), make_pdf("text")).json()["id"]
    other = sign_in("ravi@example.com")
    assert client.get(f"{RESUMES}/{resume_id}", headers=other).status_code == 404
    assert client.get(RESUMES, headers=other).json() == []


async def _in_thread(run_jobs: Callable[..., None], **kwargs: object) -> None:
    """run_jobs starts its own event loop, which a running one does not allow."""
    await asyncio.to_thread(run_jobs, **kwargs)
