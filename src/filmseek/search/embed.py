from collections.abc import Iterator
from itertools import accumulate

import psycopg

from filmseek.search.chunks import film_text, split_film
from filmseek.search.embedder import Embedder, PiecesEmbedder
from filmseek.search.tables import VECTOR_TYPES, EmbeddingTable

BATCH_SIZE = 256


def count_missing_embeddings(
    connection: psycopg.Connection,
    model: str,
    table: EmbeddingTable,
    film_ids: list[int] | None = None,
) -> int:
    """How many films have no embedding, of all films or only of the given ones."""
    row = connection.execute(
        f"""
        SELECT count(*) FROM films
        WHERE NOT EXISTS (
            SELECT FROM {table} WHERE film_id = films.id AND model = %(model)s
        )
        AND (%(ids)s::integer[] IS NULL OR id = ANY(%(ids)s))
        """,
        {"model": model, "ids": film_ids},
    ).fetchone()
    assert row is not None
    return row[0]


def films_without_embedding(
    connection: psycopg.Connection,
    model: str,
    table: EmbeddingTable,
    limit: int,
    film_ids: list[int] | None = None,
) -> list[tuple[int, str, str]]:
    """The id, title and plot of the next films to embed."""
    return connection.execute(
        f"""
        SELECT id, title, plot FROM films
        WHERE NOT EXISTS (
            SELECT FROM {table} WHERE film_id = films.id AND model = %(model)s
        )
        AND (%(ids)s::integer[] IS NULL OR id = ANY(%(ids)s))
        ORDER BY id
        LIMIT %(limit)s
        """,
        {"model": model, "ids": film_ids, "limit": limit},
    ).fetchall()


def first_films_to_embed(
    connection: psycopg.Connection, model: str, tables: list[EmbeddingTable], limit: int
) -> list[int]:
    """The ids of the first films that miss an embedding in at least one of the tables."""
    missing = {
        film_id
        for table in tables
        for film_id, _, _ in films_without_embedding(connection, model, table, limit)
    }
    return sorted(missing)[:limit]


def fitting(
    films: list[tuple[int, str, str]], characters: int | None
) -> list[tuple[int, str, str]]:
    """The first films whose texts together have at most this many characters, but at least one."""
    if characters is None:
        return films
    lengths = accumulate(len(film_text(title, plot)) for _, title, plot in films)
    count = sum(length <= characters for length in lengths)
    return films[: max(count, 1)]


def embed_films(
    connection: psycopg.Connection,
    embedder: Embedder,
    batch_size: int = BATCH_SIZE,
    batch_characters: int | None = None,
    film_ids: list[int] | None = None,
) -> Iterator[int]:
    """Embed the films that have no embedding, and yield the size of each batch once it is saved.

    Each batch is saved before the next one starts, so an interrupted run loses at most one.
    """
    table = embedder.table
    while films := fitting(
        films_without_embedding(connection, embedder.model, table, batch_size, film_ids),
        batch_characters,
    ):
        vectors = embedder.embed_texts([film_text(title, plot) for _, title, plot in films])
        with connection.transaction(), connection.cursor() as cursor:
            cursor.executemany(
                f"INSERT INTO {table} (film_id, model, embedding)"
                f" VALUES (%s, %s, %s::{VECTOR_TYPES[table]})",
                [
                    (film_id, embedder.model, vector)
                    for (film_id, _, _), vector in zip(films, vectors, strict=True)
                ],
            )
        yield len(films)


def embed_chunks(
    connection: psycopg.Connection,
    embedder: PiecesEmbedder,
    batch_size: int = BATCH_SIZE,
    film_ids: list[int] | None = None,
) -> Iterator[int]:
    """Embed the films that have no pieces, batch by batch like embed_films, which must run first.

    The first piece is what the model reads of the whole film, so that embedding is copied. Only the
    later pieces of long plots are new.
    """
    while films := films_without_embedding(
        connection, embedder.model, "film_chunk_embeddings", batch_size, film_ids
    ):
        # The film, the piece's position and its text.
        later_pieces = [
            (film_id, position, text)
            for film_id, title, plot in films
            for position, text in enumerate(split_film(embedder, title, plot))
            if position > 0
        ]
        vectors = embedder.embed_texts([text for _, _, text in later_pieces])

        # One transaction for the batch, so a film never has only some of its pieces.
        with connection.transaction(), connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO film_chunk_embeddings (film_id, model, position, embedding)
                SELECT film_id, model, 0, embedding FROM film_embeddings
                WHERE model = %s AND film_id = ANY(%s)
                """,
                (embedder.model, [film_id for film_id, _, _ in films]),
            )
            if cursor.rowcount != len(films):
                raise RuntimeError("Some films have no embedding to copy; run embed_films first")
            cursor.executemany(
                "INSERT INTO film_chunk_embeddings (film_id, model, position, embedding)"
                " VALUES (%s, %s, %s, %s::vector)",
                [
                    (film_id, embedder.model, position, vector)
                    for (film_id, position, _), vector in zip(later_pieces, vectors, strict=True)
                ],
            )
        yield len(films)
