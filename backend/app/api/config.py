from fastapi import APIRouter

from app.api.deps import SettingsDep
from app.api.schemas import ConfigOut

router = APIRouter(tags=["config"])


@router.get("/config")
async def get_config(settings: SettingsDep) -> ConfigOut:
    """What the UI needs to know before anyone signs in."""
    return ConfigOut(
        demo_mode=settings.llm_provider == "fake",
        voice_enabled=settings.voice_provider != "off",
    )
