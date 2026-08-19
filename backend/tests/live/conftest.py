"""Real API calls, using the keys in the repo-root .env. Run with `make test-live`."""

import os

import pytest

from app.core.config import Settings
from app.llm.provider import CallRecord


class PrintRecorder:
    async def record(self, call: CallRecord) -> None:
        print(f"{call.prompt_id} {call.model} ${call.cost_usd} {call.latency_ms} ms ok={call.ok}")


@pytest.fixture
def recorder() -> PrintRecorder:
    return PrintRecorder()


@pytest.fixture
def env_settings() -> Settings:
    """Whatever the repo-root .env says, with placeholders for what live tests don't use."""
    os.environ.setdefault("DATABASE_URL", "unused")
    os.environ.setdefault("REDIS_URL", "unused")
    os.environ.setdefault("JWT_SECRET", "unused-in-live-tests-but-must-be-long")
    os.environ.setdefault("DATA_ENCRYPTION_KEY", "unused-in-live-tests-but-must-be-long")
    return Settings()


@pytest.fixture
def live_settings(env_settings: Settings) -> Settings:
    settings = env_settings.model_copy(update={"llm_provider": "gemini"})
    if not settings.gemini_api_key.get_secret_value():
        pytest.skip("GEMINI_API_KEY is not set")
    return settings
