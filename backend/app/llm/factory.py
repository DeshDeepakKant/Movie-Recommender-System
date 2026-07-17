from app.core.config import EMBED_DIM, Settings
from app.llm.demo import DEMO_REPLIES
from app.llm.fake import FakeEmbeddingProvider, FakeLLMProvider
from app.llm.gemini import GeminiEmbeddingProvider, GeminiProvider, create_client
from app.llm.provider import CallRecorder, EmbeddingProvider, LLMConfigError, LLMProvider


def _require(settings: Settings, *names: str) -> None:
    missing = [name.upper() for name in names if not getattr(settings, name)]
    if missing:
        raise LLMConfigError(f"LLM_PROVIDER=gemini needs {', '.join(missing)} to be set")


def build_llm(settings: Settings, recorder: CallRecorder) -> LLMProvider:
    if settings.llm_provider == "fake":
        return FakeLLMProvider(DEMO_REPLIES, recorder)
    _require(settings, "gemini_api_key", "llm_model_fast", "llm_model_strong")
    return GeminiProvider(
        create_client(settings.gemini_api_key.get_secret_value()),
        {"fast": settings.llm_model_fast, "strong": settings.llm_model_strong},
        settings.llm_prices,
        recorder,
        settings.llm_thinking_level,
    )


def build_embeddings(settings: Settings) -> EmbeddingProvider:
    if settings.embed_dim != EMBED_DIM:
        raise LLMConfigError(
            f"EMBED_DIM={settings.embed_dim} but code_chunks.embedding holds {EMBED_DIM} values"
        )
    if settings.llm_provider == "fake":
        return FakeEmbeddingProvider(settings.embed_dim)
    _require(settings, "gemini_api_key", "embed_model")
    return GeminiEmbeddingProvider(
        create_client(settings.gemini_api_key.get_secret_value()),
        settings.embed_model,
        settings.embed_dim,
    )
