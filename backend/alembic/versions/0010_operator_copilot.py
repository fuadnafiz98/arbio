"""Private operator chats and confirmed assignment proposals."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0010_operator_copilot"
down_revision = "0009_merge_operations"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def _id():
    return sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True)


def _org():
    return sa.Column("organisation_id", sa.Uuid, nullable=False)


def _created():
    return sa.Column("created_at", TS, nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "copilot_chats",
        _id(),
        _org(),
        sa.Column("operator_sub", sa.Text, nullable=False),
        sa.Column("case_id", sa.BigInteger),
        sa.Column("reservation_id", sa.Text),
        sa.Column("title", sa.Text, nullable=False),
        _created(),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_copilot_chat_owner", "copilot_chats", ["organisation_id", "operator_sub"])
    op.create_table(
        "copilot_turns",
        _id(),
        _org(),
        sa.Column("chat_id", sa.BigInteger, sa.ForeignKey("copilot_chats.id"), nullable=False),
        sa.Column("request_id", sa.Text, nullable=False),
        sa.Column("request_hash", sa.Text, nullable=False),
        sa.Column("question", sa.Text, nullable=False),
        sa.Column("ticket_ids", ARRAY(sa.BigInteger), nullable=False),
        sa.Column("apply_requested", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("answer", sa.Text),
        sa.Column("progress", JSONB, nullable=False, server_default="[]"),
        sa.Column("sources", JSONB, nullable=False, server_default="[]"),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("answered_at", TS),
        _created(),
        sa.UniqueConstraint("chat_id", "request_id"),
    )
    op.create_table(
        "copilot_proposals",
        _id(),
        _org(),
        sa.Column("turn_id", sa.BigInteger, sa.ForeignKey("copilot_turns.id"), nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("tickets", JSONB, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("applied_at", TS),
        _created(),
    )
    for table in ("copilot_chats", "copilot_turns", "copilot_proposals"):
        op.create_index(f"ix_{table}_organisation_id", table, ["organisation_id"])
    op.create_index("ix_copilot_proposals_turn_id", "copilot_proposals", ["turn_id"])


def downgrade() -> None:
    for table in ("copilot_proposals", "copilot_turns", "copilot_chats"):
        op.drop_table(table)
