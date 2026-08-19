"""Gnani.ai for real. Needs VOICE_PROVIDER_API_KEY in the repo-root .env, and ffmpeg."""

import io
import re
import wave
from collections.abc import AsyncIterator

import pytest

from app.core.config import Settings
from app.voice.audio import SAMPLE_RATE, decode, to_wav
from app.voice.gyani import GyaniSpeechProvider

pytestmark = pytest.mark.live

SENTENCE = "The worker retries the job three times before it gives up."


@pytest.fixture
async def gyani(env_settings: Settings) -> AsyncIterator[GyaniSpeechProvider]:
    key = env_settings.voice_provider_api_key.get_secret_value()
    if not key:
        pytest.skip("VOICE_PROVIDER_API_KEY is not set")
    provider = GyaniSpeechProvider(key, env_settings.voice_name)
    yield provider
    await provider.aclose()


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", text.lower()))


async def test_synthesise_then_transcribe_a_wav(gyani: GyaniSpeechProvider) -> None:
    spoken = await gyani.synthesize(SENTENCE)
    wav = to_wav(await decode(spoken.data, spoken.mime))
    with wave.open(io.BytesIO(wav)) as clip:
        assert clip.getnframes() / SAMPLE_RATE > 1

    heard = await gyani.transcribe(wav, "audio/wav")
    print(f"heard: {heard.text!r}")
    assert len(words(heard.text) & words(SENTENCE)) >= len(words(SENTENCE)) // 2
    assert heard.confidence is None  # the API reports none; see docs/VOICE_PROVIDER.md


async def test_silence_is_an_empty_transcript(gyani: GyaniSpeechProvider) -> None:
    heard = await gyani.transcribe(to_wav(bytes(SAMPLE_RATE * 2)), "audio/wav")
    assert heard.text == ""
