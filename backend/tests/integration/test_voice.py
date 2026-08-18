from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.voice.fake import FakeSpeechProvider
from app.voice.provider import AudioBlob, AudioError, SpeechError, Transcript

SignIn = Callable[..., dict[str, str]]
CLIP = ("answer.webm", b"audio", "audio/webm;codecs=opus")


@pytest.fixture
def settings(settings: Settings) -> Settings:
    return settings.model_copy(update={"voice_provider": "fake"})


@pytest.fixture
def speech(client: TestClient) -> FakeSpeechProvider:
    fake = FakeSpeechProvider("I used a queue", confidence=0.42)
    client.app.state.speech = fake  # type: ignore[attr-defined]
    return fake


def test_transcribe(client: TestClient, sign_in: SignIn, speech: FakeSpeechProvider) -> None:
    response = client.post("/api/v1/voice/transcribe", files={"audio": CLIP}, headers=sign_in())
    assert response.json() == {"text": "I used a queue", "confidence": 0.42}
    assert speech.heard == [(b"audio", "audio/webm")]


def test_synthesize(client: TestClient, sign_in: SignIn) -> None:
    body = {"text": "Why a queue?"}
    response = client.post("/api/v1/voice/synthesize", json=body, headers=sign_in())
    assert response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"RIFF")


def test_bad_uploads(client: TestClient, sign_in: SignIn) -> None:
    headers = sign_in()

    def status(*file: object) -> int:
        files = {"audio": file}
        return client.post("/api/v1/voice/transcribe", files=files, headers=headers).status_code

    assert status("a.txt", b"text", "text/plain") == 415
    assert status("a.webm", b"", "audio/webm") == 422
    assert status("a.webm", bytes(10 * 1024 * 1024 + 1), "audio/webm") == 413


class Broken(FakeSpeechProvider):
    async def transcribe(self, audio: bytes, mime: str, language: str = "en-IN") -> Transcript:
        raise AudioError("This recording could not be read.")

    async def synthesize(self, text: str, voice: str | None = None) -> AudioBlob:
        raise SpeechError("/tts failed: HTTP 402")


def test_failures_are_explained_without_internals(client: TestClient, sign_in: SignIn) -> None:
    client.app.state.speech = Broken()  # type: ignore[attr-defined]
    headers = sign_in()
    heard = client.post("/api/v1/voice/transcribe", files={"audio": CLIP}, headers=headers)
    assert (heard.status_code, heard.json()["detail"]) == (422, "This recording could not be read.")
    spoken = client.post("/api/v1/voice/synthesize", json={"text": "Hi"}, headers=headers)
    assert spoken.status_code == 502
    assert "402" not in spoken.text


def test_voice_needs_an_account_and_is_limited(client: TestClient, sign_in: SignIn) -> None:
    url, body = "/api/v1/voice/synthesize", {"text": "Hi"}
    assert client.post(url, json=body).status_code == 401
    headers = sign_in()
    codes = [client.post(url, json=body, headers=headers).status_code for _ in range(21)]
    assert codes == [200] * 20 + [429]


@pytest.fixture
def silent_client(settings: Settings, empty_redis: None) -> Iterator[TestClient]:
    with TestClient(create_app(settings.model_copy(update={"voice_provider": "off"}))) as client:
        yield client


def test_the_ui_is_told_whether_voice_exists(client: TestClient, silent_client: TestClient) -> None:
    assert client.get("/api/v1/config").json()["voice_enabled"] is True
    assert silent_client.get("/api/v1/config").json()["voice_enabled"] is False
