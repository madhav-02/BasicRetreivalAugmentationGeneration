"""Note who each paid call was for, one row for every call"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("pk_spending"), "spending")
    op.add_column(
        "spending",
        sa.Column("id", sa.Uuid(), server_default=sa.text("uuidv7()"), nullable=False),
    )
    op.create_primary_key(op.f("pk_spending"), "spending", ["id"])
    op.add_column("spending", sa.Column("user_id", sa.Uuid()))
    # Kept when someone is deleted, because the money was still spent.
    op.create_foreign_key(
        op.f("fk_spending_user_id_users"),
        "spending",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_spending_day"), "spending", ["day"])


def downgrade() -> None:
    op.execute(
        "CREATE TEMP TABLE totals ON COMMIT DROP AS SELECT day, model,"
        " sum(tokens)::bigint AS tokens, sum(cost_usd) AS cost_usd"
        " FROM spending GROUP BY day, model"
    )
    op.execute("DELETE FROM spending")
    op.drop_index(op.f("ix_spending_day"), "spending")
    op.drop_column("spending", "user_id")
    op.drop_constraint(op.f("pk_spending"), "spending")
    op.drop_column("spending", "id")
    op.create_primary_key(op.f("pk_spending"), "spending", ["day", "model"])
    op.execute(
        "INSERT INTO spending (day, model, tokens, cost_usd)"
        " SELECT day, model, tokens, cost_usd FROM totals"
    )
