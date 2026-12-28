import psycopg
from fastapi.testclient import TestClient


def test_a_film_is_returned_with_its_full_plot(
    client: TestClient, migrated: psycopg.Connection
) -> None:
    plot = "A lighthouse keeper adopts a seal. " * 20
    migrated.execute(
        "INSERT INTO films (id, title, year, genres, plot)"
        " VALUES (7, 'The Seal', NULL, ARRAY['Drama', 'Family'], %s)",
        (plot,),
    )

    response = client.get("/films/7")

    assert response.status_code == 200
    assert response.json() == {
        "id": 7,
        "title": "The Seal",
        "year": None,
        "genres": ["Drama", "Family"],
        "plot": plot,
    }


def test_an_unknown_film_is_404(client: TestClient, migrated: psycopg.Connection) -> None:
    assert client.get("/films/7").status_code == 404
    # Larger than the id column can hold.
    assert client.get("/films/99999999999999999999").status_code == 404


def test_an_id_that_is_not_a_number_is_422(client: TestClient) -> None:
    assert client.get("/films/seal").status_code == 422
