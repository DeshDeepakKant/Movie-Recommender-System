"""Gnani.ai (Vachana) speech API. Facts and open questions: docs/VOICE_PROVIDER.md."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2

from app.voice.audio import SAMPLE_BYTES, SAMPLE_RATE, decode, split_at_pauses, to_wav
from app.voice.provider import AudioBlob, SpeechError, Transcript

logger = logging.getLogger(__name__)

BASE_URL = "https://api.vachana.ai"
STT_PATH = "/stt/v3"
TTS_PATH = "/api/v1/tts/inference"
TTS_MODEL = "timbre-v2.5"
MAX_CLIP_S = 28  # the API takes up to 30
MIN_CLIP_S = 0.1
MAX_TTS_CHARS = 2048
MIN_INTERVAL_S = 1.0  # one request per second per key
RETRY_DELAYS_S = (1.0, 2.0, 4.0)
RETRY_STATUSES = {429, 500, 503, 504}
TIMEOUT_S = 60


class GyaniSpeechProvider:
    def __init__(
        self,
        api_key: str,
        voice: str = "Kaveri",
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = httpx2.AsyncClient(
            base_url=BASE_URL,
            headers={"X-API-Key-ID": api_key},
            timeout=TIMEOUT_S,
            transport=transport,
        )
        self._voice = voice
        self._sleep = sleep
        self._clock = clock
        self._turn = asyncio.Lock()
        self._next_call_at = 0.0

    async def transcribe(self, audio: bytes, mime: str, language: str = "en-IN") -> Transcript:
        pcm = await decode(audio, mime)
        texts = []
        for piece in split_at_pauses(pcm, MAX_CLIP_S):
            if len(piece) < MIN_CLIP_S * SAMPLE_RATE * SAMPLE_BYTES:
                continue
            response = await self._post(
                STT_PATH,
                # The API reads the format from the file extension
                files={"audio_file": ("answer.wav", to_wav(piece), "audio/wav")},
                data={"language_code": language},
            )
            texts.append(_transcript_of(response).strip())
        # The API reports no confidence, so neither do we
        return Transcript(" ".join(filter(None, texts)), None)

    async def synthesize(self, text: str, voice: str | None = None) -> AudioBlob:
        if len(text) > MAX_TTS_CHARS:
            raise SpeechError(f"text is longer than {MAX_TTS_CHARS} characters")
        response = await self._post(
            TTS_PATH,
            json={
                "text": text,
                "voice": voice or self._voice,
                "model": TTS_MODEL,
                "language": "en-IN",
                "audio_config": {"container": "mp3", "sample_rate": 24_000, "bitrate": "128k"},
            },
        )
        if not response.headers.get("content-type", "").startswith("audio/"):
            raise SpeechError("the speech service did not return audio")
        return AudioBlob(response.content, "audio/mpeg")

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _post(self, path: str, **request: Any) -> httpx2.Response:
        """One request at a time, at most one a second, with retries for temporary failures."""
        async with self._turn:
            for delay in (*RETRY_DELAYS_S, None):
                await self._sleep(max(0.0, self._next_call_at - self._clock()))
                self._next_call_at = self._clock() + MIN_INTERVAL_S
                try:
                    response = await self._client.post(path, **request)
                except httpx2.TransportError as exc:
                    failure = type(exc).__name__
                else:
                    if response.is_success:
                        return response
                    failure = f"HTTP {response.status_code}"
                    if response.status_code not in RETRY_STATUSES:
                        break
                if delay is not None:
                    await self._sleep(delay)
        # The body may quote the request, so only the status is kept
        raise SpeechError(f"{path} failed: {failure}")


def _transcript_of(response: httpx2.Response) -> str:
    try:
        body = response.json()
    except ValueError as exc:
        raise SpeechError("the speech service returned something unreadable") from exc
    if not isinstance(body, dict) or not body.get("success"):
        raise SpeechError("the speech service could not transcribe the recording")
    return str(body.get("transcript") or "")
