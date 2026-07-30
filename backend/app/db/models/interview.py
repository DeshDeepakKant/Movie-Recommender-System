from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

RECOMMENDATIONS = "('strong', 'mixed', 'weak', 'insufficient_evidence')"


class Interview(Base):
    """LangGraph keeps the engine's own state in its checkpoint tables, keyed by this id."""

    __tablename__ = "interviews"
    __table_args__ = (
        CheckConstraint("mode IN ('interview', 'practice')", name="mode"),
        CheckConstraint(
            "status IN ('created', 'active', 'scoring', 'done', 'failed')", name="status"
        ),
    )

    candidate_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="created", index=True)
    error: Mapped[str | None] = mapped_column(Text)
    time_limit_s: Mapped[int]
    token_budget: Mapped[int]
    project_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid))
    # Copied, so past interviews stay readable after a project is renamed or deleted
    project_names: Mapped[list[str]] = mapped_column(ARRAY(Text))
    topic_plan: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    topics_covered: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime | None]
    ended_at: Mapped[datetime | None]

    turns: Mapped[list["Turn"]] = relationship(
        order_by="Turn.idx", cascade="all, delete-orphan", passive_deletes=True
    )


class Turn(Base):
    __tablename__ = "turns"
    __table_args__ = (
        UniqueConstraint("interview_id", "idx"),
        CheckConstraint("role IN ('interviewer', 'candidate')", name="role"),
    )

    interview_id: Mapped[UUID] = mapped_column(ForeignKey("interviews.id", ondelete="CASCADE"))
    idx: Mapped[int]
    role: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    topic_id: Mapped[str] = mapped_column(String(32))
    topic: Mapped[str] = mapped_column(Text)
    difficulty: Mapped[str] = mapped_column(String(2))
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # Never shown to the candidate: what a strong answer covers, and how an answer was judged
    expected_points: Mapped[list[str]] = mapped_column(JSONB, default=list)
    followup_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    spoken: Mapped[bool] = mapped_column(default=False)
    stt_confidence: Mapped[float | None]


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        CheckConstraint(f"recommendation IN {RECOMMENDATIONS}", name="recommendation"),
        CheckConstraint("decision IN ('advance', 'hold', 'reject')", name="decision"),
        # A decision always belongs to a person
        CheckConstraint("(decision IS NULL) = (decided_by IS NULL)", name="decided_by_human"),
    )

    interview_id: Mapped[UUID] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), unique=True
    )
    recommendation: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(Text)
    signals: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    decision: Mapped[str | None] = mapped_column(String(16))
    decided_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    prompt_versions: Mapped[dict[str, int]] = mapped_column(JSONB, default=dict)
    models: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)


class Score(Base):
    """One grade for one dimension. Human grades are added beside AI ones, never over them."""

    __tablename__ = "scores"
    __table_args__ = (
        UniqueConstraint(
            "interview_id", "dimension", "source", "grader_id", postgresql_nulls_not_distinct=True
        ),
        CheckConstraint("score BETWEEN 1 AND 4", name="score"),
        CheckConstraint("(source = 'human') = (grader_id IS NOT NULL)", name="source"),
    )

    interview_id: Mapped[UUID] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), index=True
    )
    dimension: Mapped[str] = mapped_column(String(32))
    score: Mapped[int]
    confidence: Mapped[float]
    quote: Mapped[str] = mapped_column(Text, default="")
    turn_id: Mapped[UUID | None] = mapped_column(ForeignKey("turns.id", ondelete="SET NULL"))
    code_ref: Mapped[str | None] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text)
    flagged: Mapped[bool] = mapped_column(default=False)
    source: Mapped[str] = mapped_column(String(8), default="ai")
    grader_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))


class EvalLabel(Base):
    """Human judgements collected for the evals (docs/EVALS.md)."""

    __tablename__ = "eval_labels"
    __table_args__ = (
        UniqueConstraint("item_type", "item_id", "grader_id"),
        CheckConstraint("item_type IN ('question', 'score')", name="item_type"),
    )

    item_type: Mapped[str] = mapped_column(String(16))
    item_id: Mapped[UUID]
    grader_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    labels: Mapped[dict[str, Any]] = mapped_column(JSONB)
