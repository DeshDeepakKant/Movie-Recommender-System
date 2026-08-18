from app.voice.audio import SAMPLE_BYTES, SAMPLE_RATE, to_wav
from app.voice.provider import AudioBlob, Transcript

DEMO_TRANSCRIPT = (
    "This is a demo transcript, because no speech service is connected. "
    "Replace it with your own answer before sending."
)


class FakeSpeechProvider:
    """Hears a fixed sentence and speaks silence."""

    def __init__(self, text: str = DEMO_TRANSCRIPT, confidence: float | None = None) -> None:
        self._transcript = Transcript(text, confidence)
        self.heard: list[tuple[bytes, str]] = []
        self.spoken: list[str] = []

    async def transcribe(self, audio: bytes, mime: str, language: str = "en-IN") -> Transcript:
        self.heard.append((audio, mime))
        return self._transcript

    async def synthesize(self, text: str, voice: str | None = None) -> AudioBlob:
        self.spoken.append(text)
        return AudioBlob(to_wav(bytes(SAMPLE_RATE * SAMPLE_BYTES // 2)), "audio/wav")

    async def aclose(self) -> None:
        pass
