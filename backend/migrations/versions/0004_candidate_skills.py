"""Candidate skills on invitations (the skills the candidate lists on their resume).

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    # A development database file may already have the column (development databases add new columns by themselves).
    if "skills" in [c["name"] for c in sa.inspect(op.get_bind()).get_columns("invitations")]:
        return
    op.add_column("invitations", sa.Column("skills", JSON, nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    op.drop_column("invitations", "skills")
