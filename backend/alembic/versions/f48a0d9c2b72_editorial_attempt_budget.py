"""Durable reservations for bounded editorial model calls.

Revision ID: f48a0d9c2b72
Revises: f46a0d9c2b71
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "f48a0d9c2b72"
down_revision = "f46a0d9c2b71"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "editorial_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True),
                  server_default=sa.text("gen_random_uuid()"), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.func.now(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("story_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("stories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("generation_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("editorial_generations.id", ondelete="SET NULL"), nullable=True),
        sa.Column("key_digest", sa.String(64), nullable=False),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("usage", postgresql.JSONB(), nullable=False),
        sa.UniqueConstraint("key_digest", name="uq_editorial_attempt_key"),
        sa.CheckConstraint("stage IN ('generate', 'review')", name="ck_editorial_attempt_stage"),
        sa.CheckConstraint("status IN ('reserved', 'succeeded', 'failed', 'stale')",
                           name="ck_editorial_attempt_status"),
    )
    op.create_index("ix_editorial_attempts_created_at", "editorial_attempts", ["created_at"])
    op.create_index("ix_editorial_attempts_story_stage", "editorial_attempts",
                    ["story_id", "stage", "created_at"])


def downgrade():
    op.drop_table("editorial_attempts")
