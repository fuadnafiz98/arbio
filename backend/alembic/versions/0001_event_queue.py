"""Create the organisation-scoped event queue."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001_event_queue"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "events",
        sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.Column("sender_type", sa.Text),
        sa.Column("refs", JSONB, nullable=False),
        sa.Column("text", sa.Text),
        sa.Column("dedupe_key", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="queued"),
        sa.UniqueConstraint("organisation_id", "dedupe_key", name="uq_events_org_dedupe"),
    )
    op.create_index("ix_events_queue", "events", ["organisation_id", "status", "at", "id"])


def downgrade() -> None:
    op.drop_table("events")
