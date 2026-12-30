import psycopg
import pytest
from fastapi.testclient import TestClient

from filmseek.search.embed import embed_films
from filmseek.search.search import SearchResult, fuse
from tests.fake_embedder import FakeEmbedder


def ranking(*film_ids: int) -> list[SearchResult]:
    return [SearchResult(id, f"Film {id}", None, [], "", score=9) for id in film_ids]


def test_a_film_in_both_lists_beats_the_first_of_one_list() -> None:
    fused = fuse([ranking(1, 2), ranking(3, 2)])

    assert [film.id for film in fused] == [2, 1, 3]
    # The scores of the searches themselves play no part.
    assert fused[0].score == pytest.approx(1 / 62 + 1 / 62)
    assert fused[1].score == pytest.approx(1 / 61)


def test_equal_scores_are_ordered_by_id() -> None:
    # Films 7 and 4 swap places between the lists, so their scores are the same.
    assert [film.id for film in fuse([ranking(7, 4), ranking(4, 7)])] == [4, 7]


def test_a_film_that_only_one_list_has_is_kept() -> None:
    assert [film.id for film in fuse([[], ranking(5, 3)])] == [5, 3]
    assert fuse([[], []]) == []


def test_hybrid_search_merges_words_and_meaning(
    client: TestClient, sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))

    # By words "winter bandits" finds only film 5; by meaning film 8 is first and film 5 third.
    results = client.get("/search", params={"q": "winter bandits", "mode": "hybrid"}).json()

    assert [film["title"] for film in results[:2]] == ["Dust", "Snowed In"]
    assert results[0]["score"] == pytest.approx(1 / 61 + 1 / 63)
    assert results[0]["excerpt"] == "A drifter defends a village from bandits."
    assert len(results) == len({film["id"] for film in results}) == 10


def test_the_limit_does_not_change_the_order(
    client: TestClient, sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))

    def ids(limit: int) -> list[int]:
        parameters = {"q": "village thief snow", "mode": "hybrid", "limit": limit}
        return [film["id"] for film in client.get("/search", params=parameters).json()]

    # Films deep in both lists must count even when only a few are asked for.
    assert sorted(ids(50)) == list(range(1, 21))
    assert ids(3) == ids(50)[:3]
