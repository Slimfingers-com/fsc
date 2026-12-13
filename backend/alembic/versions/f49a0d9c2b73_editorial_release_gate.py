"""Separate exact-generation editorial publication authorizations.

Revision ID: f49a0d9c2b73
Revises: f48a0d9c2b72
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f49a0d9c2b73"
down_revision = "f48a0d9c2b72"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "editorial_releases",
        sa.Column("id", postgresql.UUID(as_uuid=True),
                  server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("story_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("stories.id", ondelete="CASCADE"), nullable=False),
        sa.Column("generation_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("editorial_generations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("assessment_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("editorial_assessments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("review_digest", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(100), nullable=False),
        sa.Column("authorized_by", sa.String(100), nullable=False),
        sa.Column("authorized_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_editorial_release_active_story", "editorial_releases", ["story_id"],
                    unique=True, postgresql_where=sa.text("deleted_at IS NULL"))
    op.create_index("ix_editorial_releases_generation_id", "editorial_releases", ["generation_id"])
    op.create_index("ix_editorial_releases_assessment_id", "editorial_releases", ["assessment_id"])


def downgrade():
    op.drop_table("editorial_releases")
