"""Runs scripts/restore.sh against a real but throwaway Postgres, inside its own container."""

import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[3] / "scripts"
IMAGE = "pgvector/pgvector:1.0.0-pg18"

# A database like the app's: a table with vectors, a chat table and the job queue's schema.
START = """
set -e
export PGDATA=/tmp/db PGHOST=/tmp PGUSER=postgres PGDATABASE=postgres
initdb -A trust >/dev/null
pg_ctl -w -o "-k /tmp -c listen_addresses=" start >/dev/null
mkdir -p /tmp/data/uploads /tmp/data/evals /tmp/data/backups
export DATA=/tmp/data
sql() { psql -XAtqc "$1"; }
backup() { bash /scripts/backup.sh; }
restore() { bash /scripts/restore.sh "$@"; }
newest() { ls $DATA/backups | tail -n 1; }
sql "CREATE EXTENSION vector; CREATE SCHEMA jobs; CREATE TABLE jobs.queue (id int);
 CREATE TABLE documents (name text, v vector(2)); CREATE TABLE conversations (id int);
 INSERT INTO documents VALUES ('first', '[1,2]')"
echo one > $DATA/uploads/first.pdf
echo questions > $DATA/evals/questions.toml
"""


def run(commands: str) -> list[str]:
    result = subprocess.run(  # noqa: S603
        [
            *("docker", "run", "--rm", "--network", "none", "--user", "postgres"),
            *("-v", f"{SCRIPTS}:/scripts:ro", IMAGE, "bash", "-c", START + commands),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return [line for line in result.stdout.splitlines() if " backup  " not in line]


def test_everything_comes_back_and_nothing_newer_is_left() -> None:
    lines = run("""
        backup; FIRST=$(newest); sleep 1
        sql "DELETE FROM documents; INSERT INTO documents VALUES ('second', '[3,4]');
             CREATE TABLE newer (id int)"
        mv $DATA/uploads/first.pdf /tmp/; echo two > $DATA/uploads/second.pdf
        echo changed > $DATA/evals/questions.toml
        restore now $FIRST
        sql "SELECT name, v FROM documents"
        sql "SELECT to_regclass('newer') IS NULL, to_regclass('jobs.queue') IS NOT NULL"
        cat $DATA/uploads/first.pdf $DATA/evals/questions.toml

        # What was there before the restore was backed up, and can be restored in turn.
        [ "$(newest)" != "$FIRST" ]
        sleep 1; restore now $(newest) >/dev/null
        sql "SELECT name FROM documents"
    """)
    assert lines[0].startswith("Restored 20")
    assert lines[1:] == ["first|[1,2]", "t|t", "one", "changed", "second"]


def test_into_an_empty_system() -> None:
    lines = run("""
        backup; ONLY=$(newest)
        sql "DROP SCHEMA jobs CASCADE; DROP TABLE documents, conversations; DROP EXTENSION vector"
        mv $DATA/uploads /tmp/old-uploads; mv $DATA/evals /tmp/old-evals
        restore now $ONLY >/dev/null
        sql "SELECT name FROM documents"; ls $DATA/uploads $DATA/evals
        ls $DATA/backups | wc -l  # there was nothing worth backing up first
    """)
    assert lines[0] == "first"
    assert {"first.pdf", "questions.toml"} <= set(lines)
    assert lines[-1].strip() == "1"


@pytest.mark.parametrize(
    "damage",
    [
        "head -c 3000 $DUMP > /tmp/half; cp /tmp/half $DUMP",
        # Readable, but it can't be restored: the table is defined twice.
        "sql 'CREATE SCHEMA extra; CREATE TABLE extra.t (id int)'; pg_dump -Fc -f $DUMP",
    ],
)
def test_a_backup_that_fails_leaves_the_data_as_it_was(damage: str) -> None:
    steps = [
        "backup; NAME=$(newest); DUMP=$DATA/backups/$NAME/database.dump",
        damage,
        """sql "INSERT INTO documents VALUES ('precious', '[5,6]')"; sleep 1""",
        "if restore now $NAME 2>/dev/null; then echo restored; else echo refused; fi",
        'sql "SELECT name FROM documents ORDER BY 1"',
    ]
    lines = run("\n".join(steps))
    assert lines == ["refused", "first", "precious"]


def test_it_asks_first_and_only_takes_real_backups() -> None:
    lines = run("""
        backup; NAME=$(newest)
        try() { "$@" >/dev/null 2>&1 && echo yes || echo no; }
        echo restore | try restore confirm $NAME
        echo y | try restore confirm $NAME
        try restore confirm $NAME < /dev/null
        for name in "" .. ../uploads 2020-01-01-000000; do try restore now "$name"; done
        restore list | grep -c "$NAME   1 documents"
    """)
    assert lines == ["yes", "no", "no", "no", "no", "no", "no", "1"]
