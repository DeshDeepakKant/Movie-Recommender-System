"""Deterministic providers for tests and for running the app without an API key."""

import hashlib
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ValidationError

from app.llm.prompting import load_prompt
from app.llm.provider import (
    CallContext,
    CallRecord,
    CallRecorder,
    EmbedTask,
    LLMOutputError,
    LLMResult,
    ModelTier,
)

MODEL = "fake"
# A fixed queue of replies, or a function from the user prompt to a reply
Replies = Sequence[Any] | Callable[[str], Any]


@dataclass(frozen=True)
class FakeCall:
    prompt_id: str
    system: str
    user: str
    model_tier: ModelTier


class FakeLLMProvider:
    """Replies with fixtures keyed by prompt id. The last fixture repeats."""

    def __init__(self, replies: Mapping[str, Replies], recorder: CallRecorder | None = None):
        self._replies = dict(replies)
        self._recorder = recorder
        self.calls: list[FakeCall] = []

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
    ) -> LLMResult[T]:
        replies = self._replies.get(prompt_id)
        if replies is None:
            raise KeyError(f"FakeLLMProvider has no reply for prompt {prompt_id!r}")
        used = sum(call.prompt_id == prompt_id for call in self.calls)
        self.calls.append(FakeCall(prompt_id, system, user, model_tier))
        reply = replies(user) if callable(replies) else replies[min(used, len(replies) - 1)]

        version = load_prompt(prompt_id).version
        error: str | None = None
        try:
            data = schema.model_validate(reply)
        except ValidationError as exc:
            error = str(exc)
            raise LLMOutputError(f"{prompt_id}: {exc}") from exc
        finally:
            if self._recorder is not None:
                await self._recorder.record(
                    CallRecord(
                        prompt_id=prompt_id,
                        prompt_version=version,
                        model=MODEL,
                        tokens_in=(len(system) + len(user)) // 4,
                        tokens_out=len(str(reply)) // 4,
                        cost_usd=Decimal(0),
                        latency_ms=0,
                        ok=error is None,
                        error=error,
                        context=context or CallContext(),
                    )
                )
        return LLMResult(
            data=data,
            prompt_id=prompt_id,
            prompt_version=version,
            model=MODEL,
            tokens_in=(len(system) + len(user)) // 4,
            tokens_out=len(str(reply)) // 4,
        )


def words(text: str) -> list[str]:
    """Split prose and identifiers: `parse_HTTPRequest` -> parse, http, request."""
    spaced = re.sub(r"([a-z0-9])([A-Z])|([A-Z]+)([A-Z][a-z])", r"\1\3 \2\4", text)
    return [word.lower() for word in re.findall(r"[A-Za-z]+|\d+", spaced)]


class FakeEmbeddingProvider:
    """Hashed bag of words: texts sharing words are close, which is enough for retrieval tests."""

    def __init__(self, dim: int) -> None:
        self._dim = dim

    async def embed(self, texts: Sequence[str], task: EmbedTask) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    async def verify_dimension(self) -> None:
        return None

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self._dim
        for word in words(text):
            digest = hashlib.blake2b(word.encode(), digest_size=8).digest()
            vector[int.from_bytes(digest, "big") % self._dim] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            vector[0] = norm = 1.0
        return [value / norm for value in vector]
