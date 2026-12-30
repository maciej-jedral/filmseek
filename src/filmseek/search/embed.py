from collections.abc import Iterator

import psycopg

from filmseek.search.embedder import Embedder

BATCH_SIZE = 256


def count_missing_embeddings(connection: psycopg.Connection, model: str) -> int:
    row = connection.execute(
        """
        SELECT count(*) FROM films
        WHERE NOT EXISTS (
            SELECT FROM film_embeddings WHERE film_id = films.id AND model = %s
        )
        """,
        (model,),
    ).fetchone()
    assert row is not None
    return row[0]


def embed_films(
    connection: psycopg.Connection, embedder: Embedder, batch_size: int = BATCH_SIZE
) -> Iterator[int]:
    """Embed the films that have no embedding, and yield the size of each batch once it is saved.

    Each batch is saved before the next one starts, so an interrupted run loses at most one.
    """
    while True:
        films = connection.execute(
            """
            SELECT id, title, plot FROM films
            WHERE NOT EXISTS (
                SELECT FROM film_embeddings WHERE film_id = films.id AND model = %s
            )
            ORDER BY id
            LIMIT %s
            """,
            (embedder.model, batch_size),
        ).fetchall()
        if not films:
            return

        vectors = embedder.embed_texts([f"{title}\n{plot}" for _, title, plot in films])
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
