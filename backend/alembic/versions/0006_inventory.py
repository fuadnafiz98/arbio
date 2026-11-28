"""Inventory database: in-room and extra inventory items with holds and allocations."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, DATERANGE

revision = "0006_inventory"
down_revision = "0005_revisions_10_12"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "inventory_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("scope_type", sa.Text(), nullable=False),
        sa.Column("scope_id", sa.Text(), nullable=False),
        sa.Column("inventory_type", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("aliases", ARRAY(sa.Text()), nullable=False, server_default="{}"),
        sa.Column("category", sa.Text(), nullable=False, server_default="reusable"),
        sa.Column("quantity_total", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("quantity_available", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.Text(), nullable=False, server_default="available"),
        sa.Column("location", sa.Text()),
        sa.Column("instructions", sa.Text()),
        sa.Column("delivery_mode", sa.Text(), nullable=False, server_default="in_room"),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("fee_eur", sa.Numeric(10, 2)),
        sa.Column("notes", sa.Text()),
        sa.Column("source", sa.Text(), nullable=False, server_default="pack"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "organisation_id",
            "scope_type",
            "scope_id",
            "slug",
            "inventory_type",
            name="uq_inventory_items_scope_slug_type",
        ),
    )
    op.create_index("ix_inventory_items_organisation_id", "inventory_items", ["organisation_id"])
    op.create_index(
        "ix_inventory_items_scope",
        "inventory_items",
        ["organisation_id", "scope_type", "scope_id"],
    )

    op.create_table(
        "inventory_allocations",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column(
            "item_id",
            sa.BigInteger(),
            sa.ForeignKey("inventory_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("case_id", sa.BigInteger()),
        sa.Column("need_id", sa.BigInteger()),
        sa.Column("reservation_id", sa.Text()),
        sa.Column("unit_id", sa.Text()),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.Text(), nullable=False, server_default="held"),
        sa.Column("nights", DATERANGE()),
        sa.Column("decision_ticket_id", sa.BigInteger()),
        sa.Column("delivery_ticket_id", sa.BigInteger()),
        sa.Column("fee_eur", sa.Numeric(10, 2)),
        sa.Column("note", sa.Text()),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("released_at", TS),
    )
    op.create_index(
        "ix_inventory_allocations_organisation_id", "inventory_allocations", ["organisation_id"]
    )
    op.create_index("ix_inventory_allocations_item_id", "inventory_allocations", ["item_id"])
    op.create_index("ix_inventory_allocations_case_id", "inventory_allocations", ["case_id"])
    op.create_index(
        "ix_inventory_allocations_reservation_id", "inventory_allocations", ["reservation_id"]
    )
    op.create_index(
        "ix_inventory_allocations_decision_ticket_id",
        "inventory_allocations",
        ["decision_ticket_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_inventory_allocations_decision_ticket_id", table_name="inventory_allocations")
    op.drop_index("ix_inventory_allocations_reservation_id", table_name="inventory_allocations")
    op.drop_index("ix_inventory_allocations_case_id", table_name="inventory_allocations")
    op.drop_index("ix_inventory_allocations_item_id", table_name="inventory_allocations")
    op.drop_index("ix_inventory_allocations_organisation_id", table_name="inventory_allocations")
    op.drop_table("inventory_allocations")
    op.drop_index("ix_inventory_items_scope", table_name="inventory_items")
    op.drop_index("ix_inventory_items_organisation_id", table_name="inventory_items")
    op.drop_table("inventory_items")
