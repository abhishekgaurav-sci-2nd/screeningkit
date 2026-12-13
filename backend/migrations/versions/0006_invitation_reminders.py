"""Which reminder emails were sent for each invitation.

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A development database file may already have the column (development databases add new columns by themselves).
    if "reminders" in [c["name"] for c in sa.inspect(op.get_bind()).get_columns("invitations")]:
        return
    op.add_column("invitations", sa.Column("reminders", sa.Integer(), nullable=False, server_default=sa.text("0")))


def downgrade() -> None:
    op.drop_column("invitations", "reminders")
