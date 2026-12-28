from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from filmseek.api import app
from filmseek.settings import Settings, get_settings


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_is_ok_when_the_database_answers(client: TestClient, database_url: str) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(database_url=database_url)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_is_503_when_the_database_does_not_answer(client: TestClient) -> None:
    # Nothing listens on port 1.
    stopped = make_conninfo(get_settings().database_url, host="127.0.0.1", port=1)
    app.dependency_overrides[get_settings] = lambda: Settings(database_url=stopped)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"detail": "The database does not answer"}
