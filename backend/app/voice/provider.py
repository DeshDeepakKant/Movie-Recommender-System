"""What the rest of the app knows about speech. Vendors live behind this interface."""

from dataclasses import dataclass
from typing import Protocol


class SpeechError(Exception):
    """The speech service failed."""


class AudioError(SpeechError):
    """The recording itself cannot be used. The message is safe to show."""


@dataclass(frozen=True)
class Transcript:
    text: str  # empty when nobody spoke
    confidence: float | None  # 0 to 1, or None when the provider does not report it


@dataclass(frozen=True)
class AudioBlob:
    data: bytes
    mime: str


class SpeechProvider(Protocol):
    async def transcribe(self, audio: bytes, mime: str, language: str = "en-IN") -> Transcript: ...

    async def synthesize(self, text: str, voice: str | None = None) -> AudioBlob: ...

    async def aclose(self) -> None: ...
