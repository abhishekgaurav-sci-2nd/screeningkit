"""Clients, the client's rounds and the results marked on them, and on each role: its client, the client's own requirement
number, the secondary skills and whether it is open or closed.

Roles that exist already are mapped to one client when the application starts.

Revision ID: 0010
Revises: 0009
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("clients"):
        op.create_table(
            "clients",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("email", sa.String(320), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="active"),
            sa.Column("created_at", sa.Float(), nullable=False),
        )
    if not insp.has_table("candidates"):
        op.create_table(
            "candidates",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("first_name", sa.String(100), nullable=False),
            sa.Column("last_name", sa.String(100), nullable=False, server_default=""),
            sa.Column("email", sa.String(320), nullable=False),
            sa.Column("phone", sa.String(30), nullable=False, server_default=""),
            sa.Column("skills", sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("resume_name", sa.String(255), nullable=True),
            sa.Column("resume_key", sa.String(300), nullable=True),
            sa.Column("created_at", sa.Float(), nullable=False),
            sa.Column("updated_at", sa.Float(), nullable=False),
        )
        op.create_index("ix_candidates_email", "candidates", ["email"], unique=True)  # the email is the unique key (lower case)
    if not insp.has_table("client_rounds"):
        op.create_table(
            "client_rounds",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("client_id", sa.String(32), sa.ForeignKey("clients.id"), nullable=False, index=True),
            sa.Column("name", sa.String(60), nullable=False),
            sa.Column("position", sa.Integer(), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        )
    if not insp.has_table("journey_marks"):
        op.create_table(
            "journey_marks",
            sa.Column("invitation_id", sa.String(32), sa.ForeignKey("invitations.id"), primary_key=True),
            sa.Column("round_id", sa.String(32), sa.ForeignKey("client_rounds.id"), primary_key=True),
            sa.Column("result", sa.String(20), nullable=False),
            sa.Column("when_at", sa.Float(), nullable=True),
            sa.Column("updated_at", sa.Float(), nullable=False),
        )
    if "candidate_id" not in [c["name"] for c in insp.get_columns("invitations")]:
        with op.batch_alter_table("invitations") as batch:
            batch.add_column(sa.Column("candidate_id", sa.String(32), nullable=True))
            batch.create_foreign_key("fk_invitations_candidate_id", "candidates", ["candidate_id"], ["id"])
            batch.create_index("ix_invitations_candidate_id", ["candidate_id"])
    if "open_link" not in [c["name"] for c in insp.get_columns("invitations")]:
        op.add_column("invitations", sa.Column("open_link", sa.Boolean(), nullable=False, server_default=sa.false()))  # a 24-hour test link
    have = [c["name"] for c in insp.get_columns("roles")]  # a development database file may have added them already
    with op.batch_alter_table("roles") as batch:
        if "secondary_skills" not in have:
            batch.add_column(sa.Column("secondary_skills", sa.JSON().with_variant(sa.dialects.postgresql.JSONB(), "postgresql"),
                                       nullable=False, server_default=sa.text("'[]'")))
        if "client_id" not in have:
            batch.add_column(sa.Column("client_id", sa.String(32), nullable=True))
            batch.create_foreign_key("fk_roles_client_id", "clients", ["client_id"], ["id"])
            batch.create_index("ix_roles_client_id", ["client_id"])
        if "status" not in have:
            batch.add_column(sa.Column("status", sa.String(10), nullable=False, server_default="open"))
        if "client_req_number" not in have:
            batch.add_column(sa.Column("client_req_number", sa.String(60), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("invitations", "open_link")
    with op.batch_alter_table("invitations") as batch:
        batch.drop_index("ix_invitations_candidate_id")
        batch.drop_constraint("fk_invitations_candidate_id", type_="foreignkey")
        batch.drop_column("candidate_id")
    with op.batch_alter_table("roles") as batch:
        batch.drop_index("ix_roles_client_id")
        batch.drop_constraint("fk_roles_client_id", type_="foreignkey")
        batch.drop_column("status")
        batch.drop_column("client_req_number")
        batch.drop_column("client_id")
        batch.drop_column("secondary_skills")
    op.drop_table("journey_marks")
    op.drop_table("candidates")
    op.drop_table("client_rounds")
    op.drop_table("clients")
