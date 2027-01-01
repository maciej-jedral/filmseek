import psycopg
import pytest

from filmseek.search.embed import count_missing_embeddings, embed_chunks, embed_films
from tests.fake_embedder import FakeEmbedder


def test_every_film_is_embedded_from_its_title_and_plot(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    assert list(embed_films(sample_films, embedder, batch_size=8)) == [8, 8, 4]

    assert count_missing_embeddings(sample_films, embedder.model, "film_embeddings") == 0
    assert embedder.texts[0] == (
        "The Seal\nA lighthouse keeper in a fishing village adopts a seal."
    )


def test_an_interrupted_run_continues_where_it_stopped(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    # Take one batch and abandon the rest.
    assert next(embed_films(sample_films, embedder, batch_size=8)) == 8
    assert count_missing_embeddings(sample_films, embedder.model, "film_embeddings") == 12

    assert sum(embed_films(sample_films, embedder, batch_size=8)) == 12
    assert len(embedder.texts) == len(set(embedder.texts)) == 20


def test_another_models_embeddings_do_not_count(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))

    assert count_missing_embeddings(sample_films, "another model", "film_embeddings") == 20


def test_only_a_changed_title_or_plot_removes_an_embedding(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))
    list(embed_chunks(sample_films, embedder))
    sample_films.execute(
        "INSERT INTO film_embeddings_1024"
        " SELECT id, 'a', array_fill(1, '{1024}')::halfvec FROM films"
    )

    sample_films.execute("UPDATE films SET year = 1900, title = title, plot = plot")
    assert count_missing_embeddings(sample_films, embedder.model, "film_embeddings") == 0

    sample_films.execute("UPDATE films SET title = 'New' WHERE id = 1")
    sample_films.execute("UPDATE films SET plot = 'New' WHERE id = 2")
    for table in ("film_embeddings", "film_chunk_embeddings", "film_embeddings_1024"):
        remaining = sample_films.execute(f"SELECT film_id FROM {table} ORDER BY 1").fetchall()
        assert remaining == [(film_id,) for film_id in range(3, 21)]


def test_only_a_long_plot_is_embedded_in_pieces(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    sample_films.execute("UPDATE films SET plot = repeat('word ', 600) WHERE id = 3")
    list(embed_films(sample_films, embedder))
    embedder.texts.clear()

    assert list(embed_chunks(sample_films, embedder, batch_size=8)) == [8, 8, 4]

    # Only the second piece of film 3 is new; every first piece reuses the whole film's embedding.
    assert [text.split("\n")[0] for text in embedder.texts] == ["Last Train"]
    rows = sample_films.execute("SELECT film_id, position FROM film_chunk_embeddings").fetchall()
    assert sorted(rows) == sorted([(film_id, 0) for film_id in range(1, 21)] + [(3, 1)])
    copied = sample_films.execute(
        "SELECT count(*) FROM film_chunk_embeddings JOIN film_embeddings USING (film_id, model)"
        " WHERE position = 0 AND film_chunk_embeddings.embedding = film_embeddings.embedding"
    ).fetchone()
    assert copied == (20,)


def test_interrupted_pieces_continue_where_they_stopped(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))
    assert next(embed_chunks(sample_films, embedder, batch_size=8)) == 8
    assert count_missing_embeddings(sample_films, embedder.model, "film_chunk_embeddings") == 12

    assert sum(embed_chunks(sample_films, embedder, batch_size=8)) == 12


def test_pieces_need_the_embeddings_of_whole_films(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    with pytest.raises(RuntimeError, match="run embed_films first"):
        list(embed_chunks(sample_films, embedder))
    assert count_missing_embeddings(sample_films, embedder.model, "film_chunk_embeddings") == 20
