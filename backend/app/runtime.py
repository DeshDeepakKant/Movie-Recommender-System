"""Long-lived objects shared by the API process and the worker."""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.crypto import TextCipher
from app.llm.factory import build_embeddings, build_llm
from app.llm.provider import EmbeddingProvider, LLMProvider
from app.llm.recorder import DbCallRecorder


@dataclass(frozen=True)
class Runtime:
    settings: Settings
    session_factory: async_sessionmaker[AsyncSession]
    llm: LLMProvider
    embeddings: EmbeddingProvider
    cipher: TextCipher


def build_runtime(settings: Settings, session_factory: async_sessionmaker[AsyncSession]) -> Runtime:
    return Runtime(
        settings=settings,
        session_factory=session_factory,
        llm=build_llm(settings, DbCallRecorder(session_factory)),
        embeddings=build_embeddings(settings),
        cipher=TextCipher(settings.data_encryption_key),
    )
