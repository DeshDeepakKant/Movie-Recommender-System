"""Provider-agnostic interfaces. Nothing outside app/llm imports a vendor SDK."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal, Protocol
from uuid import UUID

from pydantic import BaseModel

ModelTier = Literal["fast", "strong"]
EmbedTask = Literal["document", "query"]


class LLMError(Exception):
    """The provider could not produce a usable result."""


class LLMOutputError(LLMError):
    """The model's output did not match the schema, even after one repair attempt."""


class LLMConfigError(LLMError):
    """A required setting (API key, model id) is missing or inconsistent."""


@dataclass(frozen=True)
class CallContext:
    """What a call was made for, so cost can be attributed."""

    interview_id: UUID | None = None
    repo_id: UUID | None = None


@dataclass(frozen=True)
class CallRecord:
    prompt_id: str
    prompt_version: int
    model: str
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal | None  # None when the model is missing from the price table
    latency_ms: int
    ok: bool
    error: str | None = None
    context: CallContext = field(default_factory=CallContext)


class CallRecorder(Protocol):
    async def record(self, call: CallRecord) -> None: ...


@dataclass(frozen=True)
class LLMResult[T: BaseModel]:
    data: T
    prompt_id: str
    prompt_version: int
    model: str
    tokens_in: int
    tokens_out: int


class LLMProvider(Protocol):
    async def generate_json[T: BaseModel](
        self,
        *,
        prompt_id: str,
        system: str,
        user: str,
        schema: type[T],
        model_tier: ModelTier,
        temperature: float = 0.2,
        context: CallContext | None = None,
    ) -> LLMResult[T]: ...


class EmbeddingProvider(Protocol):
    async def embed(self, texts: Sequence[str], task: EmbedTask) -> list[list[float]]: ...

    async def verify_dimension(self) -> None:
        """Raise LLMConfigError if vectors would not fit the database column."""
