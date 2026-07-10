"""Runs the real SDK against a fake HTTP transport, so request shapes are checked too."""

import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx2
import pytest
from google.genai import types

from app.core.config import ModelPrice, Settings
from app.llm.factory import build_embeddings, build_llm
from app.llm.gemini import GeminiEmbeddingProvider, GeminiProvider, create_client
from app.llm.prompting import load_prompt
from app.llm.provider import (
    CallContext,
    CallRecord,
    LLMConfigError,
    LLMError,
    LLMOutputError,
    LLMResult,
)
from app.llm.schemas import ResumeParse

VALID = {"projects": [], "skills": ["Python"], "links": [], "injection_detected": False}
PRICES = {"fast-model": ModelPrice(input=Decimal("0.30"), output=Decimal("2.50"))}


class Recorder:
    def __init__(self) -> None:
        self.calls: list[CallRecord] = []

    async def record(self, call: CallRecord) -> None:
        self.calls.append(call)


class FakeApi:
    """Serves canned responses in order and keeps the requests."""

    def __init__(self, *responses: httpx2.Response) -> None:
        self._responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        options = types.HttpOptions(
            httpx_async_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle)),
            retry_options=types.HttpRetryOptions(attempts=3, initial_delay=0.001, jitter=0.001),
        )
        self.client = create_client("test-key", options)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append({"url": str(request.url), **json.loads(request.content)})
        return self._responses.pop(0)


def reply(content: object, **usage: int) -> httpx2.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    counts = {"promptTokenCount": 1000, "candidatesTokenCount": 100, "thoughtsTokenCount": 300}
    return httpx2.Response(
        200,
        json={
            "candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}],
            "usageMetadata": counts | usage,
        },
    )


def failure(code: int) -> httpx2.Response:
    return httpx2.Response(code, json={"error": {"code": code, "status": "X", "message": "no"}})


async def generate(
    api: FakeApi, recorder: Recorder, context: CallContext | None = None, level: str | None = None
) -> LLMResult[ResumeParse]:
    models = {"fast": "fast-model", "strong": "strong-model"}
    provider = GeminiProvider(api.client, models, PRICES, recorder, level)
    prompt = load_prompt("resume_parse")
    return await provider.generate_json(
        prompt_id=prompt.id,
        system=prompt.system,
        user="resume text",
        schema=ResumeParse,
        model_tier="fast",
        context=context,
    )


async def test_success_validates_and_records_cost_including_thinking() -> None:
    api, recorder = FakeApi(reply(VALID)), Recorder()
    context = CallContext(interview_id=uuid4())
    result = await generate(api, recorder, context, level="low")

    assert result.data.skills == ["Python"]
    [call] = recorder.calls
    assert (call.ok, call.tokens_in, call.tokens_out) == (True, 1000, 400)
    assert call.cost_usd == Decimal("0.0013")  # 1000 * 0.30/1M + 400 * 2.50/1M
    assert call.context == context

    [request] = api.requests
    config = request["generationConfig"]
    assert "models/fast-model:generateContent" in request["url"]
    assert config["responseMimeType"] == "application/json"
    assert config["responseJsonSchema"]["title"] == "ResumeParse"
    assert list(config["thinkingConfig"].values()) == ["LOW"]
    assert "interview system" in request["systemInstruction"]["parts"][0]["text"]
    assert "resume text" not in json.dumps(request["systemInstruction"])


async def test_invalid_reply_is_repaired_once_with_the_error() -> None:
    api, recorder = FakeApi(reply({"skills": "Python"}), reply(VALID)), Recorder()
    result = await generate(api, recorder)

    assert result.data.skills == ["Python"]
    assert [call.ok for call in recorder.calls] == [False, True]
    repair = api.requests[1]["contents"][0]["parts"][0]["text"]
    assert "projects: Field required" in repair


async def test_second_invalid_reply_fails_loudly() -> None:
    api, recorder = FakeApi(reply("not json"), reply("still not json")), Recorder()
    with pytest.raises(LLMOutputError):
        await generate(api, recorder)
    assert [call.ok for call in recorder.calls] == [False, False]


async def test_blocked_reply_without_text_counts_as_invalid() -> None:
    blocked = {"candidates": [{"finishReason": "SAFETY"}]}
    api = FakeApi(httpx2.Response(200, json=blocked), httpx2.Response(200, json=blocked))
    with pytest.raises(LLMOutputError):
        await generate(api, Recorder())


async def test_rate_limits_and_server_errors_are_retried() -> None:
    api, recorder = FakeApi(failure(429), failure(503), reply(VALID)), Recorder()
    await generate(api, recorder)
    assert len(api.requests) == 3
    assert [call.ok for call in recorder.calls] == [True]


async def test_client_errors_are_not_retried() -> None:
    api, recorder = FakeApi(failure(400)), Recorder()
    with pytest.raises(LLMError, match="400"):
        await generate(api, recorder)
    assert len(api.requests) == 1
    assert recorder.calls[0].error == "400 X"


def vectors(count: int, dim: int) -> httpx2.Response:
    return httpx2.Response(200, json={"embeddings": [{"values": [0.5] * dim}] * count})


async def test_embeddings_are_batched_one_content_per_text() -> None:
    api = FakeApi(vectors(50, 4), vectors(1, 4))
    provider = GeminiEmbeddingProvider(api.client, "gemini-embedding-2", 4)
    result = await provider.embed([f"text {i}" for i in range(51)], "document")

    assert len(result) == 51
    first = api.requests[0]["requests"]
    assert len(first) == 50
    assert first[0]["content"]["parts"][0]["text"] == "title: none | text: text 0"
    assert first[0]["outputDimensionality"] == 4


async def test_wrong_embedding_dimension_gives_a_clear_error() -> None:
    api = FakeApi(vectors(1, 3072))
    with pytest.raises(LLMConfigError, match="EMBED_DIM is 768 but gemini-embedding-2 returned"):
        await GeminiEmbeddingProvider(api.client, "gemini-embedding-2", 768).verify_dimension()


def test_gemini_without_a_key_is_refused(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(LLMConfigError, match="GEMINI_API_KEY, LLM_MODEL_FAST"):
        build_llm(make_settings(llm_provider="gemini"), Recorder())


def test_embed_dim_must_match_the_column(make_settings: Callable[..., Settings]) -> None:
    with pytest.raises(LLMConfigError, match="code_chunks"):
        build_embeddings(make_settings(llm_provider="fake", embed_dim=1536))
