"""Index the words in every passage, for keyword search"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Hyphens, dashes, slashes and dots become spaces first. Otherwise Postgres stores PR.DS-11
# as "pr.ds" and minus eleven, and searches for "PR.DS 11" or "PR DS 11" find nothing.
#
# A generated column only accepts functions that always give the same result for the same
# input. This one does, but Postgres can't tell because array_to_string isn't marked that
# way: some types, such as dates, print differently depending on settings. Text doesn't.
CREATE_FUNCTION = r"""
CREATE FUNCTION passage_words(headings text[], body text) RETURNS tsvector
LANGUAGE sql IMMUTABLE PARALLEL SAFE
RETURN to_tsvector(
    'pg_catalog.english'::regconfig,
    translate(
        array_to_string(headings, ' ') || ' ' || body,
        U&'-/.\2010\2011\2013\2014',
        '       '
    )
)
"""


def upgrade() -> None:
    op.execute(CREATE_FUNCTION)
    # Postgres fills this in for existing passages now, and for new ones as they are saved.
    op.add_column(
        "chunks",
        sa.Column(
            "words",
            TSVECTOR(),
            sa.Computed("passage_words(headings, text)", persisted=True),
            nullable=False,
        ),
    )
    op.create_index("ix_chunks_words", "chunks", ["words"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_chunks_words", table_name="chunks")
    op.drop_column("chunks", "words")
    op.execute("DROP FUNCTION passage_words(text[], text)")
