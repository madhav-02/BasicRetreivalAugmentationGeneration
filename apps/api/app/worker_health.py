"""Exit 0 if a worker has sent a heartbeat recently. Used by the container health check."""

import sys

from sqlalchemy import create_engine, text

from app.settings import get_settings

# Workers send a heartbeat every 10 seconds.
QUERY = text(
    "SELECT EXISTS (SELECT 1 FROM jobs.procrastinate_workers"
    " WHERE last_heartbeat > now() - interval '30 seconds')"
)


def main() -> int:
    engine = create_engine(get_settings().database_url, connect_args={"connect_timeout": 3})
    with engine.connect() as connection:
        return 0 if connection.scalar(QUERY) else 1


if __name__ == "__main__":
    sys.exit(main())
