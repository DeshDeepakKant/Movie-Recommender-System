"""Turns browser recordings into short WAV clips. Nothing outlives the call."""

import array
import asyncio
import io
import tempfile
import wave
from pathlib import Path

from app.voice.provider import AudioError

SAMPLE_RATE = 16_000
SAMPLE_BYTES = 2
MAX_DURATION_S = 300
FFMPEG_TIMEOUT_S = 60
# Naming the demuxer stops ffmpeg from guessing, so an upload cannot pose as a playlist
# that makes it open other files or URLs
DEMUXERS = {
    "audio/webm": "matroska",
    "audio/ogg": "ogg",
    "audio/mp4": "mov",
    "audio/mpeg": "mp3",
    "audio/wav": "wav",
}


async def decode(audio: bytes, mime: str) -> bytes:
    """16 kHz mono 16-bit PCM."""
    demuxer = DEMUXERS.get(mime)
    if demuxer is None:
        raise AudioError("This audio format is not supported.")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "recording"  # MP4 cannot be read from a pipe
        await asyncio.to_thread(source.write_bytes, audio)
        process = await asyncio.create_subprocess_exec(
            *("ffmpeg", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file,pipe"),
            *("-f", demuxer, "-i", str(source), "-map", "0:a:0", "-t", str(MAX_DURATION_S + 1)),
            *("-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1"),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            async with asyncio.timeout(FFMPEG_TIMEOUT_S):
                pcm, _ = await process.communicate()
        except TimeoutError as exc:
            raise AudioError("This recording could not be read.") from exc
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
    if process.returncode != 0 or not pcm:
        raise AudioError("This recording could not be read.")
    if len(pcm) > MAX_DURATION_S * SAMPLE_RATE * SAMPLE_BYTES:
        raise AudioError(f"Recordings can be at most {MAX_DURATION_S // 60} minutes long.")
    return pcm


def split_at_pauses(pcm: bytes, longest_s: float, search_s: float = 8.0) -> list[bytes]:
    """Cut into pieces no longer than `longest_s`, at the quietest moment near each limit."""
    window = SAMPLE_RATE // 10
    samples = array.array("h", pcm[: len(pcm) // SAMPLE_BYTES * SAMPLE_BYTES])
    longest, search = int(longest_s * SAMPLE_RATE), int(search_s * SAMPLE_RATE)
    pieces, start = [], 0
    while len(samples) - start > longest:
        candidates = range(start + longest - search, start + longest - window, window)
        quietest = min(candidates, key=lambda at: sum(map(abs, samples[at : at + window])))
        cut = quietest + window // 2
        pieces.append(samples[start:cut].tobytes())
        start = cut
    pieces.append(samples[start:].tobytes())
    return pieces


def to_wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_BYTES)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)
    return buffer.getvalue()
