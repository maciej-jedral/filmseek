from pathlib import Path

import psycopg
import pytest

from filmseek.cli import print_evaluation
from filmseek.embed import embed_films
from filmseek.evaluate import (
    QUERIES_FILE,
    VARIANTS,
    Outcome,
    QueriesError,
    TestQuery,
    check_films_exist,
    evaluate,
    read_queries,
    recall,
    reciprocal_rank,
    summarise,
)
from tests.fake_embedder import FakeEmbedder


def test_recall_is_the_share_of_expected_films_found() -> None:
    assert recall([5, 1, 9], {1, 2}) == 0.5
    assert recall([], {1}) == 0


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
    assert [(outcome.recall, outcome.reciprocal_rank) for outcome in keyword] == [(0.5, 1), (0, 0)]
    assert [outcome.missed for outcome in keyword] == [["Dust"], ["Snowed In"]]
    assert (semantic[1].recall, semantic[1].reciprocal_rank, semantic[1].missed) == (1, 1, [])
    assert all(outcome.embedding_ms == 0 for outcome in keyword)
    assert all(outcome.embedding_ms > 0 and outcome.database_ms > 0 for outcome in semantic)


def test_a_summary_averages_quality_and_takes_the_median_time() -> None:
    outcomes = [
        Outcome("plot", "a", 1, 1, [], embedding_ms=1, database_ms=2),
        Outcome("plot", "b", 0.5, 0.5, ["B"], embedding_ms=1, database_ms=4),
        Outcome("plot", "c", 0, 0, ["C"], embedding_ms=1, database_ms=900),
    ]

    summary = summarise(outcomes)

    assert (summary.recall, summary.mrr) == (0.5, 0.5)
    assert (summary.total_ms, summary.embedding_ms, summary.database_ms) == (5, 1, 4)


def test_the_report_shows_each_category_and_the_missed_films(
    capsys: pytest.CaptureFixture[str],
) -> None:
    print_evaluation(
        "keyword",
        [
            Outcome("plot", "a snowy inn", 0, 0, ["Snowed In"], embedding_ms=0, database_ms=3),
            Outcome("exact", "Copper", 1, 1, [], embedding_ms=0, database_ms=5),
        ],
    )

    lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert ["overall", "0.50", "0.50", "4", "0", "4"] in lines
    assert ["plot", "0.00", "0.00", "3", "0", "3"] in lines
    assert ["exact", "1.00", "1.00", "5", "0", "5"] in lines
    assert ["[plot]", "a", "snowy", "inn:", "Snowed", "In"] in lines


def test_an_expected_film_that_is_not_loaded_is_refused(
    sample_films: psycopg.Connection,
) -> None:
    queries = {"plot": [TestQuery(query="a", films={1: "The Seal", 999: "Unknown"})]}

    with pytest.raises(QueriesError, match="999"):
        check_films_exist(sample_films, queries)


def test_the_projects_queries_can_be_read() -> None:
    queries = read_queries(Path(QUERIES_FILE))

    assert list(queries) == ["plot", "exact", "theme"]
    assert all(len(group) == 10 for group in queries.values())
