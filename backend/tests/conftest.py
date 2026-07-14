from collections.abc import Callable
from typing import Any

import pytest

from app.core.config import Settings

SettingsFactory = Callable[..., Settings]


@pytest.fixture(scope="session")
def make_settings() -> SettingsFactory:
    """Settings that ignore the developer's .env, pointing at closed ports by default."""

    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "database_url": "postgresql+asyncpg://nobody:nothing@127.0.0.1:1/none",
            "redis_url": "redis://127.0.0.1:1/0",
            "jwt_secret": "test-secret-that-is-long-enough-for-hs256",
            "data_encryption_key": "test-key-that-is-also-quite-long-enough",
            "llm_provider": "fake",
        }
        return Settings(_env_file=None, **(values | overrides))

    return factory
