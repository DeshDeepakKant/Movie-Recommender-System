import array
import io
import math
import os
import shutil
import subprocess
import wave

import pytest

from app.voice.audio import SAMPLE_RATE, decode, split_at_pauses, to_wav
from app.voice.provider import AudioError

# CI installs ffmpeg, so a skip there would hide a broken setup
needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None and not os.environ.get("CI"), reason="ffmpeg not installed"
)


def tone(seconds: float, volume: int = 8000) -> bytes:
    return array.array(
        "h",
        (int(volume * math.sin(n * 0.17)) for n in range(int(seconds * SAMPLE_RATE))),
    ).tobytes()


def seconds(pcm: bytes) -> float:
    return len(pcm) / 2 / SAMPLE_RATE


def encode(wav: bytes, arguments: list[str]) -> bytes:
    command = ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", *arguments, "pipe:1"]
    return subprocess.run(command, input=wav, capture_output=True, check=True).stdout


def test_short_recordings_stay_whole() -> None:
    assert split_at_pauses(tone(5), longest_s=28) == [tone(5)]


def test_long_recordings_are_cut_in_the_pause() -> None:
    speech = tone(24) + tone(1, volume=0) + tone(20)
    pieces = split_at_pauses(speech, longest_s=28)
    assert b"".join(pieces) == speech  # nothing lost, nothing repeated
    assert len(pieces) == 2
    assert 24 <= seconds(pieces[0]) <= 25


def test_every_piece_fits_the_limit_even_without_pauses() -> None:
    pieces = split_at_pauses(tone(95), longest_s=28)
    assert max(map(seconds, pieces)) <= 28
    assert sum(map(seconds, pieces)) == pytest.approx(95)


def test_wav_header() -> None:
    with wave.open(io.BytesIO(to_wav(tone(1)))) as wav:
        assert (wav.getnchannels(), wav.getframerate(), wav.getnframes()) == (1, 16_000, 16_000)


@needs_ffmpeg
@pytest.mark.parametrize(
    ("mime", "arguments"),
    [
        ("audio/webm", ["-c:a", "libopus", "-f", "webm"]),
        ("audio/mp4", ["-c:a", "aac", "-f", "mp4", "-movflags", "frag_keyframe+empty_moov"]),
        ("audio/wav", ["-f", "wav"]),
    ],
)
async def test_browser_formats_become_pcm(mime: str, arguments: list[str]) -> None:
    recording = encode(to_wav(tone(2)), arguments)
    assert seconds(await decode(recording, mime)) == pytest.approx(2, abs=0.2)  # AAC pads


@needs_ffmpeg
async def test_a_playlist_cannot_make_ffmpeg_open_other_files() -> None:
    playlist = b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfile:///etc/passwd\n#EXT-X-ENDLIST\n"
    for mime in ("audio/webm", "audio/ogg", "audio/mp4", "audio/mpeg", "audio/wav"):
        with pytest.raises(AudioError):
            await decode(playlist, mime)


async def test_unknown_formats_are_refused() -> None:
    with pytest.raises(AudioError, match="not supported"):
        await decode(b"x", "application/vnd.apple.mpegurl")
