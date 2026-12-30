from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from filmseek.api import app
from filmseek.database.connection import connect
from filmseek.database.migrate import migrate
from filmseek.search.embedder import get_embedder
from filmseek.settings import Settings, get_settings
from tests.fake_embedder import FakeEmbedder
from tests.sample_films import SAMPLE_FILMS


@pytest.fixture
def database_url() -> str:
    """The address of a new, empty database, separate from the one the application uses."""
    main_url = get_settings().database_url
    with connect(main_url) as connection:
        connection.execute("DROP DATABASE IF EXISTS filmseek_test WITH (FORCE)")
        connection.execute("CREATE DATABASE filmseek_test")
    return make_conninfo(main_url, dbname="filmseek_test")


@pytest.fixture
def connection(database_url: str) -> Iterator[psycopg.Connection]:
    with connect(database_url) as connection:
        yield connection


@pytest.fixture
def migrated(connection: psycopg.Connection) -> psycopg.Connection:
    """A connection to a database that has the project's tables."""
    migrate(connection)
    return connection


@pytest.fixture
def sample_films(migrated: psycopg.Connection) -> psycopg.Connection:
    """A connection to a database that holds the invented films."""
    with migrated.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO films (id, title, year, genres, plot) VALUES (%s, %s, %s, %s, %s)",
            [(film.id, film.title, film.year, film.genres, film.plot) for film in SAMPLE_FILMS],
        )
    return migrated


@pytest.fixture
def embedder() -> FakeEmbedder:
    return FakeEmbedder()


@pytest.fixture
def client(database_url: str, embedder: FakeEmbedder) -> Iterator[TestClient]:
    """Calls the API, which uses the test database and the fake embedder."""
    app.dependency_overrides[get_embedder] = lambda: embedder
    app.dependency_overrides[get_settings] = lambda: Settings(database_url=database_url)
    yield TestClient(app)
    app.dependency_overrides.clear()
