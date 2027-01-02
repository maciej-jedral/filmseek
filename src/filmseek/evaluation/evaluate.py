import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean, median
from typing import Protocol

import psycopg
import yaml
from pydantic import BaseModel, Field, TypeAdapter

from filmseek.evaluation.searches import Search
from filmseek.search.embedder import Embedder
from filmseek.search.search import SearchResult
from filmseek.search.tables import EmbeddingTable

# Relative to the working directory, which is the repo, not to this folder.
EXPECTED_FILMS_QUERIES_FILE = Path("evaluation/find-expected-films/queries.yaml")
# The 10 in recall@10 and MRR@10.
TOP = 10


class QueriesError(Exception):
    """The test queries cannot be used as they are."""


class TestQuery(BaseModel):
    # Pytest would otherwise take the name for a class of tests.
    __test__ = False

    query: str = Field(min_length=1)
    # The expected films: id -> a title for the reader. Only ids are compared.
    films: dict[int, str] = Field(min_length=1)


@dataclass(frozen=True)
class Score:
    """How well the results match the expected films."""

    recall: float
    reciprocal_rank: float


@dataclass(frozen=True)
class FilmTitle:
    """A film as the report names it: its title includes the year, if that is known."""

    id: int
    title: str


@dataclass(frozen=True)
class Outcome:
    """How one kind of search did on one query."""

    category: str
    query: str
    score: Score
    precision: float
    # The films that were found, best first.
    top: list[FilmTitle]
    expected: list[FilmTitle]
    embedding_ms: float
    database_ms: float

    @property
    def missed(self) -> list[FilmTitle]:
        """The expected films that are not in the top ten."""
        # By id, because a title in the test queries can be written differently.
        found = {film.id for film in self.top}
        return [film for film in self.expected if film.id not in found]

    @property
    def total_ms(self) -> float:
        return self.embedding_ms + self.database_ms


@dataclass(frozen=True)
class Summary:
    """The averages over some queries, where a score's reciprocal rank becomes the MRR."""

    score: Score
    precision: float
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

    @property
    def table(self) -> EmbeddingTable:
        return self._embedder.table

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
    expected = {film_id for group in queries.values() for test in group for film_id in test.films}
    rows = connection.execute(
        "SELECT id FROM films WHERE id = ANY(%s)", (list(expected),)
    ).fetchall()
    unknown = expected - {film_id for (film_id,) in rows}
    if unknown:
        raise QueriesError(f"Expected films that are not loaded: {sorted(unknown)}")


def recall(found: list[int], expected: set[int]) -> float:
    """The share of the expected films that were found, of which there can be at most ten."""
    return len(expected.intersection(found)) / min(len(expected), TOP)


def reciprocal_rank(found: list[int], expected: set[int]) -> float:
    """1 / the position of the first expected film, or 0 when there is none."""
    for position, film_id in enumerate(found, start=1):
        if film_id in expected:
            return 1 / position
    return 0.0


def precision(found: list[int], expected: set[int]) -> float:
    """The share of the ten places that hold an expected film."""
    return len(expected.intersection(found)) / TOP


def score(found: list[int], expected: set[int]) -> Score:
    return Score(recall(found, expected), reciprocal_rank(found, expected))


def film_title(result: SearchResult) -> FilmTitle:
    """Name a found film in the same way as the test queries do."""
    year = "" if result.year is None else f" ({result.year})"
    return FilmTitle(result.id, result.title + year)


def evaluate(
    connection: psycopg.Connection, queries: dict[str, list[TestQuery]], search: Search
) -> list[Outcome]:
    """Run every query through one search."""
    return evaluate_all(connection, queries, [search])[search.name]


def evaluate_all(
    connection: psycopg.Connection,
    queries: dict[str, list[TestQuery]],
    searches: Sequence[Search],
) -> dict[str, list[Outcome]]:
    """Run every query through several searches, and return the outcomes of each by name.

    All of them run one query before the next one starts. If the computer is busy for a while, that
    slows them all, and not only the one being measured.
    """
    # The first search loads the model and fills the database's cache, so it is not timed.
    for search in searches:
        search.run(connection, "warm-up", TOP)

    outcomes: dict[str, list[Outcome]] = {search.name: [] for search in searches}
    in_turn = list(searches)
    for category, group in queries.items():
        for test in group:
            for search in in_turn:
                outcomes[search.name].append(run_query(connection, category, test, search))
            # The other way round next time, because a search can profit from the one before it.
            in_turn.reverse()
    return outcomes


def run_query(
    connection: psycopg.Connection, category: str, test: TestQuery, search: Search
) -> Outcome:
    timed = None if search.embedder is None else TimedEmbedder(search.embedder)
    # The same search, but with the embedder that keeps the time.
    search = replace(search, embedder=timed)
    start = time.perf_counter()
    results = search.run(connection, test.query, TOP)
    seconds = time.perf_counter() - start
    embedding_seconds = 0.0 if timed is None else timed.seconds

    top = [film_title(result) for result in results]
    found = [film.id for film in top]
    return Outcome(
        category=category,
        query=test.query,
        score=score(found, set(test.films)),
        precision=precision(found, set(test.films)),
        top=top,
        expected=[FilmTitle(id, title) for id, title in test.films.items()],
        embedding_ms=embedding_seconds * 1000,
        database_ms=(seconds - embedding_seconds) * 1000,
    )


def agreement(exact: list[Outcome], indexed: list[Outcome]) -> float:
    """The share of exact search's top tens that the search with an index found as well."""
    pairs = list(zip(exact, indexed, strict=True))
    same = sum(len(set(first.top) & set(second.top)) for first, second in pairs)
    return same / sum(len(first.top) for first, _ in pairs)


class HasCategory(Protocol):
    """Anything with a category: a class need not name this one to fit, unlike a PHP interface."""

    @property
    def category(self) -> str: ...


def by_category[T: HasCategory](items: list[T]) -> dict[str, list[T]]:
    """Group the items: first all of them as "overall", then those of each category."""
    # dict.fromkeys removes duplicates and, unlike a set, keeps the order.
    categories = dict.fromkeys(item.category for item in items)
    return {"overall": items} | {
        category: [item for item in items if item.category == category] for category in categories
    }


def average(scores: list[Score]) -> Score:
    return Score(
        recall=mean(score.recall for score in scores),
        reciprocal_rank=mean(score.reciprocal_rank for score in scores),
    )


def summarise(outcomes: list[Outcome]) -> Summary:
    return Summary(
        score=average([outcome.score for outcome in outcomes]),
        precision=mean(outcome.precision for outcome in outcomes),
        total_ms=median(outcome.total_ms for outcome in outcomes),
        embedding_ms=median(outcome.embedding_ms for outcome in outcomes),
        database_ms=median(outcome.database_ms for outcome in outcomes),
    )
