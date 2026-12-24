"""Add feedback to messages"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("helpful", sa.Boolean()))
    op.add_column("messages", sa.Column("feedback_note", sa.Text()))


def downgrade() -> None:
    op.drop_column("messages", "feedback_note")
    op.drop_column("messages", "helpful")
