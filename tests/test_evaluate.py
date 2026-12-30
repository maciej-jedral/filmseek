import psycopg
import pytest

from filmseek.cli import print_evaluation
from filmseek.embed import embed_films
from filmseek.evaluate import (
    FILMS_FOUND_BY_LLM_FILE,
    FILMS_FOUND_BY_SEARCH_FILE,
    VARIANTS,
    FilmTitle,
    Judgements,
    Outcome,
    QueriesError,
    Score,
    TestQuery,
    answer_keys,
    check_films_exist,
    evaluate,
    find_unjudged,
    read_judgements,
    read_queries,
    recall,
    reciprocal_rank,
    summarise,
)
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


def test_the_answer_key_adds_only_the_films_that_fit() -> None:
    queries = {
        "plot": [TestQuery(query="a", films={1: "One"}), TestQuery(query="b", films={9: "Nine"})]
    }
    judgements = [Judgements(query="a", fits={2: "Two"}, partly={3: "Three"}, no={4: "Four"})]

    keys = answer_keys(queries, judgements)

    assert keys["a"].independent == {1: "One"}
    assert keys["a"].extended == {1: "One", 2: "Two"}
    assert keys["a"].judged == {1, 2, 3, 4}
    assert keys["b"].extended == {9: "Nine"}


def test_a_judgement_of_an_unknown_query_is_refused() -> None:
    queries = {"plot": [TestQuery(query="a", films={1: "One"})]}

    with pytest.raises(QueriesError, match="typo"):
        answer_keys(queries, [Judgements(query="typo")])


def test_each_kind_of_search_is_measured(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))
    # No film contains "winter", so only a search by meaning finds film 8.
    queries = {
        "exact": [TestQuery(query="policeman", films={5: "Dust"})],
        "plot": [TestQuery(query="winter", films={8: "Snowed In"})],
    }
    keys = answer_keys(queries, [Judgements(query="policeman", fits={4: "Copper"})])

    keyword = evaluate(sample_films, embedder, queries, keys, VARIANTS["keyword"])
    semantic = evaluate(sample_films, embedder, queries, keys, VARIANTS["semantic"])

    assert [outcome.category for outcome in keyword] == ["exact", "plot"]
    # Keyword search finds only film 4, which is not on the independent list.
    assert keyword[0].independent == Score(0, 0)
    assert keyword[0].extended == Score(0.5, 1)
    assert (keyword[0].precision, keyword[0].missed, keyword[0].unjudged) == (
        0.1,
        [FilmTitle(5, "Dust")],
        [],
    )
    assert keyword[0].top == [FilmTitle(4, "Copper (1978)")]
    assert (keyword[1].extended, keyword[1].missed) == (
        Score(0, 0),
        [FilmTitle(8, "Snowed In")],
    )
    assert (semantic[1].extended, semantic[1].missed) == (Score(1, 1), [])
    assert len(semantic[1].unjudged) == 9
    assert (len(semantic[1].top), semantic[1].top[0]) == (10, FilmTitle(8, "Snowed In (2003)"))
    # Film 3 has no known year.
    assert FilmTitle(3, "Last Train") in semantic[1].top
    assert all(outcome.embedding_ms == 0 for outcome in keyword)
    assert all(outcome.embedding_ms > 0 and outcome.database_ms > 0 for outcome in semantic)


def outcome(
    category: str, score: Score, database_ms: float, missed: list[str], unjudged: list[str]
) -> Outcome:
    return Outcome(
        category=category,
        query="a snowy inn",
        independent=Score(0, 0),
        extended=score,
        precision=score.recall / 10,
        top=[],
        missed=[FilmTitle(1, title) for title in missed],
        unjudged=[FilmTitle(2, title) for title in unjudged],
        embedding_ms=1,
        database_ms=database_ms,
    )


def test_a_summary_averages_quality_and_takes_the_median_time() -> None:
    summary = summarise(
        [
            outcome("plot", Score(1, 1), 2, [], []),
            outcome("plot", Score(0.5, 0.5), 4, [], []),
            outcome("plot", Score(0, 0), 900, [], []),
        ]
    )

    assert (summary.independent, summary.extended) == (Score(0, 0), Score(0.5, 0.5))
    assert summary.precision == pytest.approx(0.05)
    assert (summary.total_ms, summary.embedding_ms, summary.database_ms) == (5, 1, 4)


def test_the_report_shows_each_category_and_what_is_missing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    print_evaluation(
        "keyword",
        [
            outcome("plot", Score(0, 0), 3, ["Snowed In"], ["Orbit", "Dust"]),
            outcome("exact", Score(1, 1), 5, [], ["Bees"]),
        ],
    )

    output = capsys.readouterr().out
    lines = [line.split() for line in output.splitlines()]
    assert ["overall", "0.00", "0.00", "0.50", "0.50", "0.05", "5", "1", "4"] in lines
    assert ["exact", "0.00", "0.00", "1.00", "1.00", "0.10", "6", "1", "5"] in lines
    assert "nobody has judged: 3" in output
    assert "[plot] a snowy inn: Snowed In" in output


def test_films_that_nobody_judged_are_listed_without_their_position(
    sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    list(embed_films(sample_films, embedder))
    queries = {
        "plot": [TestQuery(query="snow", films={8: "Snowed In"})],
        "theme": [TestQuery(query="winter", films={8: "Snowed In"})],
    }
    keys = answer_keys(queries, [Judgements(query="snow", no={3: "Last Train"})])

    unjudged = find_unjudged(sample_films, embedder, queries, keys)

    # Ten films for a plot query, less films 3 and 8; for a theme all twenty, less film 8.
    assert len(unjudged["snow"]) == 8
    assert unjudged["snow"] == sorted(unjudged["snow"])
    assert len(unjudged["winter"]) == 19


def test_an_expected_film_that_is_not_loaded_is_refused(
    sample_films: psycopg.Connection,
) -> None:
    queries = {"plot": [TestQuery(query="a", films={1: "The Seal", 999: "Unknown"})]}

    with pytest.raises(QueriesError, match="999"):
        check_films_exist(sample_films, answer_keys(queries, []))


def test_the_projects_queries_and_judgements_can_be_read() -> None:
    queries = read_queries(FILMS_FOUND_BY_LLM_FILE)

    assert list(queries) == ["plot", "exact", "theme"]
    assert all(len(group) == 10 for group in queries.values())
    assert len(answer_keys(queries, read_judgements(FILMS_FOUND_BY_SEARCH_FILE))) == 30
