"""Versioned, unpublished editorial generations and advisory assessments."""
from uuid import UUID

from sqlalchemy import Boolean, ForeignKey, Index, String, UniqueConstraint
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
