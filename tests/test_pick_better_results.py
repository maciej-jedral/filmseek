from filmseek.evaluate import EXPECTED_FILMS_QUERIES_FILE, read_queries
from filmseek.pick_better_results import BETTER_RESULTS_QUERIES_FILE, read_comparison_queries


def test_there_are_ten_different_queries_of_each_kind() -> None:
    queries = read_comparison_queries(BETTER_RESULTS_QUERIES_FILE)

    assert list(queries) == ["plot", "exact", "theme"]
    assert all(len(group) == 10 for group in queries.values())
    assert len({test.query.casefold() for group in queries.values() for test in group}) == 30


def test_plot_and_exact_queries_name_the_film_they_were_written_from() -> None:
    queries = read_comparison_queries(BETTER_RESULTS_QUERIES_FILE)

    sources = [test.written_from for test in queries["plot"] + queries["exact"]]
    assert None not in sources
    assert len({film.id for film in sources if film}) == 20
    assert all(test.written_from is None for test in queries["theme"])


def test_the_queries_do_not_overlap_with_those_that_have_expected_films() -> None:
    queries = read_comparison_queries(BETTER_RESULTS_QUERIES_FILE)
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
