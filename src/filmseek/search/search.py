from collections import defaultdict
from dataclasses import dataclass, replace
from enum import StrEnum

import psycopg
from psycopg.rows import class_row

from filmseek.search.embed import EmbeddingTable, count_missing_embeddings
from filmseek.search.embedder import Embedder

# How many films of each kind of search hybrid search merges.
HYBRID_DEPTH = 100
# The usual constant of reciprocal rank fusion. The larger it is, the less the very first places
# count, and the more it counts that both searches found a film.
RANK_CONSTANT = 60


class SearchMode(StrEnum):
    KEYWORD = "keyword"
    SEMANTIC = "semantic"
    HYBRID = "hybrid"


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


# Keyword and semantic search first pick the best ids and only then read those films. Asking for the
# excerpt in the inner query would make Postgres read the plot of every match before it sorts.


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
    connection: psycopg.Connection,
    embedder: Embedder,
    query: str,
    limit: int,
    table: EmbeddingTable = "film_embeddings",
) -> list[SearchResult]:
    """Find the films whose title and plot are closest in meaning to the query, best first.

    The table decides whether that means the plot as a whole or its best piece.
    """
    missing = count_missing_embeddings(connection, embedder.model, table)
    if missing:
        raise EmbeddingsMissingError(
            f"{missing} of the films have no embedding yet; run `filmseek embed` to make them"
        )

    vector = embedder.embed_query(query)
    with connection.cursor(row_factory=class_row(SearchResult)) as cursor:
        # <=> is cosine distance: 0 for the same direction. The score is 1 - distance, so that, as
        # with keywords, higher is better. min() picks a film's closest piece; a whole plot is one.
        cursor.execute(
            f"""
            WITH best AS (
                SELECT film_id AS id, min(embedding <=> %(vector)s::vector) AS distance
                FROM {table}
                WHERE model = %(model)s
                GROUP BY film_id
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


def hybrid_search(
    connection: psycopg.Connection,
    embedder: Embedder,
    query: str,
    limit: int,
    table: EmbeddingTable = "film_embeddings",
) -> list[SearchResult]:
    """Merge the best films of keyword and semantic search, best first."""
    # Always 100 of each, whatever the limit: a film that is 40th in both lists can beat one that
    # is first in only one of them.
    by_meaning = semantic_search(connection, embedder, query, HYBRID_DEPTH, table)
    by_keyword = keyword_search(connection, query, HYBRID_DEPTH)
    return fuse([by_keyword, by_meaning])[:limit]


def fuse(rankings: list[list[SearchResult]]) -> list[SearchResult]:
    """Merge ranked lists by reciprocal rank fusion, best first.

    A film gets 1 / (60 + position) from each list it is in. Only positions count, because the
    scores of different searches are not on the same scale.
    """
    films: dict[int, SearchResult] = {}
    scores: defaultdict[int, float] = defaultdict(float)
    for ranking in rankings:
        for position, film in enumerate(ranking, start=1):
            films[film.id] = film
            scores[film.id] += 1 / (RANK_CONSTANT + position)

    fused = [replace(film, score=scores[film.id]) for film in films.values()]
    return sorted(fused, key=lambda film: (-film.score, film.id))
