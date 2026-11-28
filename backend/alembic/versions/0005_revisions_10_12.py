"""Revisions 10–12: playbook_rules, ranking, two queues, UTC timezones, delayed delivery."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision = "0005_revisions_10_12"
down_revision = "0004_ui_event_links"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    # Two event queues (live, background).
    op.add_column("events", sa.Column("queue", sa.Text(), nullable=False, server_default="live"))
    op.create_index(
        "ix_events_queue_lane", "events", ["organisation_id", "queue", "status", "at", "id"]
    )

    # Property timezone and task schedule timezone.
    op.add_column(
        "properties",
        sa.Column("timezone", sa.Text(), nullable=False, server_default="Europe/Berlin"),
    )
    op.add_column(
        "scheduled_tasks",
        sa.Column("schedule_tz", sa.Text(), nullable=False, server_default="Europe/Berlin"),
    )

    # Case ranking columns.
    op.add_column(
        "cases", sa.Column("rank_band", sa.Integer(), nullable=False, server_default="3")
    )
    op.add_column(
        "cases", sa.Column("rank_score", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "cases", sa.Column("rank_reasons", JSONB(), nullable=False, server_default="[]")
    )
    op.add_column("cases", sa.Column("ranked_at", TS))

    # Need ruleset & lane tracking.
    op.add_column(
        "needs", sa.Column("ruleset_seq", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("needs", sa.Column("step_id", sa.Text()))
    op.add_column(
        "needs", sa.Column("step_turns", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "needs", sa.Column("lane", sa.Text(), nullable=False, server_default="constrained")
    )

    # Fault playbook, lane, and ranking columns.
    op.add_column("faults", sa.Column("playbook_id", sa.Text()))
    op.add_column("faults", sa.Column("playbook_version_id", sa.BigInteger()))
    op.add_column(
        "faults", sa.Column("ruleset_seq", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("faults", sa.Column("step", sa.Text()))
    op.add_column(
        "faults", sa.Column("step_turns", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "faults", sa.Column("lane", sa.Text(), nullable=False, server_default="constrained")
    )
    op.add_column(
        "faults", sa.Column("rank_band", sa.Integer(), nullable=False, server_default="3")
    )
    op.add_column(
        "faults", sa.Column("rank_score", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "faults", sa.Column("rank_reasons", JSONB(), nullable=False, server_default="[]")
    )

    # Ticket ranking columns.
    op.add_column(
        "tickets", sa.Column("rank_band", sa.Integer(), nullable=False, server_default="3")
    )
    op.add_column(
        "tickets", sa.Column("rank_score", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column(
        "tickets", sa.Column("rank_reasons", JSONB(), nullable=False, server_default="[]")
    )

    # Decision lane, rule_ids, snapshot, snapshot_hash.
    op.add_column("decisions", sa.Column("lane", sa.Text()))
    op.add_column(
        "decisions",
        sa.Column("rule_ids", ARRAY(sa.BigInteger()), nullable=False, server_default="{}"),
    )
    op.add_column("decisions", sa.Column("snapshot", JSONB()))
    op.add_column("decisions", sa.Column("snapshot_hash", sa.Text()))

    # Outbound calls delayed delivery for notify undo window.
    op.add_column("outbound_calls", sa.Column("deliver_after", TS))
    op.add_column("outbound_calls", sa.Column("decision_id", sa.BigInteger()))

    # Playbook situation_types.
    op.add_column(
        "playbooks",
        sa.Column("situation_types", ARRAY(sa.Text()), nullable=False, server_default="{}"),
    )

    # Playbook rules and ruleset sequence metadata.
    op.create_table(
        "playbook_rules",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("playbook_id", sa.Text()),
        sa.Column("step", sa.Text()),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("when", JSONB(), nullable=False, server_default="{}"),
        sa.Column("then", JSONB(), nullable=False, server_default="{}"),
        sa.Column("why", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Text(), nullable=False, server_default="seed"),
        sa.Column("evidence", JSONB(), nullable=False, server_default="[]"),
        sa.Column("backtest", JSONB()),
        sa.Column("approved_by", sa.Text()),
        sa.Column("active_from_seq", sa.Integer()),
        sa.Column("retired_at_seq", sa.Integer()),
        sa.Column("fired", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("met_after", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("overridden", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("shadow_agree", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("shadow_disagree", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_playbook_rules_organisation_id", "playbook_rules", ["organisation_id"])
    op.create_index("ix_playbook_rules_playbook_id", "playbook_rules", ["playbook_id"])

    op.create_table(
        "ruleset_meta",
        sa.Column("organisation_id", sa.Uuid(), primary_key=True),
        sa.Column("seq", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("ruleset_meta")
    op.drop_index("ix_playbook_rules_playbook_id", table_name="playbook_rules")
    op.drop_index("ix_playbook_rules_organisation_id", table_name="playbook_rules")
    op.drop_table("playbook_rules")
    op.drop_column("playbooks", "situation_types")
    op.drop_column("outbound_calls", "decision_id")
    op.drop_column("outbound_calls", "deliver_after")
    op.drop_column("decisions", "snapshot_hash")
    op.drop_column("decisions", "snapshot")
    op.drop_column("decisions", "rule_ids")
    op.drop_column("decisions", "lane")
    op.drop_column("tickets", "rank_reasons")
    op.drop_column("tickets", "rank_score")
    op.drop_column("tickets", "rank_band")
    op.drop_column("faults", "rank_reasons")
    op.drop_column("faults", "rank_score")
    op.drop_column("faults", "rank_band")
    op.drop_column("faults", "lane")
    op.drop_column("faults", "step_turns")
    op.drop_column("faults", "step")
    op.drop_column("faults", "ruleset_seq")
    op.drop_column("faults", "playbook_version_id")
    op.drop_column("faults", "playbook_id")
    op.drop_column("needs", "lane")
    op.drop_column("needs", "step_turns")
    op.drop_column("needs", "step_id")
    op.drop_column("needs", "ruleset_seq")
    op.drop_column("cases", "ranked_at")
    op.drop_column("cases", "rank_reasons")
    op.drop_column("cases", "rank_score")
    op.drop_column("cases", "rank_band")
    op.drop_column("scheduled_tasks", "schedule_tz")
    op.drop_column("properties", "timezone")
    op.drop_index("ix_events_queue_lane", table_name="events")
    op.drop_column("events", "queue")
