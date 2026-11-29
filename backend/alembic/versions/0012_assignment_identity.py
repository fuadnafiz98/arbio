"""Store grounded team handover identities on guest needs."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0012_assignment_identity"
down_revision = "0011_operating_lessons"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("needs", sa.Column("assignment_identity", JSONB))
    op.create_index(
        "ix_assignment_correction_scope",
        "assignment_corrections",
        ["organisation_id", "property_id", "work_type", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_assignment_correction_scope", table_name="assignment_corrections")
    op.drop_column("needs", "assignment_identity")
