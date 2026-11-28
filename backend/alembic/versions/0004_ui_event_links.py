"""Associate checked replies with their turn and store a read watermark."""

import sqlalchemy as sa
from alembic import op

revision = "0004_ui_event_links"
down_revision = "0003_ui_contract"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversations", sa.Column("staff_read_message_id", sa.BigInteger()))
    op.add_column("messages", sa.Column("event_id", sa.BigInteger()))
    op.create_index("ix_messages_event_id", "messages", ["event_id"])


def downgrade() -> None:
    op.drop_index("ix_messages_event_id", table_name="messages")
    op.drop_column("messages", "event_id")
    op.drop_column("conversations", "staff_read_message_id")
