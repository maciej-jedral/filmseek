import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median

import psycopg
import yaml
from pydantic import BaseModel, Field, TypeAdapter

from filmseek.embedder import Embedder
from filmseek.search import SearchResult, hybrid_search, keyword_search, semantic_search

FILMS_FOUND_BY_LLM_FILE = Path("evaluation/answer-key/films-found-by-llm.yaml")
FILMS_FOUND_BY_SEARCH_FILE = Path("evaluation/answer-key/films-found-by-search.yaml")
# The 10 in recall@10 and MRR@10.
TOP = 10
# How many films of each search are judged. Themes have more films that fit, so they go deeper.
POOL_DEPTH = {"theme": 30}

type Search = Callable[[psycopg.Connection, Embedder, str, int], list[SearchResult]]

# Every kind of search that is measured. A variant stays here after another one becomes the default.
VARIANTS: dict[str, Search] = {
    "keyword": lambda connection, _embedder, query, limit: keyword_search(connection, query, limit),
    "semantic": semantic_search,
    "hybrid": hybrid_search,
}


class QueriesError(Exception):
    """The test queries cannot be used as they are."""


class TestQuery(BaseModel):
    # Pytest would otherwise take the name for a class of tests.
    __test__ = False

    query: str = Field(min_length=1)
    # The independent list of expected films: id -> a title for the reader. Only ids are compared.
    films: dict[int, str] = Field(min_length=1)


class Judgements(BaseModel):
    """What was decided about the films that searches found for one query: id -> title."""

    query: str
    fits: dict[int, str] = {}
    partly: dict[int, str] = {}
    no: dict[int, str] = {}


@dataclass(frozen=True)
class AnswerKey:
    """What is known about the films of one query."""

    independent: dict[int, str]
    # The independent list and the films that were judged to fit.
    extended: dict[int, str]
    # Every film somebody has decided about, whether it fits or not.
    judged: set[int]


@dataclass(frozen=True)
class Score:
    """How well the results match one list of expected films."""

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
    independent: Score
    extended: Score
    precision: float
    # The films that were found, best first.
    top: list[FilmTitle]
    # Films of the extended list that are not in the top 10.
    missed: list[FilmTitle]
    # Films in the top 10 that nobody has judged. They count as wrong.
    unjudged: list[FilmTitle]
    embedding_ms: float
    database_ms: float

    @property
    def total_ms(self) -> float:
        return self.embedding_ms + self.database_ms


@dataclass(frozen=True)
class Summary:
    """The averages over some queries, where a score's reciprocal rank becomes the MRR."""

    independent: Score
    extended: Score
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


def read_judgements(file: Path) -> list[Judgements]:
    adapter = TypeAdapter(list[Judgements])
    return adapter.validate_python(yaml.safe_load(file.read_text(encoding="utf-8")))


def answer_keys(
    queries: dict[str, list[TestQuery]], judgements: list[Judgements]
) -> dict[str, AnswerKey]:
    """Combine the independent lists with the judgements, by query."""
    by_query = {judgement.query: judgement for judgement in judgements}
    texts = {test.query for group in queries.values() for test in group}
    unknown = by_query.keys() - texts
    if unknown:
        raise QueriesError(f"Judgements for queries that do not exist: {sorted(unknown)}")

    keys: dict[str, AnswerKey] = {}
    for group in queries.values():
        for test in group:
            judged = by_query.get(test.query, Judgements(query=test.query))
            extended = test.films | judged.fits
            keys[test.query] = AnswerKey(
                independent=test.films,
                extended=extended,
                judged=extended.keys() | judged.partly.keys() | judged.no.keys(),
            )
    return keys


def check_films_exist(connection: psycopg.Connection, keys: dict[str, AnswerKey]) -> None:
    """Refuse an expected film that is not loaded: no search could find it."""
    expected = {film_id for key in keys.values() for film_id in key.extended}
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
    """Name a found film in the same way as the lists of expected films do."""
    year = "" if result.year is None else f" ({result.year})"
    return FilmTitle(result.id, result.title + year)


def evaluate(
    connection: psycopg.Connection,
    embedder: Embedder,
    queries: dict[str, list[TestQuery]],
    keys: dict[str, AnswerKey],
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

            top = [film_title(result) for result in results]
            found = [film.id for film in top]
            key = keys[test.query]
            outcomes.append(
                Outcome(
                    category=category,
                    query=test.query,
                    independent=score(found, set(key.independent)),
                    extended=score(found, set(key.extended)),
                    precision=len(key.extended.keys() & found) / TOP,
                    top=top,
                    missed=[
                        FilmTitle(id, title)
                        for id, title in key.extended.items()
                        if id not in found
                    ],
                    unjudged=[film for film in top if film.id not in key.judged],
                    embedding_ms=timed.seconds * 1000,
                    database_ms=(seconds - timed.seconds) * 1000,
                )
            )
    return outcomes


def by_category(outcomes: list[Outcome]) -> dict[str, list[Outcome]]:
    """Group the outcomes: first all of them as "overall", then those of each category."""
    # dict.fromkeys removes duplicates and, unlike a set, keeps the order.
    categories = dict.fromkeys(outcome.category for outcome in outcomes)
    return {"overall": outcomes} | {
        category: [outcome for outcome in outcomes if outcome.category == category]
        for category in categories
    }


def average(scores: list[Score]) -> Score:
    return Score(
        recall=mean(score.recall for score in scores),
        reciprocal_rank=mean(score.reciprocal_rank for score in scores),
    )


def summarise(outcomes: list[Outcome]) -> Summary:
    return Summary(
        independent=average([outcome.independent for outcome in outcomes]),
        extended=average([outcome.extended for outcome in outcomes]),
        precision=mean(outcome.precision for outcome in outcomes),
        total_ms=median(outcome.total_ms for outcome in outcomes),
        embedding_ms=median(outcome.embedding_ms for outcome in outcomes),
        database_ms=median(outcome.database_ms for outcome in outcomes),
    )


def find_unjudged(
    connection: psycopg.Connection,
    embedder: Embedder,
    queries: dict[str, list[TestQuery]],
    keys: dict[str, AnswerKey],
) -> dict[str, list[int]]:
    """The films that the searches found and nobody has judged, by query.

    They come in order of their id, which hides the search that found them and at what position.
    """
    unjudged: dict[str, list[int]] = {}
    for category, group in queries.items():
        depth = POOL_DEPTH.get(category, TOP)
        for test in group:
            found = {
                result.id
                for search in VARIANTS.values()
                for result in search(connection, embedder, test.query, depth)
            }
            unjudged[test.query] = sorted(found - keys[test.query].judged)
    return unjudged
