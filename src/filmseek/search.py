from dataclasses import dataclass
from enum import StrEnum

import psycopg
from psycopg.rows import class_row

from filmseek.embed import count_missing_embeddings
from filmseek.embedder import Embedder


class SearchMode(StrEnum):
    KEYWORD = "keyword"
    SEMANTIC = "semantic"


@dataclass(frozen=True)
class SearchResult:
    id: int
    title: str
    year: int | None
    genres: list[str]
    excerpt: str
    score: float


class EmbeddingsMissingError(Exception):
    """Some films have no embedding, so a search by meaning would silently leave them out."""


# Both searches first pick the best ids and only then read those films. Asking for the excerpt in
# the inner query would make Postgres read the plot of every match before it sorts.


def keyword_search(connection: psycopg.Connection, query: str, limit: int) -> list[SearchResult]:
    """Find films that contain at least one of the query's words, best first."""
    with connection.cursor(row_factory=class_row(SearchResult)) as cursor:
        # plainto_tsquery reduces the query to stems joined with AND: 'lighthous' & 'keeper'. Few
        # plots contain every word of a sentence, so AND becomes OR and the ranking does the rest.
        # The 1 in ts_rank divides the score by 1 + the logarithm of the text's length; without it,
        # long plots win by containing more words.
        cursor.execute(
            """
            WITH query AS (
                SELECT replace(
                    plainto_tsquery('english', %(query)s)::text, ' & ', ' | '
                )::tsquery AS words
            ),
            best AS (
                SELECT id, ts_rank(search_text, words, 1) AS score
                FROM films, query
                WHERE search_text @@ words
                ORDER BY score DESC, id
                LIMIT %(limit)s
            )
            SELECT id, title, year, genres, left(plot, 200) AS excerpt, score
            FROM best JOIN films USING (id)
            ORDER BY score DESC, id
            """,
            {"query": query, "limit": limit},
        )
        return cursor.fetchall()


def semantic_search(
    connection: psycopg.Connection, embedder: Embedder, query: str, limit: int
) -> list[SearchResult]:
    """Find the films whose title and plot are closest in meaning to the query, best first."""
    missing = count_missing_embeddings(connection, embedder.model)
    if missing:
        raise EmbeddingsMissingError(
            f"{missing} of the films have no embedding yet; run `filmseek embed` to make them"
        )

    vector = embedder.embed_query(query)
    with connection.cursor(row_factory=class_row(SearchResult)) as cursor:
        # <=> is cosine distance: 0 for the same direction. The score is 1 - distance, so that, as
        # with keywords, higher is better.
        cursor.execute(
            """
            WITH best AS (
                SELECT film_id AS id, embedding <=> %(vector)s::vector AS distance
                FROM film_embeddings
                WHERE model = %(model)s
                ORDER BY distance, id
                LIMIT %(limit)s
            )
            SELECT id, title, year, genres, left(plot, 200) AS excerpt, 1 - distance AS score
            FROM best JOIN films USING (id)
            ORDER BY distance, id
            """,
            {"vector": vector, "model": embedder.model, "limit": limit},
        )
        return cursor.fetchall()
