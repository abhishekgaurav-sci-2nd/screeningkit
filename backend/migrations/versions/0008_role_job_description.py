"""The job description on each role (required for new roles; adaptive interviews are written from it).

Revision ID: 0008
Revises: 0007
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A development database file may already have the column (development databases add new columns by themselves).
    if "job_description" in [c["name"] for c in sa.inspect(op.get_bind()).get_columns("roles")]:
        return
    op.add_column("roles", sa.Column("job_description", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("roles", "job_description")
