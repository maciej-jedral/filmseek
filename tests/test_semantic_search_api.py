import psycopg
from fastapi.testclient import TestClient

from filmseek.embed import embed_films
from tests.fake_embedder import FakeEmbedder


def test_films_are_found_by_meaning_and_this_is_the_default(
    client: TestClient, sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))

    # No film contains "winter"; film 8 is about snow.
    results = client.get("/search", params={"q": "winter", "limit": 3}).json()

    assert results[0]["title"] == "Snowed In"
    assert results[0]["score"] > 0.9
    # The others are equally far away, so their ids decide.
    assert [result["id"] for result in results[1:]] == [3, 5]
    explicit = client.get("/search", params={"q": "winter", "limit": 3, "mode": "semantic"})
    assert explicit.json() == results


def test_semantic_search_is_503_until_every_film_has_an_embedding(
    client: TestClient, sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    next(embed_films(sample_films, embedder, batch_size=19))

    response = client.get("/search", params={"q": "seal", "mode": "semantic"})
    assert response.status_code == 503
    assert response.json()["detail"].startswith("1 of the films have no embedding yet")
    assert client.get("/search", params={"q": "seal", "mode": "keyword"}).status_code == 200

    list(embed_films(sample_films, embedder))
    assert client.get("/search", params={"q": "seal", "mode": "semantic"}).status_code == 200


def test_semantic_search_without_films_is_an_empty_list(
    client: TestClient, migrated: psycopg.Connection
) -> None:
    response = client.get("/search", params={"q": "seal", "mode": "semantic"})
    assert (response.status_code, response.json()) == (200, [])
