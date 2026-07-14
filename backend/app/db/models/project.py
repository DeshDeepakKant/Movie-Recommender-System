from typing import Any
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, LargeBinary, String, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.db.models.repo import Repo


class Resume(Base):
    __tablename__ = "resumes"
    __table_args__ = (
        CheckConstraint("status IN ('uploaded', 'parsing', 'parsed', 'failed')", name="status"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    text_encrypted: Mapped[bytes] = mapped_column(LargeBinary)
    parsed_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="uploaded")
    error: Mapped[str | None] = mapped_column(Text)
    prompt_version: Mapped[int | None]

    @property
    def skills(self) -> list[str]:
        return list((self.parsed_json or {}).get("skills", []))


class Project(Base):
    __tablename__ = "projects"

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    resume_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("resumes.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    stack: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    confirmed: Mapped[bool] = mapped_column(default=False)

    claims: Mapped[list["Claim"]] = relationship(
        order_by="Claim.id", cascade="all, delete-orphan", lazy="selectin"
    )
    repo: Mapped[Repo | None] = relationship(cascade="all, delete-orphan", lazy="selectin")


class Claim(Base):
    __tablename__ = "claims"
    __table_args__ = (
        CheckConstraint("kind IN ('metric', 'feature', 'tech')", name="kind"),
        CheckConstraint("status IN ('supported', 'unverified')", name="status"),
    )

    project_id: Mapped[UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="unverified")
    evidence_chunk_ids: Mapped[list[UUID]] = mapped_column(ARRAY(Uuid), default=list)
    # [{path, start_line, end_line}], copied from the chunks so the UI needs no extra query
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
