"""Record individual dispatch qualifications and optional base coordinates."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0014_worker_dispatch_base"
down_revision = "0013_merge_assignment_and_stay"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "vendor_workers", sa.Column("skills", ARRAY(sa.Text()), server_default="{}", nullable=False)
    )
    op.add_column("vendor_workers", sa.Column("base_lat", sa.Float))
    op.add_column("vendor_workers", sa.Column("base_lon", sa.Float))


def downgrade() -> None:
    op.drop_column("vendor_workers", "base_lon")
    op.drop_column("vendor_workers", "base_lat")
    op.drop_column("vendor_workers", "skills")
