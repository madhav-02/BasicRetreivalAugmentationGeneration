"""Give documents and conversations an owner

Empty for now: what was added before there were logins has no owner until someone claims it.
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

# Someone's documents must be deleted by the app, which also deletes the files. So the
# database refuses to delete a person who still has some.
OWNED = {"documents": "RESTRICT", "conversations": "CASCADE"}


def upgrade() -> None:
    for table, on_delete in OWNED.items():
        op.add_column(table, sa.Column("user_id", sa.Uuid()))
        op.create_foreign_key(
            op.f(f"fk_{table}_user_id_users"),
            table,
            "users",
            ["user_id"],
            ["id"],
            ondelete=on_delete,
        )
        op.create_index(op.f(f"ix_{table}_user_id"), table, ["user_id"])


def downgrade() -> None:
    for table in OWNED:
        op.drop_column(table, "user_id")
