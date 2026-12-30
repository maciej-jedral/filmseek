from pathlib import Path

import psycopg
import pytest

from filmseek.database.migrate import migrate


def table_exists(connection: psycopg.Connection, name: str) -> bool:
    row = connection.execute("SELECT to_regclass(%s) IS NOT NULL", (name,)).fetchone()
    assert row is not None
    return row[0]


def test_the_projects_migrations_enable_pgvector(connection: psycopg.Connection) -> None:
    assert "0001_enable_pgvector" in migrate(connection)

    row = connection.execute("SELECT '[1,0]'::vector <=> '[0,1]'::vector").fetchone()
    assert row == (1.0,)


def test_only_new_files_run_and_in_name_order(
    connection: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / "0002_fill.sql").write_text("INSERT INTO example VALUES (1);")
    (tmp_path / "0001_create.sql").write_text("CREATE TABLE example (id int);")
    assert migrate(connection, tmp_path) == ["0001_create", "0002_fill"]
    assert migrate(connection, tmp_path) == []

    (tmp_path / "0003_more.sql").write_text("INSERT INTO example VALUES (2);")
    assert migrate(connection, tmp_path) == ["0003_more"]
    assert connection.execute("SELECT id FROM example ORDER BY id").fetchall() == [(1,), (2,)]


def test_a_failed_file_leaves_nothing_behind_and_can_run_again(
    connection: psycopg.Connection, tmp_path: Path
) -> None:
    (tmp_path / "0001_good.sql").write_text("CREATE TABLE good (id int);")
    bad_file = tmp_path / "0002_bad.sql"
    bad_file.write_text("CREATE TABLE half_done (id int); SELECT * FROM missing;")

    with pytest.raises(psycopg.errors.UndefinedTable):
        migrate(connection, tmp_path)
    assert table_exists(connection, "good")
    assert not table_exists(connection, "half_done")

    bad_file.write_text("CREATE TABLE half_done (id int);")
    assert migrate(connection, tmp_path) == ["0002_bad"]
