from dataclasses import dataclass
from enum import StrEnum

import psycopg
from psycopg.rows import class_row


class SearchMode(StrEnum):
    KEYWORD = "keyword"


@dataclass(frozen=True)
class SearchResult:
    id: int
    title: str
    year: int | None
    genres: list[str]
    excerpt: str
    score: float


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
            )
            SELECT id, title, year, genres, left(plot, 200) AS excerpt,
                ts_rank(search_text, words, 1) AS score
            FROM films, query
            WHERE search_text @@ words
            ORDER BY score DESC, id
            LIMIT %(limit)s
            """,
            {"query": query, "limit": limit},
        )
        return cursor.fetchall()
