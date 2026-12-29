import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median

import psycopg
import yaml
from pydantic import BaseModel, Field, TypeAdapter

from filmseek.embedder import Embedder
from filmseek.search import SearchResult, keyword_search, semantic_search

QUERIES_FILE = Path("evaluation/queries.yaml")
# The 10 in recall@10 and MRR@10.
TOP = 10

type Search = Callable[[psycopg.Connection, Embedder, str, int], list[SearchResult]]

# Every kind of search that is measured. A variant stays here after another one becomes the default.
VARIANTS: dict[str, Search] = {
    "keyword": lambda connection, _embedder, query, limit: keyword_search(connection, query, limit),
    "semantic": semantic_search,
}


class QueriesError(Exception):
    """The test queries cannot be used as they are."""


class TestQuery(BaseModel):
    # Pytest would otherwise take the name for a class of tests.
    __test__ = False

    query: str = Field(min_length=1)
    # The expected films: id -> a title for the reader. Only the ids are compared.
    films: dict[int, str] = Field(min_length=1, max_length=5)


@dataclass(frozen=True)
class Outcome:
    """How one kind of search did on one query."""

    category: str
    query: str
    recall: float
    reciprocal_rank: float
    missed: list[str]
    embedding_ms: float
    database_ms: float

    @property
    def total_ms(self) -> float:
        return self.embedding_ms + self.database_ms


@dataclass(frozen=True)
class Summary:
    recall: float
    mrr: float
    total_ms: float
    embedding_ms: float
    database_ms: float


class TimedEmbedder:
    """Passes everything on to another embedder and adds up the time that queries take."""

    def __init__(self, embedder: Embedder) -> None:
        self._embedder = embedder
        self.seconds = 0.0

    @property
    def model(self) -> str:
        return self._embedder.model

    def embed_query(self, query: str) -> list[float]:
        start = time.perf_counter()
        vector = self._embedder.embed_query(query)
        self.seconds += time.perf_counter() - start
        return vector

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return self._embedder.embed_texts(texts)


def read_queries(file: Path) -> dict[str, list[TestQuery]]:
    """Read the test queries, grouped by category."""
    # YAML gives untyped data; pydantic checks its shape and turns it into TestQuery objects.
    adapter = TypeAdapter(dict[str, list[TestQuery]])
    return adapter.validate_python(yaml.safe_load(file.read_text(encoding="utf-8")))


def check_films_exist(connection: psycopg.Connection, queries: dict[str, list[TestQuery]]) -> None:
    """Refuse an expected film that is not loaded: no search could find it."""
    expected = {film_id for group in queries.values() for query in group for film_id in query.films}
    rows = connection.execute(
        "SELECT id FROM films WHERE id = ANY(%s)", (list(expected),)
    ).fetchall()
    unknown = expected - {film_id for (film_id,) in rows}
    if unknown:
        raise QueriesError(f"Expected films that are not loaded: {sorted(unknown)}")


def recall(found: list[int], expected: set[int]) -> float:
    """The share of the expected films that were found."""
    return len(expected.intersection(found)) / len(expected)


def reciprocal_rank(found: list[int], expected: set[int]) -> float:
    """1 / the position of the first expected film, or 0 when there is none."""
    for position, film_id in enumerate(found, start=1):
        if film_id in expected:
            return 1 / position
    return 0.0


def evaluate(
    connection: psycopg.Connection,
    embedder: Embedder,
    queries: dict[str, list[TestQuery]],
    search: Search,
) -> list[Outcome]:
    """Run every query through one kind of search."""
    # The first search loads the model and fills the database's cache, so it is not timed.
    search(connection, embedder, "warm-up", TOP)

    outcomes: list[Outcome] = []
    for category, group in queries.items():
        for test in group:
            timed = TimedEmbedder(embedder)
            start = time.perf_counter()
            results = search(connection, timed, test.query, TOP)
            seconds = time.perf_counter() - start

            found = [result.id for result in results]
            expected = set(test.films)
            outcomes.append(
                Outcome(
                    category=category,
                    query=test.query,
                    recall=recall(found, expected),
                    reciprocal_rank=reciprocal_rank(found, expected),
                    missed=[title for id, title in test.films.items() if id not in found],
                    embedding_ms=timed.seconds * 1000,
                    database_ms=(seconds - timed.seconds) * 1000,
                )
            )
    return outcomes


def summarise(outcomes: list[Outcome]) -> Summary:
    return Summary(
        recall=mean(outcome.recall for outcome in outcomes),
        mrr=mean(outcome.reciprocal_rank for outcome in outcomes),
        total_ms=median(outcome.total_ms for outcome in outcomes),
        embedding_ms=median(outcome.embedding_ms for outcome in outcomes),
        database_ms=median(outcome.database_ms for outcome in outcomes),
    )
