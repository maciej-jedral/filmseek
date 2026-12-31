from collections.abc import Iterator
from typing import Literal

import psycopg

from filmseek.search.chunks import film_text, split_film
from filmseek.search.embedder import Embedder

BATCH_SIZE = 256

# Whole plots, or plots in pieces. Only these names can end up in a query, so building SQL with one
# is safe; the type checker refuses any other text.
type EmbeddingTable = Literal["film_embeddings", "chunk_embeddings"]


def count_missing_embeddings(
    connection: psycopg.Connection, model: str, table: EmbeddingTable
) -> int:
    row = connection.execute(
        f"""
        SELECT count(*) FROM films
        WHERE NOT EXISTS (
            SELECT FROM {table} WHERE film_id = films.id AND model = %s
        )
        """,
        (model,),
    ).fetchone()
    assert row is not None
    return row[0]


def films_without_embedding(
    connection: psycopg.Connection, model: str, table: EmbeddingTable, limit: int
) -> list[tuple[int, str, str]]:
    """The id, title and plot of the next films to embed."""
    return connection.execute(
        f"""
        SELECT id, title, plot FROM films
        WHERE NOT EXISTS (
            SELECT FROM {table} WHERE film_id = films.id AND model = %s
        )
        ORDER BY id
        LIMIT %s
        """,
        (model, limit),
    ).fetchall()


def embed_films(
    connection: psycopg.Connection, embedder: Embedder, batch_size: int = BATCH_SIZE
) -> Iterator[int]:
    """Embed the films that have no embedding, and yield the size of each batch once it is saved.

    Each batch is saved before the next one starts, so an interrupted run loses at most one.
    """
    while films := films_without_embedding(
        connection, embedder.model, "film_embeddings", batch_size
    ):
        vectors = embedder.embed_texts([film_text(title, plot) for _, title, plot in films])
        with connection.transaction(), connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO film_embeddings (film_id, model, embedding)"
                " VALUES (%s, %s, %s::vector)",
                [
                    (film_id, embedder.model, vector)
                    for (film_id, _, _), vector in zip(films, vectors, strict=True)
                ],
            )
        yield len(films)


def embed_chunks(
    connection: psycopg.Connection, embedder: Embedder, batch_size: int = BATCH_SIZE
) -> Iterator[int]:
    """Embed the films that have no pieces, batch by batch like embed_films, which must run first.

    A film that fits the model has one piece with the same text as the whole film, so its embedding
    is copied instead of made again.
    """
    while films := films_without_embedding(
        connection, embedder.model, "chunk_embeddings", batch_size
    ):
        whole: list[int] = []
        # The film, the piece's position and its text.
        chunks: list[tuple[int, int, str]] = []
        for film_id, title, plot in films:
            texts = split_film(embedder, title, plot)
            if len(texts) == 1:
                whole.append(film_id)
            else:
                chunks += [(film_id, position, text) for position, text in enumerate(texts)]

        vectors = embedder.embed_texts([text for _, _, text in chunks])
        # One transaction for the batch, so a film never has only some of its pieces.
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO chunk_embeddings (film_id, model, position, embedding)
                SELECT film_id, model, 0, embedding FROM film_embeddings
                WHERE model = %s AND film_id = ANY(%s)
                """,
                (embedder.model, whole),
            )
            if cursor.rowcount != len(whole):
                raise RuntimeError("Some films have no embedding to copy; run embed_films first")
            cursor.executemany(
                "INSERT INTO chunk_embeddings (film_id, model, position, embedding)"
                " VALUES (%s, %s, %s, %s::vector)",
                [
                    (film_id, embedder.model, position, vector)
                    for (film_id, position, _), vector in zip(chunks, vectors, strict=True)
                ],
            )
        yield len(films)
