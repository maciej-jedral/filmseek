import psycopg

from filmseek.search.embed import count_missing_embeddings, embed_films
from tests.fake_embedder import FakeEmbedder


def test_every_film_is_embedded_from_its_title_and_plot(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    assert list(embed_films(sample_films, embedder, batch_size=8)) == [8, 8, 4]

    assert count_missing_embeddings(sample_films, embedder.model) == 0
    assert embedder.texts[0] == (
        "The Seal\nA lighthouse keeper in a fishing village adopts a seal."
    )


def test_an_interrupted_run_continues_where_it_stopped(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    # Take one batch and abandon the rest.
    assert next(embed_films(sample_films, embedder, batch_size=8)) == 8
    assert count_missing_embeddings(sample_films, embedder.model) == 12

    assert sum(embed_films(sample_films, embedder, batch_size=8)) == 12
    assert len(embedder.texts) == len(set(embedder.texts)) == 20


def test_another_models_embeddings_do_not_count(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))

    assert count_missing_embeddings(sample_films, "another model") == 20


def test_only_a_changed_title_or_plot_removes_an_embedding(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))

    sample_films.execute("UPDATE films SET year = 1900, title = title, plot = plot")
    assert count_missing_embeddings(sample_films, embedder.model) == 0

    sample_films.execute("UPDATE films SET title = 'New' WHERE id = 1")
    sample_films.execute("UPDATE films SET plot = 'New' WHERE id = 2")
    remaining = sample_films.execute("SELECT film_id FROM film_embeddings ORDER BY 1").fetchall()
    assert remaining == [(film_id,) for film_id in range(3, 21)]
