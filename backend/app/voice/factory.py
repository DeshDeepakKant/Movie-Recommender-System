from app.core.config import Settings
from app.voice.fake import FakeSpeechProvider
from app.voice.gyani import GyaniSpeechProvider
from app.voice.provider import SpeechProvider


def build_speech(settings: Settings) -> SpeechProvider | None:
    """None when voice is switched off."""
    match settings.voice_provider:
        case "gyani":
            key = settings.voice_provider_api_key.get_secret_value()
            if not key:
                raise ValueError("VOICE_PROVIDER=gyani needs VOICE_PROVIDER_API_KEY")
            return GyaniSpeechProvider(key, settings.voice_name)
        case "fake":
            return FakeSpeechProvider()
        case "off":
            return None
