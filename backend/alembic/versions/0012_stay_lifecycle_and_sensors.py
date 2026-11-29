"""Stay lifecycle timestamps and apartment sensors for pre-arrival / post-departure sweeps."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012_stay_lifecycle_and_sensors"
down_revision = "0011_operating_lessons"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.add_column("reservations", sa.Column("approved_checkin_at", TS))
    op.add_column("reservations", sa.Column("approved_checkout_at", TS))
    op.add_column("reservations", sa.Column("actual_checkin_at", TS))
    op.add_column("reservations", sa.Column("actual_checkout_at", TS))

    op.create_table(
        "unit_sensors",
        sa.Column("resource_id", sa.Text(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("unit_id", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text()),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="online"),
        sa.Column("battery", sa.Integer()),
        sa.Column("reading", JSONB(), nullable=False, server_default="{}"),
        sa.Column("last_seen_at", TS),
        sa.Column("raw", JSONB(), nullable=False, server_default="{}"),
    )
    op.create_index("ix_unit_sensors_organisation_id", "unit_sensors", ["organisation_id"])
    op.create_index("ix_unit_sensors_unit_id", "unit_sensors", ["unit_id"])


def downgrade() -> None:
    op.drop_table("unit_sensors")
    op.drop_column("reservations", "actual_checkout_at")
    op.drop_column("reservations", "actual_checkin_at")
    op.drop_column("reservations", "approved_checkout_at")
    op.drop_column("reservations", "approved_checkin_at")
