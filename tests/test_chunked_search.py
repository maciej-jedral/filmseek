import psycopg
import pytest

from filmseek.evaluation.searches import VARIANTS
from filmseek.search.embed import embed_chunks, embed_films
from filmseek.search.search import EmbeddingsMissingError
from tests.fake_embedder import FakeEmbedder


@pytest.fixture
def long_film(sample_films: psycopg.Connection, embedder: FakeEmbedder) -> psycopg.Connection:
    """Film 3 is about crime for 500 words, and only then about snow. Film 5 mixes them."""
    sample_films.execute(
        "UPDATE films SET plot = repeat('crime ', 500) || repeat('snow ', 500) WHERE id = 3"
    )
    sample_films.execute("UPDATE films SET plot = 'Snow, crime and snow.' WHERE id = 5")
    list(embed_films(sample_films, embedder))
    return sample_films


def test_a_film_ranks_by_its_best_piece(
    long_film: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_chunks(long_film, embedder))

    whole = VARIANTS["semantic"](long_film, embedder, "winter", 50)
    chunked = VARIANTS["semantic-chunked"](long_film, embedder, "winter", 50)

    assert [film.id for film in whole[:3]] == [8, 5, 3]
    assert [film.id for film in chunked[:3]] == [8, 3, 5]
    # Each film once, although film 3 has several pieces.
    assert sorted(film.id for film in chunked) == list(range(1, 21))


def test_hybrid_search_can_use_pieces(
    long_film: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_chunks(long_film, embedder))

    results = VARIANTS["hybrid-chunked"](long_film, embedder, "winter", 50)

    assert [film.id for film in results[:3]] == [8, 3, 5]
    assert len(results) == len({film.id for film in results}) == 20


def test_only_searches_that_use_pieces_need_them(
    long_film: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    assert VARIANTS["semantic"](long_film, embedder, "winter", 1)
    for name in ("semantic-chunked", "hybrid-chunked"):
        with pytest.raises(EmbeddingsMissingError):
            VARIANTS[name](long_film, embedder, "winter", 1)
