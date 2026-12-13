"""When each invitation email was sent (so the dashboard can show that the link was sent).

Revision ID: 0009
Revises: 0008
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A development database file may already have the column (development databases add new columns by themselves).
    if "invite_sent_at" in [c["name"] for c in sa.inspect(op.get_bind()).get_columns("invitations")]:
        return
    op.add_column("invitations", sa.Column("invite_sent_at", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("invitations", "invite_sent_at")
