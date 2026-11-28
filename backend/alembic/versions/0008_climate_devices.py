"""Climate devices: the mock smart thermostats behind the weather check."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0008_climate_devices"
down_revision = "0007_ontology"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "climate_devices",
        sa.Column("resource_id", sa.Text(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("unit_id", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text()),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("capabilities", JSONB(), nullable=False, server_default="[]"),
        sa.Column("status", sa.Text(), nullable=False, server_default="online"),
        sa.Column("mode", sa.Text(), nullable=False, server_default="eco"),
        sa.Column("setpoint_c", sa.Float()),
        sa.Column("current_c", sa.Float()),
        sa.Column("rate_c_per_h", sa.Float(), nullable=False, server_default="1.5"),
        sa.Column("scheduled", JSONB()),
        sa.Column("changed_at", TS),
        sa.Column("last_seen_at", TS),
        sa.Column("raw", JSONB(), nullable=False, server_default="{}"),
    )
    op.create_index("ix_climate_devices_organisation_id", "climate_devices", ["organisation_id"])
    op.create_index("ix_climate_devices_unit_id", "climate_devices", ["unit_id"])


def downgrade() -> None:
    op.drop_table("climate_devices")
