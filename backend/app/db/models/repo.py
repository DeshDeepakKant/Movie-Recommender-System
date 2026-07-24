from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import EMBED_DIM
from app.db.base import Base


class Repo(Base):
    __tablename__ = "repos"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'queued', 'running', 'done', 'failed')", name="status"
        ),
    )

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True
    )
    url: Mapped[str] = mapped_column(String(300))
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    stage: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    summary: Mapped[str | None] = mapped_column(Text)
    signals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)


class RepoJob(Base):
    """One analysis attempt."""

    __tablename__ = "repo_jobs"

    repo_id: Mapped[UUID] = mapped_column(ForeignKey("repos.id", ondelete="CASCADE"), index=True)
    arq_job_id: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)


class CodeNode(Base):
    __tablename__ = "code_nodes"
    __table_args__ = (Index(None, "repo_id", "path"),)

    repo_id: Mapped[UUID] = mapped_column(ForeignKey("repos.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(16))
    path: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    start_line: Mapped[int]
    end_line: Mapped[int]
    language: Mapped[str] = mapped_column(String(16))
    authored_share: Mapped[float]
    centrality: Mapped[float]
    hotspot_rank: Mapped[int | None]


class CodeEdge(Base):
    __tablename__ = "code_edges"

    repo_id: Mapped[UUID] = mapped_column(ForeignKey("repos.id", ondelete="CASCADE"), index=True)
    src_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("code_nodes.id", ondelete="CASCADE"), index=True
    )
    dst_node_id: Mapped[UUID] = mapped_column(
        ForeignKey("code_nodes.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))


class CodeChunk(Base):
    __tablename__ = "code_chunks"
    __table_args__ = (
        Index(None, "repo_id", "path"),
        Index(
            "ix_code_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    repo_id: Mapped[UUID] = mapped_column(ForeignKey("repos.id", ondelete="CASCADE"))
    node_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("code_nodes.id", ondelete="SET NULL"), index=True
    )
    path: Mapped[str] = mapped_column(Text)
    start_line: Mapped[int]
    end_line: Mapped[int]
    content: Mapped[str] = mapped_column(Text)  # secrets redacted
    content_hash: Mapped[str] = mapped_column(String(64))
    authored_share: Mapped[float]
    summary: Mapped[str | None] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBED_DIM))


class SummaryCache(Base):
    """Summaries keyed by what was summarised, so re-analysing the same code costs nothing."""

    __tablename__ = "summary_cache"
    __table_args__ = (UniqueConstraint("content_hash", "prompt_version", "model_tier"),)

    content_hash: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[int]
    model_tier: Mapped[str] = mapped_column(String(16))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
