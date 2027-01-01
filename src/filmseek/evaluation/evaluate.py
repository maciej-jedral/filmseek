import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from statistics import mean, median
from typing import Protocol

import psycopg
import yaml
from pydantic import BaseModel, Field, TypeAdapter

from filmseek.search.embedder import Embedder
from filmseek.search.search import SearchResult, hybrid_search, keyword_search, semantic_search

# Relative to the working directory, which is the repo, not to this folder.
EXPECTED_FILMS_QUERIES_FILE = Path("evaluation/find-expected-films/queries.yaml")
# The 10 in recall@10 and MRR@10.
TOP = 10

type Search = Callable[[psycopg.Connection, Embedder, str, int], list[SearchResult]]

# Every kind of search that is measured. A variant stays here after another one becomes the default.
VARIANTS: dict[str, Search] = {
    "keyword": lambda connection, _embedder, query, limit: keyword_search(connection, query, limit),
    "semantic": semantic_search,
    "semantic-indexed": partial(semantic_search, indexed=True),
    "hybrid": hybrid_search,
    "hybrid-indexed": partial(hybrid_search, indexed=True),
    "semantic-chunked": partial(semantic_search, table="film_chunk_embeddings"),
    "semantic-chunked-indexed": partial(
        semantic_search, table="film_chunk_embeddings", indexed=True
    ),
    "hybrid-chunked": partial(hybrid_search, table="film_chunk_embeddings"),
    "hybrid-chunked-indexed": partial(hybrid_search, table="film_chunk_embeddings", indexed=True),
}
# Each search that uses a vector index, with the exact search that it should agree with.
INDEXED = {name: name.removesuffix("-indexed") for name in VARIANTS if name.endswith("-indexed")}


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
    def max_tokens(self) -> int:
        return self._embedder.max_tokens

    def count_tokens(self, words: list[str]) -> list[int]:
        return self._embedder.count_tokens(words)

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


def score(found: list[int], expected: set[int]) -> Score:
    return Score(recall(found, expected), reciprocal_rank(found, expected))


def film_title(result: SearchResult) -> FilmTitle:
    """Name a found film in the same way as the test queries do."""
    year = "" if result.year is None else f" ({result.year})"
    return FilmTitle(result.id, result.title + year)


def evaluate(
    connection: psycopg.Connection,
    embedder: Embedder,
    queries: dict[str, list[TestQuery]],
    search: Search,
) -> list[Outcome]:
    """Run every query through one kind of search."""
    return evaluate_all(connection, embedder, queries, {"search": search})["search"]


def evaluate_all(
    connection: psycopg.Connection,
    embedder: Embedder,
    queries: dict[str, list[TestQuery]],
    searches: dict[str, Search],
) -> dict[str, list[Outcome]]:
    """Run every query through several kinds of search, and return the outcomes of each by name.

    All of them run one query before the next one starts. If the computer is busy for a while, that
    slows them all, and not only the one being measured.
    """
    # The first search loads the model and fills the database's cache, so it is not timed.
    for search in searches.values():
        search(connection, embedder, "warm-up", TOP)

    outcomes: dict[str, list[Outcome]] = {name: [] for name in searches}
    names = list(searches)
    for category, group in queries.items():
        for test in group:
            for name in names:
                outcome = run_query(connection, embedder, category, test, searches[name])
                outcomes[name].append(outcome)
            # The other way round next time, because a search can profit from the one before it.
            names.reverse()
    return outcomes


def run_query(
    connection: psycopg.Connection,
    embedder: Embedder,
    category: str,
    test: TestQuery,
    search: Search,
) -> Outcome:
    timed = TimedEmbedder(embedder)
    start = time.perf_counter()
    results = search(connection, timed, test.query, TOP)
    seconds = time.perf_counter() - start

    top = [film_title(result) for result in results]
    found = [film.id for film in top]
    return Outcome(
        category=category,
        query=test.query,
        score=score(found, set(test.films)),
        precision=len(test.films.keys() & found) / TOP,
        top=top,
        expected=[FilmTitle(id, title) for id, title in test.films.items()],
        embedding_ms=timed.seconds * 1000,
        database_ms=(seconds - timed.seconds) * 1000,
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
