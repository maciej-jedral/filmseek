from pathlib import Path

import psycopg

MIGRATIONS_DIRECTORY = Path(__file__).parent / "migrations"


def migrate(connection: psycopg.Connection, directory: Path = MIGRATIONS_DIRECTORY) -> list[str]:
    """Apply the SQL files that have not run yet, in name order, and return their names."""
    connection.execute("""
        CREATE TABLE IF NOT EXISTS schema_migrations (
            name text PRIMARY KEY,
            applied_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    already_applied = {name for (name,) in connection.execute("SELECT name FROM schema_migrations")}

    applied: list[str] = []
    for file in sorted(directory.glob("*.sql")):
        if file.stem in already_applied:
            continue
        # One transaction per file: a failed migration leaves nothing behind and is not recorded.
        with connection.transaction():
            # Bytes, because psycopg's types accept a `str` query only when it is written in the
            # code, as a guard against SQL injection. These files are our own.
            connection.execute(file.read_bytes())
            connection.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (file.stem,))
        applied.append(file.stem)
    return applied
