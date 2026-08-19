from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, status

from app.api.deps import CurrentUser
from app.api.schemas import SynthesizeIn, TranscriptOut
from app.core.rate_limit import check_limit
from app.voice.audio import DEMUXERS
from app.voice.provider import AudioError, SpeechError, SpeechProvider

router = APIRouter(prefix="/voice", tags=["voice"])

MAX_AUDIO_BYTES = 10 * 1024 * 1024
REQUESTS_PER_MINUTE = 20
UNAVAILABLE = "The speech service did not respond. You can type your answer instead."


async def get_speech(request: Request, user: CurrentUser) -> SpeechProvider:
    speech: SpeechProvider | None = request.app.state.speech
    if speech is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Voice is switched off")
    await check_limit(request.app.state.redis, "voice", str(user.id), REQUESTS_PER_MINUTE, 60)
    return speech


SpeechDep = Annotated[SpeechProvider, Depends(get_speech)]


@router.post("/transcribe")
async def transcribe(audio: UploadFile, speech: SpeechDep) -> TranscriptOut:
    """The recording is never stored: it exists only while this request runs."""
    mime = (audio.content_type or "").partition(";")[0].strip().lower()
    if mime not in DEMUXERS:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Unsupported audio format")
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "The recording is too large")
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The recording is empty")
    try:
        transcript = await speech.transcribe(data, mime)
    except AudioError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except SpeechError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, UNAVAILABLE) from exc
    return TranscriptOut(text=transcript.text, confidence=transcript.confidence)


@router.post(
    "/synthesize",
    response_class=Response,
    responses={200: {"content": {"audio/mpeg": {}, "audio/wav": {}}}},
)
async def synthesize(body: SynthesizeIn, speech: SpeechDep) -> Response:
    try:
        audio = await speech.synthesize(body.text)
    except SpeechError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, UNAVAILABLE) from exc
    return Response(audio.data, media_type=audio.mime, headers={"Cache-Control": "no-store"})
