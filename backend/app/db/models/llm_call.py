from decimal import Decimal
from uuid import UUID

from sqlalchemy import Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LLMCall(Base):
    """One attempt at one prompt. Ids are not foreign keys: cost history outlives user data."""

    __tablename__ = "llm_calls"

    interview_id: Mapped[UUID | None] = mapped_column(index=True)
    repo_id: Mapped[UUID | None] = mapped_column(index=True)
    prompt_id: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[int]
    model: Mapped[str] = mapped_column(String(128))
    tokens_in: Mapped[int]
    tokens_out: Mapped[int]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int]
    ok: Mapped[bool]
    error: Mapped[str | None] = mapped_column(Text)
