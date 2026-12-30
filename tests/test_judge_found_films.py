from datetime import date
from pathlib import Path

import pytest

from filmseek.cli import print_verdicts
from filmseek.evaluation.evaluate import EXPECTED_FILMS_QUERIES_FILE, FilmTitle, read_queries
from filmseek.evaluation.judge_found_films import (
    FOUND_FILMS_QUERIES_FILE,
    Comparison,
    Judgement,
    RoundAnswer,
    Tally,
    Verdict,
    clear_winner,
    count_agreements,
    decide,
    read_comparison_queries,
    read_judgements,
    sign_test,
    still_to_judge,
    tally,
)


def test_there_are_ten_different_queries_of_each_kind() -> None:
    queries = read_comparison_queries(FOUND_FILMS_QUERIES_FILE)

    assert list(queries) == ["plot", "exact", "theme"]
    assert all(len(group) == 10 for group in queries.values())
    assert len({test.query.casefold() for group in queries.values() for test in group}) == 30


def test_plot_and_exact_queries_name_the_film_they_were_written_from() -> None:
    queries = read_comparison_queries(FOUND_FILMS_QUERIES_FILE)

    sources = [test.written_from for test in queries["plot"] + queries["exact"]]
    assert None not in sources
    assert len({film.id for film in sources if film}) == 20
    assert all(test.written_from is None for test in queries["theme"])


def test_the_queries_do_not_overlap_with_those_that_have_expected_films() -> None:
    queries = read_comparison_queries(FOUND_FILMS_QUERIES_FILE)
    old_tests = [
        test for group in read_queries(EXPECTED_FILMS_QUERIES_FILE).values() for test in group
    ]

    new_queries = {test.query.casefold() for group in queries.values() for test in group}
    assert new_queries.isdisjoint(test.query.casefold() for test in old_tests)

    sources = {
        test.written_from.id for group in queries.values() for test in group if test.written_from
    }
    expected = {film_id for test in old_tests for film_id in test.films}
    assert sources.isdisjoint(expected)


def comparison(
    query: str = "a snowy inn",
    category: str = "plot",
    keyword: tuple[int, ...] = (1, 2),
    hybrid: tuple[int, ...] = (2, 1),
) -> Comparison:
    top = {
        "keyword": [FilmTitle(id, f"Film {id}") for id in keyword],
        "hybrid": [FilmTitle(id, f"Film {id}") for id in hybrid],
    }
    return Comparison(category, query, "keyword", "hybrid", top)


def judgement(one: str, two: str) -> Judgement:
    """How comparison() was judged in the two rounds."""
    return Judgement(
        query="a snowy inn",
        top={"keyword": [1, 2], "hybrid": [2, 1]},
        rounds=[RoundAnswer(one, "One."), RoundAnswer(two, "Two.")],
        judge="a-model",
        judged_on=date(2026, 12, 30),
    )


def verdicts(keyword: int, hybrid: int, ties: int = 0, not_judged: int = 0) -> list[Verdict]:
    better = ["keyword"] * keyword + ["hybrid"] * hybrid + ["tie"] * ties + [None] * not_judged
    return [Verdict(comparison(), search, []) for search in better]


@pytest.mark.parametrize(
    ("one", "two", "better"),
    [
        ("hybrid", "hybrid", "hybrid"),
        ("hybrid", "keyword", "tie"),
        ("hybrid", "tie", "tie"),
        ("tie", "tie", "tie"),
    ],
)
def test_a_search_wins_only_when_both_rounds_prefer_it(one: str, two: str, better: str) -> None:
    [verdict] = decide([comparison()], [judgement(one, two)])
    assert verdict.better == better


def test_identical_lists_are_a_tie_without_a_judge() -> None:
    [same, empty] = decide(
        [comparison(hybrid=(1, 2)), comparison(keyword=(), hybrid=())],
        [],
    )
    assert (same.better, empty.better) == ("tie", "tie")
    assert still_to_judge([same, empty]) == []


@pytest.mark.parametrize("hybrid", [(2, 3), (2,), (2, 1, 3)])
def test_a_verdict_is_outdated_when_a_search_returns_something_else(
    hybrid: tuple[int, ...],
) -> None:
    [verdict] = decide([comparison(hybrid=hybrid)], [judgement("hybrid", "hybrid")])
    assert (verdict.better, verdict.rounds) == (None, [])


def test_a_verdict_is_outdated_when_the_order_changes() -> None:
    changed = comparison(keyword=(1, 2, 3), hybrid=(2, 1))
    old = judgement("hybrid", "hybrid").model_copy(
        update={"top": {"keyword": [2, 1, 3], "hybrid": [2, 1]}}
    )
    assert decide([changed], [old])[0].better is None


def test_a_small_batch_takes_queries_evenly_from_the_categories() -> None:
    waiting = [
        Verdict(comparison(query, category), None, [])
        for category, queries in {"plot": "abc", "exact": "d", "theme": "efg"}.items()
        for query in queries
    ]

    def chosen(count: int | None) -> str:
        return "".join(comparison.query for comparison in still_to_judge(waiting, count))

    assert chosen(3) == "ade"
    # "exact" has run out, so the others fill its place.
    assert chosen(5) == "abdef"
    assert chosen(None) == chosen(99) == "abcdefg"


def test_the_sign_test() -> None:
    # 5 to 0: the chance of five equal coin tosses, for either side.
    assert sign_test(5, 0) == sign_test(0, 5) == 2 / 2**5
    assert sign_test(0, 0) == sign_test(3, 3) == 1


def test_a_clear_winner_needs_a_large_difference_and_every_verdict() -> None:
    # The limits: 21 to 9 gives p = 0.043 and 20 to 10 gives 0.099; 6 to 0 0.031 and 5 to 0 0.063.
    assert clear_winner(verdicts(21, 9)) == "keyword"
    assert clear_winner(verdicts(9, 21)) == "hybrid"
    assert clear_winner(verdicts(20, 10)) is None
    assert clear_winner(verdicts(0, 6, ties=24)) == "hybrid"
    assert clear_winner(verdicts(0, 5, ties=25)) is None
    assert clear_winner(verdicts(0, 29, not_judged=1)) is None


def test_verdicts_are_counted() -> None:
    assert tally(verdicts(1, 2, 3, 4)) == Tally(1, 2, 3, 4)


def test_agreement_counts_only_what_judges_saw() -> None:
    judged = [
        decide([comparison()], [judgement(one, two)])[0]
        for one, two in [("hybrid", "hybrid"), ("tie", "tie"), ("hybrid", "tie")]
    ]
    assert count_agreements(judged + verdicts(0, 0, ties=1, not_judged=1)) == (2, 3)


def test_no_file_of_answers_means_that_nothing_is_judged(tmp_path: Path) -> None:
    assert read_judgements(tmp_path / "judge-answers.yaml") == []


def test_the_report_gives_a_conclusion_for_the_overall_row_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exact = [Verdict(comparison(category="exact"), "keyword", [])]
    print_verdicts(verdicts(0, 9) + exact)

    report = capsys.readouterr().out
    assert "keyword against hybrid, 10 queries: hybrid is better" in report
    rows = [line.split() for line in report.splitlines()]
    assert ["overall", "1", "9", "0", "0"] in rows
    assert ["plot", "0", "9", "0", "0"] in rows
    assert ["exact", "1", "0", "0", "0"] in rows
    assert report.count("is better") == 1
