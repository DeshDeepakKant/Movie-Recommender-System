import asyncio
import hashlib
from collections.abc import Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import SummaryCache
from app.llm.prompting import load_prompt, untrusted
from app.llm.provider import CallContext, LLMProvider, ModelTier
from app.llm.schemas import RepoSummary
from app.services.repo_analyzer.types import Chunk, SourceFile

TIER: ModelTier = "fast"
MAX_FILES = 10
MAX_README_CHARS = 6_000
CONCURRENCY = 4


class Summariser:
    """Summarises bottom-up (function, file, repo), reusing results for unchanged code.

    Only hotspots and the files around them are summarised. Those are what the interview
    asks about, and summarising every function of a large repo would cost far more.
    """

    def __init__(
        self,
        llm: LLMProvider,
        session_factory: async_sessionmaker[AsyncSession],
        context: CallContext,
    ) -> None:
        self._llm = llm
        self._session_factory = session_factory
        self._context = context
        self._prompt = load_prompt("repo_summarize")
        self._slots = asyncio.Semaphore(CONCURRENCY)

    async def summarise(
        self, hotspots: Sequence[Chunk], files: Sequence[SourceFile]
    ) -> tuple[dict[Chunk, RepoSummary], RepoSummary]:
        """Returns summaries of the hotspot chunks and one of the whole repo."""
        units = await asyncio.gather(*(self._chunk(chunk) for chunk in hotspots))
        by_chunk = dict(zip(hotspots, units, strict=True))

        paths = list(dict.fromkeys(chunk.path for chunk in hotspots))[:MAX_FILES]
        texts = await asyncio.gather(*(self._file(path, by_chunk) for path in paths))
        by_file = dict(zip(paths, texts, strict=True))
        return by_chunk, await self._repo(by_file, files)

    async def _chunk(self, chunk: Chunk) -> RepoSummary:
        lines = f"{chunk.start_line}-{chunk.end_line}"
        return await self._ask(
            "Unit: function or class\n"
            + untrusted("code", chunk.content, path=chunk.path, lines=lines)
        )

    async def _file(self, path: str, by_chunk: Mapping[Chunk, RepoSummary]) -> RepoSummary:
        parts = [
            f"Lines {chunk.start_line}-{chunk.end_line}: {summary.summary}"
            for chunk, summary in by_chunk.items()
            if chunk.path == path
        ]
        return await self._ask("Unit: file\n" + untrusted("code", "\n".join(parts), path=path))

    async def _repo(
        self, by_file: Mapping[str, RepoSummary], files: Sequence[SourceFile]
    ) -> RepoSummary:
        readme = next((f.text for f in files if f.path.lower().startswith("readme")), "")
        parts = [f"{path}: {summary.summary}" for path, summary in by_file.items()]
        tree = "\n".join(file.path for file in files[:200])
        return await self._ask(
            "Unit: repository\n"
            + untrusted("readme", readme[:MAX_README_CHARS])
            + "\n"
            + untrusted("file_list", tree)
            + "\n"
            + untrusted("code", "\n".join(parts))
        )

    async def _ask(self, user: str) -> RepoSummary:
        key = {
            "content_hash": hashlib.sha256(user.encode()).hexdigest(),
            "prompt_version": self._prompt.version,
            "model_tier": TIER,
        }
        async with self._slots:
            async with self._session_factory() as session:
                cached = await session.scalar(select(SummaryCache.data).filter_by(**key))
            if cached is not None:
                return RepoSummary.model_validate(cached)
            result = await self._llm.generate_json(
                prompt_id=self._prompt.id,
                system=self._prompt.system,
                user=user,
                schema=RepoSummary,
                model_tier=TIER,
                context=self._context,
            )
            async with self._session_factory() as session:
                row = insert(SummaryCache).values(**key, data=result.data.model_dump())
                await session.execute(row.on_conflict_do_nothing())
                await session.commit()
            return result.data
