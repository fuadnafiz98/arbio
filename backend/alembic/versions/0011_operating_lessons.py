"""Audited assignment corrections, completed evidence and scoped operating lessons."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011_operating_lessons"
down_revision = "0010_operator_copilot"
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def _id():
    return sa.Column("id", sa.BigInteger, sa.Identity(), primary_key=True)


def _org():
    return sa.Column("organisation_id", sa.Uuid, nullable=False)


def upgrade() -> None:
    op.create_table(
        "assignment_corrections",
        _id(),
        _org(),
        sa.Column("ticket_id", sa.BigInteger, sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("case_id", sa.BigInteger),
        sa.Column("property_id", sa.Text, nullable=False),
        sa.Column("work_type", sa.Text, nullable=False),
        sa.Column("scope", sa.Text, nullable=False),
        sa.Column("owner_ref", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("actor_sub", sa.Text, nullable=False),
        sa.Column("actor_name", sa.Text, nullable=False),
        sa.Column("before", JSONB, nullable=False),
        sa.Column("assigned_at", TS, nullable=False),
        sa.CheckConstraint("scope IN ('once', 'property')", name="ck_assignment_correction_scope"),
    )
    op.create_index(
        "ix_assignment_correction_ticket",
        "assignment_corrections",
        ["organisation_id", "ticket_id", "id"],
    )
    op.create_table(
        "operating_lesson_runs",
        _id(),
        _org(),
        sa.Column("trigger", sa.Text, nullable=False),
        sa.Column("actor_sub", sa.Text, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("candidates", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_table(
        "operating_lessons",
        _id(),
        _org(),
        sa.Column(
            "correction_id",
            sa.BigInteger,
            sa.ForeignKey("assignment_corrections.id"),
            nullable=False,
        ),
        sa.Column("source_ticket_id", sa.BigInteger, sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("source_case_id", sa.BigInteger),
        sa.Column("source_event_id", sa.BigInteger),
        sa.Column(
            "review_run_id",
            sa.BigInteger,
            sa.ForeignKey("operating_lesson_runs.id"),
            nullable=False,
        ),
        sa.Column("property_id", sa.Text, nullable=False),
        sa.Column("work_type", sa.Text, nullable=False),
        sa.Column("owner_ref", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("evidence", JSONB, nullable=False),
        sa.Column("replay", JSONB, nullable=False, server_default="{}"),
        sa.Column("status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("approved_at", TS),
        sa.Column("approved_by", sa.Text),
        sa.Column("rejected_at", TS),
        sa.Column("rejected_by", sa.Text),
        sa.Column("rejection_reason", sa.Text),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'superseded', 'rejected')",
            name="ck_operating_lesson_status",
        ),
        sa.UniqueConstraint("correction_id", name="uq_operating_lesson_correction"),
    )
    for table in ("assignment_corrections", "operating_lesson_runs", "operating_lessons"):
        op.create_index(f"ix_{table}_organisation_id", table, ["organisation_id"])
    op.create_index(
        "uq_operating_lesson_active_scope",
        "operating_lessons",
        ["organisation_id", "property_id", "work_type"],
        unique=True,
        postgresql_where=sa.text("status = 'approved'"),
    )
    op.execute(
        """
        INSERT INTO scheduled_tasks
            (organisation_id, name, handler, schedule_kind, schedule_value, next_run_at,
             created_by, protected)
        SELECT DISTINCT source.organisation_id,
            'operating_lesson_review', 'operating_lesson_review', 'cron', '0 2 * * *',
            (date_trunc('day', clock.local_now) + interval '2 hours'
                + CASE WHEN clock.local_now::time < time '02:00'
                       THEN interval '0 days' ELSE interval '1 day' END)
                AT TIME ZONE 'Europe/Berlin',
            'seed', true
        FROM (SELECT organisation_id FROM scheduled_tasks
              UNION SELECT organisation_id FROM properties) AS source
        CROSS JOIN (SELECT now() AT TIME ZONE 'Europe/Berlin' AS local_now) AS clock
        WHERE NOT EXISTS (
            SELECT 1 FROM scheduled_tasks task
            WHERE task.organisation_id = source.organisation_id
              AND task.name = 'operating_lesson_review'
        )
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM scheduled_tasks WHERE handler = 'operating_lesson_review'")
    for table in ("operating_lessons", "operating_lesson_runs", "assignment_corrections"):
        op.drop_table(table)
