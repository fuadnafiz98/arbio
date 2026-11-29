"""Store the disposition and review history alongside each source event."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006_investigation"
down_revision = "0005_revisions_10_12"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("events", sa.Column("investigation", JSONB()))


def downgrade() -> None:
    op.drop_column("events", "investigation")
