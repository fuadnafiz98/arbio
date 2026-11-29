"""Operational Auto-Ontology: predicates, systems, edges, and rule predicate links."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0007_ontology"
down_revision = "0006_inventory"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "ontology_predicates",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("value_type", sa.Text(), nullable=False),
        sa.Column("allowed_values", JSONB()),
        sa.Column("resolver_kind", sa.Text(), nullable=False, server_default="fact_store"),
        sa.Column("resolver_spec", JSONB(), nullable=False, server_default="{}"),
        sa.Column("scope_level", sa.Text(), nullable=False, server_default="unit"),
        sa.Column("visibility", sa.Text(), nullable=False, server_default="admin"),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("evidence", JSONB(), nullable=False, server_default="[]"),
        sa.Column("certified_by", sa.Text()),
        sa.Column("certified_at", TS),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organisation_id", "slug", name="uq_ontology_predicates_org_slug"),
    )
    op.create_index(
        "ix_ontology_predicates_organisation_id", "ontology_predicates", ["organisation_id"]
    )

    op.create_table(
        "ontology_systems",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("scope_type", sa.Text(), nullable=False),
        sa.Column("scope_id", sa.Text(), nullable=False),
        sa.Column("system_kind", sa.Text(), nullable=False),
        sa.Column("owner_party", sa.Text(), nullable=False),
        sa.Column("owner_ref", sa.Text()),
        sa.Column("hard_no_touch", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("preferred_trade", sa.Text()),
        sa.Column("preferred_vendor_id", sa.BigInteger()),
        sa.Column("attributes", JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("evidence", JSONB(), nullable=False, server_default="[]"),
        sa.Column("certified_by", sa.Text()),
        sa.Column("certified_at", TS),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "organisation_id",
            "scope_type",
            "scope_id",
            "system_kind",
            name="uq_ontology_systems_scope_kind",
        ),
    )
    op.create_index("ix_ontology_systems_organisation_id", "ontology_systems", ["organisation_id"])
    op.create_index(
        "ix_ontology_systems_scope",
        "ontology_systems",
        ["organisation_id", "scope_type", "scope_id"],
    )

    op.create_table(
        "ontology_edges",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("from_type", sa.Text(), nullable=False),
        sa.Column("from_key", sa.Text(), nullable=False),
        sa.Column("relation", sa.Text(), nullable=False),
        sa.Column("to_type", sa.Text(), nullable=False),
        sa.Column("to_key", sa.Text(), nullable=False),
        sa.Column("scope_type", sa.Text()),
        sa.Column("scope_id", sa.Text()),
        sa.Column("conditions", JSONB(), nullable=False, server_default="{}"),
        sa.Column("params", JSONB(), nullable=False, server_default="{}"),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("evidence", JSONB(), nullable=False, server_default="[]"),
        sa.Column("certified_by", sa.Text()),
        sa.Column("certified_at", TS),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_ontology_edges_organisation_id", "ontology_edges", ["organisation_id"])
    op.create_index(
        "ix_ontology_edges_from",
        "ontology_edges",
        ["organisation_id", "from_key", "relation"],
    )

    op.add_column("playbook_rules", sa.Column("ontology_predicate_id", sa.BigInteger()))
    op.create_index(
        "ix_playbook_rules_ontology_predicate_id",
        "playbook_rules",
        ["ontology_predicate_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_playbook_rules_ontology_predicate_id", table_name="playbook_rules")
    op.drop_column("playbook_rules", "ontology_predicate_id")
    op.drop_index("ix_ontology_edges_from", table_name="ontology_edges")
    op.drop_index("ix_ontology_edges_organisation_id", table_name="ontology_edges")
    op.drop_table("ontology_edges")
    op.drop_index("ix_ontology_systems_scope", table_name="ontology_systems")
    op.drop_index("ix_ontology_systems_organisation_id", table_name="ontology_systems")
    op.drop_table("ontology_systems")
    op.drop_index("ix_ontology_predicates_organisation_id", table_name="ontology_predicates")
    op.drop_table("ontology_predicates")
