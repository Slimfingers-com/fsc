"""Persist editorial drafts and separate advisory assessments.

Revision ID: f46a0d9c2b71
Revises: e8c3f5a1b7d2
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f46a0d9c2b71"
down_revision = "e8c3f5a1b7d2"
branch_labels = None
depends_on = None


def base_columns():
    return (
        sa.Column("id", postgresql.UUID(as_uuid=True),
                  server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )


def upgrade():
    op.create_table(
        "editorial_generations", *base_columns(),
        sa.Column("story_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("stories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("input_digest", sa.String(64), nullable=False),
        sa.Column("draft_digest", sa.String(64), nullable=False),
        sa.Column("selected_input", postgresql.JSONB(), nullable=False),
        sa.Column("draft", postgresql.JSONB(), nullable=False),
        sa.Column("decision", postgresql.JSONB(), nullable=False),
        sa.Column("provider", sa.String(100), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("usage", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint("story_id", "input_digest", "draft_digest",
                            name="uq_editorial_generation_version"),
    )
    op.create_index("ix_editorial_generations_story_id", "editorial_generations", ["story_id"])
    op.create_table(
        "editorial_assessments", *base_columns(),
        sa.Column("generation_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("editorial_generations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("review_digest", sa.String(64), nullable=False),
        sa.Column("reviewer_model", sa.String(100), nullable=False),
        sa.Column("reviewer_version", sa.String(100), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("report", postgresql.JSONB(), nullable=False),
        sa.Column("usage", postgresql.JSONB(), nullable=False),
    )
    op.create_index("ix_editorial_assessments_generation_id", "editorial_assessments",
                    ["generation_id"])


def downgrade():
    op.drop_table("editorial_assessments")
    op.drop_table("editorial_generations")
