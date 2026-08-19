"""The requests follow the published docs (docs/VOICE_PROVIDER.md), not a live account."""

import json
import math
from collections.abc import Callable

import httpx2
import pytest

from app.voice import gyani
from app.voice.audio import SAMPLE_RATE
from app.voice.gyani import GyaniSpeechProvider
from app.voice.provider import SpeechError

Handler = Callable[[httpx2.Request], httpx2.Response]


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.waits: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds
        if seconds:
            self.waits.append(round(seconds, 2))


def provider(handler: Handler, time: FakeTime | None = None) -> GyaniSpeechProvider:
    time = time or FakeTime()
    return GyaniSpeechProvider(
        "secret-key",
        transport=httpx2.MockTransport(handler),
        sleep=time.sleep,
        clock=time.clock,
    )


def transcript(text: str) -> httpx2.Response:
    return httpx2.Response(200, json={"success": True, "transcript": text})


@pytest.fixture
def recording(monkeypatch: pytest.MonkeyPatch) -> Callable[[float], None]:
    """Make every upload decode to this many seconds of sound."""

    def of_length(seconds: float) -> None:
        async def decode(audio: bytes, mime: str) -> bytes:
            return bytes([1, 1]) * math.ceil(seconds * SAMPLE_RATE)

        monkeypatch.setattr(gyani, "decode", decode)

    return of_length


async def test_transcribe_request(recording: Callable[[float], None]) -> None:
    recording(3)
    requests = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        return transcript(" hello there ")

    result = await provider(handler).transcribe(b"...", "audio/webm")
    assert (result.text, result.confidence) == ("hello there", None)
    [request] = requests
    assert str(request.url) == "https://api.vachana.ai/stt/v3"
    assert request.headers["x-api-key-id"] == "secret-key"
    body = request.read()
    assert b'name="audio_file"; filename="answer.wav"' in body
    assert b"en-IN" in body


async def test_long_answers_are_sent_in_order(recording: Callable[[float], None]) -> None:
    recording(60)
    time, texts = FakeTime(), iter(["one", "", "three"])
    result = await provider(lambda _: transcript(next(texts)), time).transcribe(b"", "audio/webm")
    assert result.text == "one three"
    assert time.waits == [1.0, 1.0]  # at most one request a second


async def test_silence_is_an_empty_transcript(recording: Callable[[float], None]) -> None:
    recording(1)
    assert (await provider(lambda _: transcript("")).transcribe(b"", "audio/webm")).text == ""


async def test_synthesize_request() -> None:
    sent = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        sent.update(json.loads(request.read()), path=request.url.path)
        return httpx2.Response(200, content=b"mp3", headers={"content-type": "audio/mpeg"})

    audio = await provider(handler).synthesize("Why a TTL?")
    assert (audio.data, audio.mime) == (b"mp3", "audio/mpeg")
    assert sent["path"] == "/api/v1/tts/inference"
    assert (sent["text"], sent["voice"], sent["model"]) == ("Why a TTL?", "Kaveri", "timbre-v2.5")


async def test_temporary_failures_are_retried() -> None:
    replies = iter(
        [
            httpx2.Response(429, json={"detail": {}}),
            httpx2.Response(503),
            httpx2.Response(200, content=b"x", headers={"content-type": "audio/mpeg"}),
        ]
    )
    time = FakeTime()
    assert (await provider(lambda _: next(replies), time).synthesize("Hi")).data == b"x"
    assert time.waits == [1.0, 2.0]


@pytest.mark.parametrize(("status", "attempts"), [(401, 1), (402, 1), (429, 4), (500, 4)])
async def test_failures_do_not_leak_the_request(status: int, attempts: int) -> None:
    calls = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(request)
        return httpx2.Response(status, text="private words and secret-key")

    with pytest.raises(SpeechError) as error:
        await provider(handler).synthesize("private words")
    assert len(calls) == attempts
    assert "private" not in str(error.value)
    assert "secret-key" not in str(error.value)


async def test_connection_errors_become_speech_errors() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("refused")

    with pytest.raises(SpeechError, match="ConnectError"):
        await provider(handler).synthesize("Hi")
