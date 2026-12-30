from filmseek.compare_searches import QUERIES_FILE, read_comparison_queries
from filmseek.evaluate import (
    FILMS_FOUND_BY_LLM_FILE,
    FILMS_FOUND_BY_SEARCH_FILE,
    answer_keys,
    read_judgements,
    read_queries,
)


def test_there_are_ten_different_queries_of_each_kind() -> None:
    queries = read_comparison_queries(QUERIES_FILE)

    assert list(queries) == ["plot", "exact", "theme"]
    assert all(len(group) == 10 for group in queries.values())
    assert len({test.query.casefold() for group in queries.values() for test in group}) == 30


def test_plot_and_exact_queries_name_the_film_they_were_written_from() -> None:
    queries = read_comparison_queries(QUERIES_FILE)

    sources = [test.written_from for test in queries["plot"] + queries["exact"]]
    assert None not in sources
    assert len({film.id for film in sources if film}) == 20
    assert all(test.written_from is None for test in queries["theme"])


def test_the_queries_do_not_overlap_with_those_that_have_expected_films() -> None:
    queries = read_comparison_queries(QUERIES_FILE)
    keys = answer_keys(
        read_queries(FILMS_FOUND_BY_LLM_FILE), read_judgements(FILMS_FOUND_BY_SEARCH_FILE)
    )

    new_queries = {test.query.casefold() for group in queries.values() for test in group}
    assert new_queries.isdisjoint(query.casefold() for query in keys)

    sources = {
        test.written_from.id for group in queries.values() for test in group if test.written_from
    }
    expected = {film_id for key in keys.values() for film_id in key.extended}
    assert sources.isdisjoint(expected)
