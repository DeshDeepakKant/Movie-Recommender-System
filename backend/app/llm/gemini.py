"""The only module that imports google.genai."""

import time
from collections.abc import Mapping, Sequence
from decimal import Decimal

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.core.config import ModelPrice
from app.llm.prompting import load_prompt
from app.llm.provider import (
    CallContext,
    CallRecord,
    CallRecorder,
    EmbedTask,
    LLMConfigError,
    LLMError,
    LLMOutputError,
    LLMResult,
    ModelTier,
)

REQUEST_TIMEOUT_MS = 120_000
EMBED_BATCH_SIZE = 50
MILLION = Decimal(1_000_000)


def create_client(
    api_key: str, http_options: types.HttpOptions | None = None, attempts: int = 5
) -> genai.Client:
    """A client that retries 408, 429, 5xx and network errors with exponential backoff."""
    options = http_options or types.HttpOptions()
    options.timeout = REQUEST_TIMEOUT_MS
    options.retry_options = options.retry_options or types.HttpRetryOptions(attempts=attempts)
    return genai.Client(api_key=api_key, vertexai=False, http_options=options)


def cost_of(
    prices: Mapping[str, ModelPrice], model: str, tokens_in: int, tokens_out: int
) -> Decimal | None:
    price = prices.get(model)
    if price is None:
        return None
    return (price.input * tokens_in + price.output * tokens_out) / MILLION


class GeminiProvider:
    def __init__(
        self,
        client: genai.Client,
        models: Mapping[ModelTier, str],
        prices: Mapping[str, ModelPrice],
        recorder: CallRecorder,
        thinking_level: str | None = None,
    ) -> None:
        self._client = client
        self._models = models
        self._prices = prices
        self._recorder = recorder
        self._thinking_level = thinking_level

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
        call = _Call(self, prompt_id, self._models[model_tier], context or CallContext())
        config = types.GenerateContentConfig(
            system_instruction=system,
            # Gemini 3.5+ ignores temperature; it still matters for older models
            temperature=temperature,
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            thinking_config=types.ThinkingConfig(
                thinking_level=types.ThinkingLevel(self._thinking_level.upper())
            )
            if self._thinking_level
            else None,
        )
        try:
            return await call.run(user, config, schema)
        except ValidationError as first_error:
            repair = (
                f"{user}\n\nYour previous reply was rejected because it did not match the schema:\n"
                f"{_describe(first_error)}\nReply again with corrected JSON only."
            )
            try:
                return await call.run(repair, config, schema)
            except ValidationError as exc:
                raise LLMOutputError(f"{prompt_id}: {_describe(exc)}") from exc


class _Call:
    """One prompt sent to one model; every attempt is recorded."""

    def __init__(
        self, provider: GeminiProvider, prompt_id: str, model: str, context: CallContext
    ) -> None:
        self._provider = provider
        self._prompt_id = prompt_id
        self._version = load_prompt(prompt_id).version
        self._model = model
        self._context = context

    async def run[T: BaseModel](
        self, user: str, config: types.GenerateContentConfig, schema: type[T]
    ) -> LLMResult[T]:
        started = time.perf_counter()
        try:
            response = await self._provider._client.aio.models.generate_content(
                model=self._model, contents=user, config=config
            )
        except errors.APIError as exc:
            await self._record(started, 0, 0, error=f"{exc.code} {exc.status}")
            raise LLMError(f"{self._prompt_id}: Gemini returned {exc.code} {exc.status}") from exc

        usage = response.usage_metadata or types.GenerateContentResponseUsageMetadata()
        tokens_in = usage.prompt_token_count or 0
        # Thinking tokens are billed as output
        tokens_out = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
        try:
            # text is None when the reply was blocked; "" then fails validation like bad JSON
            data = schema.model_validate_json(response.text or "")
        except ValidationError as exc:
            await self._record(started, tokens_in, tokens_out, error=_describe(exc))
            raise
        await self._record(started, tokens_in, tokens_out)
        return LLMResult(
            data=data,
            prompt_id=self._prompt_id,
            prompt_version=self._version,
            model=self._model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
        )

    async def _record(
        self, started: float, tokens_in: int, tokens_out: int, error: str | None = None
    ) -> None:
        await self._provider._recorder.record(
            CallRecord(
                prompt_id=self._prompt_id,
                prompt_version=self._version,
                model=self._model,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_of(self._provider._prices, self._model, tokens_in, tokens_out),
                latency_ms=round((time.perf_counter() - started) * 1000),
                ok=error is None,
                error=error,
                context=self._context,
            )
        )


def _describe(error: ValidationError) -> str:
    """Field paths and messages only: the rejected values may contain candidate data."""
    issues = error.errors(include_url=False, include_input=False, include_context=False)
    return "; ".join(f"{'.'.join(map(str, i['loc'])) or 'reply'}: {i['msg']}" for i in issues)


class GeminiEmbeddingProvider:
    def __init__(self, client: genai.Client, model: str, dim: int) -> None:
        self._client = client
        self._model = model
        self._dim = dim

    async def embed(self, texts: Sequence[str], task: EmbedTask) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            vectors += await self._embed_batch(texts[start : start + EMBED_BATCH_SIZE], task)
        return vectors

    async def verify_dimension(self) -> None:
        """Fail at startup, not halfway through an analysis, if EMBED_DIM is wrong."""
        await self.embed(["dimension check"], "query")

    async def _embed_batch(self, texts: Sequence[str], task: EmbedTask) -> list[list[float]]:
        try:
            response = await self._client.aio.models.embed_content(
                model=self._model,
                # One Content per text: plain strings would be merged into a single vector
                contents=[
                    types.Content(parts=[types.Part(text=_with_task(text, task))]) for text in texts
                ],
                config=types.EmbedContentConfig(output_dimensionality=self._dim),
            )
        except errors.APIError as exc:
            raise LLMError(f"embed: Gemini returned {exc.code} {exc.status}") from exc
        vectors = [embedding.values or [] for embedding in response.embeddings or []]
        if len(vectors) != len(texts):
            raise LLMError(f"embed: sent {len(texts)} texts but got {len(vectors)} vectors")
        for vector in vectors:
            if len(vector) != self._dim:
                raise LLMConfigError(
                    f"EMBED_DIM is {self._dim} but {self._model} returned {len(vector)} values. "
                    "Fix EMBED_DIM, and migrate code_chunks.embedding to the same size."
                )
        return vectors


def _with_task(text: str, task: EmbedTask) -> str:
    """gemini-embedding-2 reads the task from the text; it rejects the task_type field."""
    if task == "query":
        return f"task: search result | query: {text}"
    return f"title: none | text: {text}"
