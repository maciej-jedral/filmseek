from collections.abc import Iterator

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from filmseek.database import connect
from filmseek.settings import get_settings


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
