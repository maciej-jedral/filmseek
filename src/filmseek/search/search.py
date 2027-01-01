from collections import defaultdict
from dataclasses import dataclass, replace
from enum import StrEnum

import psycopg
from psycopg.rows import class_row

from filmseek.search.embed import count_missing_embeddings
from filmseek.search.embedder import Embedder
from filmseek.search.tables import VECTOR_TYPES, EmbeddingTable

# How many films of each kind of search hybrid search merges.
HYBRID_DEPTH = 100
# The usual constant of reciprocal rank fusion. The larger it is, the less the very first places
# count, and the more it counts that both searches found a film.
RANK_CONSTANT = 60
# How many candidates a search of the vector index keeps while it looks around. More candidates miss
# fewer films and take longer. Of exact search's top ten, 600 finds about 98%, and pgvector's
# default of 40 only about 69%.
INDEX_CANDIDATES = 600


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
    table: EmbeddingTable | None = None,
    indexed: bool = False,
) -> list[SearchResult]:
    """Find the films whose title and plot are closest in meaning to the query, best first.

    The table decides whether that means the plot as a whole, which is the default, or its best
    piece. By default the query is compared with every film. With `indexed`, Postgres can use a
    vector index, if there is one: that is faster, but can miss films.
    """
    table = table or embedder.table
    missing = count_missing_embeddings(connection, embedder.model, table)
    if missing:
        raise EmbeddingsMissingError(
            f"{missing} of the films have no embedding yet; run `filmseek embed` to make them"
        )

    vector = embedder.embed_query(query)
    if indexed:
        return nearest_by_index(connection, vector, embedder.model, limit, table)

    with connection.cursor(row_factory=class_row(SearchResult)) as cursor:
        # <=> is cosine distance: 0 for the same direction. The score is 1 - distance, so that, as
        # with keywords, higher is better. min() picks a film's closest piece; a whole plot is one.
        cursor.execute(
            f"""
            WITH best AS (
                SELECT
                    film_id AS id,
                    min(embedding <=> %(vector)s::{VECTOR_TYPES[table]}) AS distance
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


def nearest_by_index(
    connection: psycopg.Connection,
    vector: list[float],
    model: str,
    limit: int,
    table: EmbeddingTable,
) -> list[SearchResult]:
    """Find the films closest to the vector with a query that can use a vector index."""
    # An index gives the nearest rows, and several can be pieces of one film. So ask for more rows
    # than films, and for twice as many again while that is not enough.
    rows = limit * 2
    while True:
        # Both settings last until the end of the transaction. An iterative scan keeps looking when
        # the first candidates are fewer than the rows asked for.
        with connection.transaction():
            connection.execute(
                "SELECT set_config('hnsw.ef_search', %s, true)", (str(INDEX_CANDIDATES),)
            )
            connection.execute("SET LOCAL hnsw.iterative_scan = strict_order")
            nearest = connection.execute(
                f"""
                SELECT film_id, embedding <=> %(vector)s::{VECTOR_TYPES[table]} AS distance
                FROM {table}
                WHERE model = %(model)s
                ORDER BY distance
                LIMIT %(rows)s
                """,
                {"vector": vector, "model": model, "rows": rows},
            ).fetchall()

        # The rows are sorted, so the first one of a film is its closest piece.
        distances: dict[int, float] = {}
        for film_id, distance in nearest:
            distances.setdefault(film_id, distance)
        if len(distances) >= limit or len(nearest) < rows:
            break
        rows *= 2

    best = sorted(distances.items(), key=lambda film: (film[1], film[0]))[:limit]
    with connection.cursor(row_factory=class_row(SearchResult)) as cursor:
        cursor.execute(
            """
            SELECT id, title, year, genres, left(plot, 200) AS excerpt, 1 - distance AS score
            FROM unnest(%s::integer[], %s::float8[]) AS best (id, distance) JOIN films USING (id)
            ORDER BY distance, id
            """,
            ([film_id for film_id, _ in best], [distance for _, distance in best]),
        )
        return cursor.fetchall()


def hybrid_search(
    connection: psycopg.Connection,
    embedder: Embedder,
    query: str,
    limit: int,
    table: EmbeddingTable | None = None,
    indexed: bool = False,
) -> list[SearchResult]:
    """Merge the best films of keyword and semantic search, best first."""
    # Always 100 of each, whatever the limit: a film that is 40th in both lists can beat one that
    # is first in only one of them.
    by_meaning = semantic_search(connection, embedder, query, HYBRID_DEPTH, table, indexed)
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
