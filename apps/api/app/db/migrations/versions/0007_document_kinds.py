"""Add the kind of file to documents, and section titles to citations"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Everything uploaded before this is a PDF.
    op.add_column("documents", sa.Column("kind", sa.Text(), server_default="pdf", nullable=False))
    op.create_check_constraint(
        op.f("ck_documents_kind"), "documents", "kind IN ('pdf', 'docx', 'md', 'txt')"
    )
    op.add_column(
        "message_citations",
        sa.Column("headings", postgresql.ARRAY(sa.Text()), server_default="{}", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("message_citations", "headings")
    op.drop_constraint(op.f("ck_documents_kind"), "documents")
    op.drop_column("documents", "kind")
