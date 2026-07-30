"""An analysed project, written straight to the database."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import EMBED_DIM
from app.core.crypto import TextCipher
from app.db.base import uuid7
from app.db.models import Claim, CodeChunk, CodeNode, Project, Repo, Resume, User
from app.llm.fake import FakeEmbeddingProvider

SOURCES = {
    "app/cache.py": "class Cache:\n    def get(self, key):\n        return self.redis.get(key)",
    "app/search.py": "def retrieve(query):\n    vector = embed(query)\n    return nearest(vector)",
    "app/chunker.py": "def split_pages(pages):\n    for page in pages:\n        yield page.text",
}


@dataclass(frozen=True)
class Seeded:
    project_id: UUID
    repo_id: UUID
    chunk_ids: dict[str, UUID]


async def seed_project(
    session: AsyncSession,
    email: str,
    *,
    name: str = "DocChat",
    authored_share: float = 1.0,
    resume: tuple[str, TextCipher] | None = None,
    signals: list[dict[str, str]] | None = None,
) -> Seeded:
    user = (await session.scalars(select(User).where(User.email == email))).one()
    resume_id = None
    if resume:
        text, cipher = resume
        row = Resume(
            user_id=user.id,
            filename="cv.pdf",
            text_encrypted=cipher.encrypt(text),
            status="parsed",
        )
        session.add(row)
        await session.flush()
        resume_id = row.id

    project = Project(
        user_id=user.id,
        resume_id=resume_id,
        name=name,
        description="",
        stack=["Python"],
        confirmed=True,
        claims=[],
    )
    project.repo = Repo(
        url=f"https://github.com/asha/{name.lower()}",
        status="done",
        commit_sha="a" * 40,
        signals=signals or [],
    )
    session.add(project)
    await session.flush()
    repo_id = project.repo.id

    vectors = await FakeEmbeddingProvider(EMBED_DIM).embed(list(SOURCES.values()), "document")
    chunk_ids = {}
    for rank, ((path, content), vector) in enumerate(zip(SOURCES.items(), vectors, strict=True), 1):
        node = CodeNode(
            id=uuid7(),
            repo_id=repo_id,
            kind="function",
            path=path,
            name=path.split("/")[-1].removesuffix(".py"),
            start_line=1,
            end_line=3,
            language="python",
            authored_share=authored_share,
            centrality=0.5,
            hotspot_rank=rank,
        )
        session.add(node)
        await session.flush()
        chunk = CodeChunk(
            id=uuid7(),
            repo_id=repo_id,
            node_id=node.id,
            path=path,
            start_line=1,
            end_line=3,
            content=content,
            content_hash="0" * 64,
            authored_share=authored_share,
            embedding=vector,
        )
        session.add(chunk)
        chunk_ids[path] = chunk.id
    project.claims = [
        Claim(
            text="Caches embeddings in Redis",
            kind="tech",
            status="supported",
            evidence_chunk_ids=[chunk_ids["app/cache.py"]],
            evidence=[{"path": "app/cache.py", "start_line": 1, "end_line": 3}],
        )
    ]
    await session.commit()
    return Seeded(project.id, repo_id, chunk_ids)
