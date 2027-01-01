import psycopg
import pytest

from filmseek.cli import print_evaluation
from filmseek.evaluation.evaluate import (
    EXPECTED_FILMS_QUERIES_FILE,
    VARIANTS,
    FilmTitle,
    Outcome,
    QueriesError,
    Score,
    Search,
    TestQuery,
    check_films_exist,
    evaluate,
    evaluate_all,
    read_queries,
    recall,
    reciprocal_rank,
    summarise,
)
from filmseek.search.embed import embed_films
from filmseek.search.embedder import Embedder
from filmseek.search.search import SearchResult
from tests.fake_embedder import FakeEmbedder


def test_recall_is_the_share_of_expected_films_found() -> None:
    assert recall([5, 1, 9], {1, 2}) == 0.5
    assert recall([], {1}) == 0


def test_recall_expects_no_more_than_ten_films() -> None:
    assert recall(list(range(10)), set(range(25))) == 1
    assert recall(list(range(5)), set(range(25))) == 0.5


def test_reciprocal_rank_counts_the_first_expected_film() -> None:
    assert reciprocal_rank([5, 1, 2], {1, 2}) == 0.5
    assert reciprocal_rank([5, 6], {1}) == 0


def test_each_kind_of_search_is_measured(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))
    # No film contains "winter", so only a search by meaning finds film 8.
    queries = {
        "exact": [TestQuery(query="policeman", films={4: "Copper", 5: "Dust"})],
        "plot": [TestQuery(query="winter", films={8: "Snowed In"})],
    }

    keyword = evaluate(sample_films, embedder, queries, VARIANTS["keyword"])
    semantic = evaluate(sample_films, embedder, queries, VARIANTS["semantic"])

    assert [outcome.category for outcome in keyword] == ["exact", "plot"]
    # Keyword search finds only film 4.
    assert keyword[0].score == Score(0.5, 1)
    assert (keyword[0].precision, keyword[0].missed) == (0.1, [FilmTitle(5, "Dust")])
    assert keyword[0].top == [FilmTitle(4, "Copper (1978)")]
    assert (keyword[1].score, keyword[1].missed) == (
        Score(0, 0),
        [FilmTitle(8, "Snowed In")],
    )
    assert (semantic[1].score, semantic[1].missed) == (Score(1, 1), [])
    assert (len(semantic[1].top), semantic[1].top[0]) == (10, FilmTitle(8, "Snowed In (2003)"))
    # Film 3 has no known year.
    assert FilmTitle(3, "Last Train") in semantic[1].top
    assert all(outcome.embedding_ms == 0 for outcome in keyword)
    assert all(outcome.embedding_ms > 0 and outcome.database_ms > 0 for outcome in semantic)


def test_searches_take_turns_and_swap_their_order(
    migrated: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    calls: list[tuple[str, str]] = []

    def search_named(name: str) -> Search:
        def search(
            _connection: psycopg.Connection, _embedder: Embedder, query: str, _limit: int
        ) -> list[SearchResult]:
            calls.append((query, name))
            return []

        return search

    queries = {"plot": [TestQuery(query=query, films={1: "The Seal"}) for query in ("q1", "q2")]}
    searches = {"a": search_named("a"), "b": search_named("b")}
    outcomes = evaluate_all(migrated, embedder, queries, searches)

    assert calls[2:] == [("q1", "a"), ("q1", "b"), ("q2", "b"), ("q2", "a")]
    assert [outcome.query for outcome in outcomes["b"]] == ["q1", "q2"]


def outcome(category: str, score: Score, database_ms: float, missed: list[str]) -> Outcome:
    return Outcome(
        category=category,
        query="a snowy inn",
        score=score,
        precision=score.recall / 10,
        top=[],
        # Nothing is found, so every expected film is missed.
        expected=[FilmTitle(1, title) for title in missed],
        embedding_ms=1,
        database_ms=database_ms,
    )


def test_a_summary_averages_quality_and_takes_the_median_time() -> None:
    summary = summarise(
        [
            outcome("plot", Score(1, 1), 2, []),
            outcome("plot", Score(0.5, 0.5), 4, []),
            outcome("plot", Score(0, 0), 900, []),
        ]
    )

    assert summary.score == Score(0.5, 0.5)
    assert summary.precision == pytest.approx(0.05)
    assert (summary.total_ms, summary.embedding_ms, summary.database_ms) == (5, 1, 4)


def test_the_report_shows_each_category_and_what_is_missing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    print_evaluation(
        "keyword",
        [
            outcome("plot", Score(0, 0), 3, ["Snowed In"]),
            outcome("exact", Score(1, 1), 5, []),
        ],
    )

    output = capsys.readouterr().out
    lines = [line.split() for line in output.splitlines()]
    assert ["overall", "0.50", "0.50", "0.05", "5", "1", "4"] in lines
    assert ["exact", "1.00", "1.00", "0.10", "6", "1", "5"] in lines
    assert "[plot] a snowy inn: Snowed In" in output


def test_an_expected_film_that_is_not_loaded_is_refused(
    sample_films: psycopg.Connection,
) -> None:
    queries = {"plot": [TestQuery(query="a", films={1: "The Seal", 999: "Unknown"})]}

    with pytest.raises(QueriesError, match="999"):
        check_films_exist(sample_films, queries)


def test_the_projects_queries_can_be_read() -> None:
    queries = read_queries(EXPECTED_FILMS_QUERIES_FILE)

    assert list(queries) == ["plot", "exact", "theme"]
    assert all(len(group) == 10 for group in queries.values())
