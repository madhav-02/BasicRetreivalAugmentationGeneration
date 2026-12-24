from uuid import UUID

import pytest
from sqlalchemy import Connection, create_engine, insert, text, update

from app.db.models import Chunk
from app.settings import get_settings
from tests.test_search import LEAVE, MODEL, library

__all__ = ["library"]  # a fixture, used by name


def positions(connection: Connection, words: str) -> list[int]:
    rows = connection.scalars(
        text("SELECT position FROM chunks WHERE words @@ phraseto_tsquery('english', :words)"),
        {"words": words},
    )
    return list(rows)


@pytest.mark.parametrize(
    ("words", "found"),
    [
        ("PR DS 11", True),
        ("pr ds 12", False),
        ("SP 800 161", True),  # written with a long dash
        ("backup", True),  # stored as "Backups"
        ("outcomes", True),  # only in the section title
        ("restore", False),
    ],
)
def test_words_and_codes_are_indexed(library: dict[str, UUID], words: str, found: bool) -> None:
    with create_engine(get_settings().database_url).begin() as connection:
        connection.execute(
            insert(Chunk).values(
                document_id=library["handbook.pdf"],
                position=9,
                text="PR.DS-11: Backups of data are created. See SP 800\N{EN DASH}161.",
                headings=["CSF Core", "Protect outcomes"],
                embedding=LEAVE,
                embedding_model=MODEL,
            )
        )
        assert positions(connection, words) == ([9] if found else [])


def test_the_index_follows_changes_to_the_text(library: dict[str, UUID]) -> None:
    with create_engine(get_settings().database_url).begin() as connection:
        assert positions(connection, "parking") == []
        connection.execute(
            update(Chunk).where(Chunk.text == "Taxis up to $45").values(text="Parking up to $45")
        )
        assert positions(connection, "parking") == [1]
        assert positions(connection, "taxis") == []
