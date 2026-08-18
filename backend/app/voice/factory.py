from app.core.config import Settings
from app.voice.fake import FakeSpeechProvider
from app.voice.provider import SpeechProvider


def build_speech(settings: Settings) -> SpeechProvider | None:
    """None when voice is switched off."""
    match settings.voice_provider:
        case "fake":
            return FakeSpeechProvider()
        case "off":
            return None
