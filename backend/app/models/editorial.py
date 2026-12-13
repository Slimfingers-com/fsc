"""Versioned, unpublished editorial generations and advisory assessments."""
from datetime import datetime
from uuid import UUID

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import BaseModel


class EditorialGeneration(BaseModel):
    __tablename__ = "editorial_generations"
    __table_args__ = (
        UniqueConstraint("story_id", "input_digest", "draft_digest",
                         name="uq_editorial_generation_version"),
        Index("ix_editorial_generations_story_id", "story_id"),
    )

    story_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("stories.id", ondelete="CASCADE"), nullable=False,
    )
    input_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    draft_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    selected_input: Mapped[dict] = mapped_column(JSONB, nullable=False)
    draft: Mapped[dict] = mapped_column(JSONB, nullable=False)
    decision: Mapped[dict] = mapped_column(JSONB, nullable=False)
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    usage: Mapped[dict] = mapped_column(JSONB, nullable=False)


class EditorialAssessment(BaseModel):
    __tablename__ = "editorial_assessments"
    __table_args__ = (
        Index("ix_editorial_assessments_generation_id", "generation_id"),
    )

    generation_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("editorial_generations.id", ondelete="CASCADE"), nullable=False,
    )
    review_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewer_model: Mapped[str] = mapped_column(String(100), nullable=False)
    reviewer_version: Mapped[str] = mapped_column(String(100), nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    report: Mapped[dict] = mapped_column(JSONB, nullable=False)
    usage: Mapped[dict] = mapped_column(JSONB, nullable=False)


class EditorialAttempt(BaseModel):
    """Durable call reservation; failures and abandoned reservations count too."""
    __tablename__ = "editorial_attempts"
    __table_args__ = (
        UniqueConstraint("key_digest", name="uq_editorial_attempt_key"),
        CheckConstraint("stage IN ('generate', 'review')", name="ck_editorial_attempt_stage"),
        CheckConstraint("status IN ('reserved', 'succeeded', 'failed', 'stale')",
                        name="ck_editorial_attempt_status"),
        Index("ix_editorial_attempts_created_at", "created_at"),
        Index("ix_editorial_attempts_story_stage", "story_id", "stage", "created_at"),
    )

    story_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("stories.id", ondelete="SET NULL"), nullable=True,
    )
    generation_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("editorial_generations.id", ondelete="SET NULL"), nullable=True,
    )
    key_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    stage: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    usage: Mapped[dict] = mapped_column(JSONB, nullable=False)
