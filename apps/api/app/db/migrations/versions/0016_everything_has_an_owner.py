"""Every document and conversation belongs to someone

What was added before there were logins goes to whoever made the first account.
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

FIRST_ACCOUNT = "(SELECT id FROM users ORDER BY created_at, id LIMIT 1)"


def upgrade() -> None:
    for table in ("documents", "conversations"):
        # Fails, changing nothing, if there is something to own and nobody to own it.
        op.execute(
            f"UPDATE {table} SET user_id = {FIRST_ACCOUNT} WHERE user_id IS NULL"  # noqa: S608
        )
        op.alter_column(table, "user_id", existing_type=sa.Uuid(), nullable=False)
    # Two people can each have the same file. The new constraint's index also finds
    # someone's documents, so the one on only user_id has nothing left to do.
    op.drop_constraint(op.f("uq_documents_sha256"), "documents")
    op.create_unique_constraint(
        op.f("uq_documents_user_id_sha256"), "documents", ["user_id", "sha256"]
    )
    op.drop_index(op.f("ix_documents_user_id"), "documents")


def downgrade() -> None:
    op.create_index(op.f("ix_documents_user_id"), "documents", ["user_id"])
    op.drop_constraint(op.f("uq_documents_user_id_sha256"), "documents")
    op.create_unique_constraint(op.f("uq_documents_sha256"), "documents", ["sha256"])
    for table in ("documents", "conversations"):
        op.alter_column(table, "user_id", existing_type=sa.Uuid(), nullable=True)
