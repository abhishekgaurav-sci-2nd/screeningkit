"""Platform settings changed on the Admin screen (the looking-away limit first).

Revision ID: 0011
Revises: 0010
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("app_settings"):
        op.create_table(
            "app_settings",
            sa.Column("key", sa.String(60), primary_key=True),
            sa.Column("value", sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"), nullable=False),
            sa.Column("updated_by", sa.String(200), nullable=False, server_default=""),
            sa.Column("updated_at", sa.Float(), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("app_settings")
