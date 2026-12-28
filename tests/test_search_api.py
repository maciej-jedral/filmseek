from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient


def search(client: TestClient, **parameters: str | int) -> list[dict[str, Any]]:
    response = client.get("/search", params={"mode": "keyword", **parameters})
    assert response.status_code == 200
    return response.json()


def ids(results: list[dict[str, Any]]) -> list[int]:
    return [result["id"] for result in results]


def test_a_result_has_the_film_and_the_start_of_its_plot(
    client: TestClient, sample_films: psycopg.Connection
) -> None:
    sample_films.execute(
        "INSERT INTO films (id, title, year, genres, plot) VALUES (99, 'Long', NULL, '{}', %s)",
        ("walrus " * 100,),
    )

    [result] = search(client, q="walrus")

    assert result.pop("score") > 0
    assert result == {
        "id": 99,
        "title": "Long",
        "year": None,
        "genres": [],
        "excerpt": ("walrus " * 100)[:200],
    }


def test_films_match_on_any_word_and_in_any_form(
    client: TestClient, sample_films: psycopg.Connection
) -> None:
    # "adopting" finds "adopts", "ghost" finds "Ghosts"; nothing contains "submarine".
    assert set(ids(search(client, q="adopting a ghost submarine"))) == {1, 2}


def test_a_word_in_the_title_counts_for_more(
    client: TestClient, sample_films: psycopg.Connection
) -> None:
    # Film 2 has the word in its title, film 1 in its plot.
    results = search(client, q="lighthouse")

    assert ids(results) == [2, 1]
    assert results[0]["score"] > results[1]["score"]


def test_long_plots_do_not_win_by_length(
    client: TestClient, sample_films: psycopg.Connection
) -> None:
    filler = " ".join(f"word{number}" for number in range(500))
    sample_films.execute(
        "INSERT INTO films (id, title, year, genres, plot) VALUES (0, 'Long', NULL, '{}', %s)",
        (f"A drought. {filler}",),
    )

    assert ids(search(client, q="drought")) == [9, 0]


def test_equal_scores_are_ordered_by_id(
    client: TestClient, sample_films: psycopg.Connection
) -> None:
    for film_id in [52, 51]:
        sample_films.execute(
            "INSERT INTO films (id, title, year, genres, plot)"
            " VALUES (%s, 'Twin', NULL, '{}', 'A walrus.')",
            (film_id,),
        )

    assert ids(search(client, q="walrus")) == [51, 52]


def test_limit(client: TestClient, sample_films: psycopg.Connection) -> None:
    assert len(search(client, q="village")) == 10
    assert len(search(client, q="village", limit=3)) == 3
    assert sorted(ids(search(client, q="village", limit=50))) == list(range(1, 21))


@pytest.mark.parametrize("q", ["zeppelin", "the of and", "?!", "' | & :* <-> \\"])
def test_no_matches_is_an_empty_list(
    client: TestClient, sample_films: psycopg.Connection, q: str
) -> None:
    assert search(client, q=q) == []


def test_q_is_trimmed_before_it_is_measured(
    client: TestClient, sample_films: psycopg.Connection
) -> None:
    assert ids(search(client, q="  " + "seal".ljust(500, "!") + "  ")) == [1]


@pytest.mark.parametrize(
    "parameters",
    [
        {},
        {"q": ""},
        {"q": "   "},
        {"q": "x" * 501},
        {"q": "a\x00b"},
        {"q": "seal", "mode": "magic"},
        {"q": "seal", "limit": 0},
        {"q": "seal", "limit": 51},
        {"q": "seal", "limit": "many"},
    ],
)
def test_bad_input_is_422(client: TestClient, parameters: dict[str, str | int]) -> None:
    assert client.get("/search", params=parameters).status_code == 422
