from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
# Size of the code_chunks.embedding column. Changing it needs a migration and a re-analysis.
EMBED_DIM = 768


class ModelPrice(BaseModel):
    """USD per million tokens, paid tier. Output includes thinking tokens."""

    input: Decimal
    output: Decimal


def _default_prices() -> dict[str, ModelPrice]:
    # https://ai.google.dev/gemini-api/docs/pricing
    table = {
        "gemini-3.5-flash-lite": ("0.30", "2.50"),
        "gemini-3.8-flash": ("0.75", "3.75"),  # 1.50 / 7.50 from 2027-01-01
        "gemini-helium": ("1.50", "7.50"),
        "gemini-4-carbon": ("4.00", "20.00"),
    }
    return {
        model: ModelPrice(input=Decimal(i), output=Decimal(o)) for model, (i, o) in table.items()
    }


class Settings(BaseSettings):
    """Runtime configuration. Environment variables win over the repo-root .env file."""

    # env_ignore_empty: a blank line copied from .env.example means "use the default"
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", extra="ignore", env_ignore_empty=True
    )

    database_url: str
    redis_url: str

    jwt_secret: SecretStr = Field(min_length=32)
    access_token_ttl: timedelta = timedelta(minutes=15)
    refresh_token_ttl: timedelta = timedelta(days=7)
    # Encrypts resume text. Changing it makes stored resumes unreadable.
    data_encryption_key: SecretStr = Field(min_length=32)
    resume_retention: timedelta = timedelta(days=90)

    # Hard stop for one interview, thinking tokens included
    interview_token_budget: int = 250_000

    # "fake" runs the whole app offline with canned, deterministic output
    llm_provider: Literal["gemini", "fake"] = "gemini"
    gemini_api_key: SecretStr = SecretStr("")
    llm_model_fast: str = ""
    llm_model_strong: str = ""
    llm_thinking_level: Literal["minimal", "low", "medium", "high", "xhigh"] | None = None
    llm_prices: dict[str, ModelPrice] = Field(default_factory=_default_prices)
    embed_model: str = ""
    embed_dim: int = EMBED_DIM

    # "fake" hears a fixed sentence and speaks silence; "off" hides voice in the UI
    voice_provider: Literal["gyani", "fake", "off"] = "off"
    voice_provider_api_key: SecretStr = SecretStr("")
    voice_name: str = "Kaveri"

    # The built web client, served at / when set (deploy/Dockerfile sets it). Unset in development.
    web_dist: Path | None = None
