from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CodeChunk


@dataclass(frozen=True)
class ChunkHit:
    chunk: CodeChunk
    similarity: float  # cosine, 1.0 is identical


async def search_chunks(
    session: AsyncSession,
    repo_ids: Sequence[UUID],
    query: Sequence[float],
    *,
    limit: int = 5,
    min_authored_share: float = 0.0,
) -> list[ChunkHit]:
    """Nearest chunks within the given repos."""
    # The index is shared by all repos: keep scanning until enough rows pass the filters
    await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    distance = CodeChunk.embedding.cosine_distance(list(query))
    rows = await session.execute(
        select(CodeChunk, distance)
        .where(CodeChunk.repo_id.in_(repo_ids), CodeChunk.authored_share >= min_authored_share)
        .order_by(distance)
        .limit(limit)
    )
    return [ChunkHit(chunk, 1 - float(dist)) for chunk, dist in rows]
