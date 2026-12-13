"""Question bank table, and level and cluster on roles.

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if insp.has_table("questions"):  # a development database file that already got these changes by itself
        if "level" not in [c["name"] for c in insp.get_columns("roles")]:
            op.add_column("roles", sa.Column("level", sa.Integer(), nullable=False, server_default="3"))
            op.add_column("roles", sa.Column("cluster", sa.String(40), nullable=False, server_default=""))
        return
    op.create_table(
        "questions",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("type", sa.String(12), nullable=False),
        sa.Column("skill", sa.String(40), nullable=False),
        sa.Column("cluster", sa.String(40), nullable=False, server_default=""),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("rubric", JSON, nullable=False),
        sa.Column("options", JSON, nullable=False),
        sa.Column("answer", JSON, nullable=False),
        sa.Column("minutes", sa.Float(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(12), nullable=False, server_default="approved"),
        sa.Column("source", sa.String(20), nullable=False, server_default="import"),
        sa.Column("created_at", sa.Float(), nullable=False),
        sa.Column("updated_at", sa.Float(), nullable=False),
    )
    op.create_index("ix_questions_type", "questions", ["type"])
    op.create_index("ix_questions_skill", "questions", ["skill"])
    op.create_index("ix_questions_level", "questions", ["level"])
    op.create_index("ix_questions_status", "questions", ["status"])
    op.add_column("roles", sa.Column("level", sa.Integer(), nullable=False, server_default="3"))
    op.add_column("roles", sa.Column("cluster", sa.String(40), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("roles", "cluster")
    op.drop_column("roles", "level")
    op.drop_table("questions")
