"""Persist browser conversation state and voice sessions.

Revision ID: 0003_ui_contract
Revises: 0002_engine_schema
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003_ui_contract"
down_revision = "0002_engine_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("staff_read_at", sa.DateTime(timezone=True)))
    op.add_column(
        "conversations", sa.Column("pack_metadata", JSONB, nullable=False, server_default="{}")
    )
    op.add_column("messages", sa.Column("modality", sa.Text()))
    op.create_table(
        "call_sessions",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("body", JSONB, nullable=False),
    )
    op.create_table(
        "call_events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "session_id",
            sa.Text(),
            sa.ForeignKey("call_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("body", JSONB, nullable=False),
        sa.UniqueConstraint("session_id", "seq", name="uq_call_events_seq"),
    )


def downgrade() -> None:
    op.drop_table("call_events")
    op.drop_table("call_sessions")
    op.drop_column("messages", "modality")
    op.drop_column("conversations", "pack_metadata")
    op.drop_column("conversations", "staff_read_at")
