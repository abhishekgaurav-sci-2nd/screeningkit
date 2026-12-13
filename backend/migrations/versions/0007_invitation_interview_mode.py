"""The interview mode (adaptive or question bank) chosen for each invitation.

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A development database file may already have the column (development databases add new columns by themselves).
    if "interview_mode" in [c["name"] for c in sa.inspect(op.get_bind()).get_columns("invitations")]:
        return
    op.add_column("invitations", sa.Column("interview_mode", sa.String(10), nullable=False, server_default=sa.text("'bank'")))


def downgrade() -> None:
    op.drop_column("invitations", "interview_mode")
