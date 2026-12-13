"""Coding question bank.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("coding_problems"):  # a development database that already got it by itself
        return
    op.create_table(
        "coding_problems",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("skill", sa.String(40), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("visible", JSON, nullable=False),
        sa.Column("hidden", JSON, nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="approved"),
        sa.Column("source", sa.String(20), nullable=False, server_default="import"),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_coding_problems_skill", "coding_problems", ["skill"])
    op.create_index("ix_coding_problems_level", "coding_problems", ["level"])
    op.create_index("ix_coding_problems_status", "coding_problems", ["status"])


def downgrade() -> None:
    op.drop_table("coding_problems")
