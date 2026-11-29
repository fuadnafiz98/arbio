"""Persist planning facts, checkout confirmations and run decisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, TSTZRANGE, ExcludeConstraint

revision = "0007_peak_planner"
down_revision = "0006_investigation"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "planning_work",
        sa.Column("ticket_id", sa.BigInteger(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("unit_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("arrival_reservation_id", sa.Text()),
        sa.Column("departure_reservation_id", sa.Text()),
        sa.Column("window_start", TS, nullable=False),
        sa.Column("window_end", TS, nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=False),
        sa.Column("started_at", TS),
        sa.Column("person_key", sa.Text()),
        sa.Column("reserved_period", TSTZRANGE()),
        sa.Column("reason_code", sa.Text()),
        sa.Column("reason", sa.Text()),
        sa.Column("model", sa.Text()),
        sa.Column(
            "declined_worker_ids", ARRAY(sa.BigInteger()), nullable=False, server_default="{}"
        ),
        sa.Column("updated_at", TS, nullable=False),
        ExcludeConstraint(
            ("organisation_id", "="),
            ("person_key", "="),
            ("reserved_period", "&&"),
            name="planning_person_no_overlap",
        ),
        ExcludeConstraint(
            ("organisation_id", "="),
            ("unit_id", "="),
            ("reserved_period", "&&"),
            name="planning_unit_no_overlap",
        ),
    )
    op.create_index("ix_planning_work_organisation_id", "planning_work", ["organisation_id"])
    op.create_table(
        "planning_checkouts",
        sa.Column("organisation_id", sa.Uuid(), primary_key=True),
        sa.Column("reservation_id", sa.Text(), primary_key=True),
        sa.Column("unit_id", sa.Text(), nullable=False),
        sa.Column("event_id", sa.BigInteger(), nullable=False),
        sa.Column("confirmed_at", TS, nullable=False),
    )
    op.create_table(
        "planning_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("organisation_id", sa.Uuid(), nullable=False),
        sa.Column("request_key", sa.Text()),
        sa.Column("trigger", sa.Text(), nullable=False),
        sa.Column("unit_ids", ARRAY(sa.Text()), nullable=False),
        sa.Column("model", sa.Text()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("organisation_id", "request_key", name="uq_planning_run_request"),
    )
    op.create_index("ix_planning_runs_organisation_id", "planning_runs", ["organisation_id"])
    op.execute("""
        INSERT INTO planning_checkouts (organisation_id, reservation_id, unit_id, event_id, confirmed_at)
        SELECT DISTINCT ON (r.organisation_id, r.resource_id)
            r.organisation_id, r.resource_id, r.unit_id, e.id, e.at
        FROM reservations AS r
        JOIN events AS e ON e.organisation_id = r.organisation_id
            AND COALESCE(e.refs->>'reservation_id', e.refs->>'reservationResourceId') = r.resource_id
        WHERE r.lifecycle_state IN ('post_checkout', 'checked_out', 'completed')
            AND e.kind = 'checkout' AND e.status = 'done'
        ORDER BY r.organisation_id, r.resource_id, e.at, e.id
    """)
    op.execute("""
        INSERT INTO scheduled_tasks
            (organisation_id, name, handler, params, schedule_kind, schedule_value,
             next_run_at, created_by, protected)
        SELECT DISTINCT u.organisation_id, 'operations_plan', 'operations_plan', '{}'::jsonb, 'interval',
            '1h', coalesce(s.now, now()), 'seed', true
        FROM units AS u
        LEFT JOIN sim_state AS s ON s.organisation_id = u.organisation_id
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM task_runs WHERE task_id IN (
            SELECT id FROM scheduled_tasks WHERE name = 'operations_plan' AND created_by = 'seed'
        )
    """)
    op.execute("DELETE FROM scheduled_tasks WHERE name = 'operations_plan' AND created_by = 'seed'")
    op.drop_table("planning_runs")
    op.drop_table("planning_checkouts")
    op.drop_table("planning_work")
