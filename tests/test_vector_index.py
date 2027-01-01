import psycopg
import pytest

from filmseek.cli import print_index_comparison
from filmseek.evaluation.evaluate import (
    FilmTitle,
    Outcome,
    Score,
    agreement,
)
from filmseek.evaluation.searches import INDEXED, VARIANTS
from filmseek.evaluation.vector_index import temporary_indexes
from filmseek.search.embed import embed_chunks, embed_films
from tests.fake_embedder import FakeEmbedder


@pytest.fixture
def embedded(sample_films: psycopg.Connection, embedder: FakeEmbedder) -> psycopg.Connection:
    """Film 3 is about snow for so long that its pieces fill the top rows."""
    sample_films.execute("UPDATE films SET plot = repeat('snow ', 20000) WHERE id = 3")
    list(embed_films(sample_films, embedder))
    list(embed_chunks(sample_films, embedder))
    # With so few films Postgres would rather read them all, so take that choice away.
    sample_films.execute("SET enable_seqscan = off")
    sample_films.execute("SET enable_bitmapscan = off")
    sample_films.execute("SET enable_sort = off")
    return sample_films


def index_scans(connection: psycopg.Connection) -> int:
    row = connection.execute("""
        SELECT sum(pg_stat_get_xact_numscans(indexrelid)) FROM pg_stat_user_indexes
        WHERE indexrelname IN ('film_embeddings_nearest', 'film_chunk_embeddings_nearest')
    """).fetchone()
    assert row is not None
    return row[0]


@pytest.mark.parametrize("limit", [1, 10, 50])
@pytest.mark.parametrize("name", INDEXED)
def test_the_index_finds_as_many_different_films(
    embedded: psycopg.Connection, embedder: FakeEmbedder, name: str, limit: int
) -> None:
    with temporary_indexes(embedded):
        results = VARIANTS[name](embedded, embedder, "winter", limit)
        assert index_scans(embedded) > 0

    assert len(results) == len({film.id for film in results}) == min(limit, 20)
    exact = VARIANTS[INDEXED[name]](embedded, embedder, "winter", limit)
    assert results[0].id == exact[0].id
    assert results[0].score == pytest.approx(exact[0].score)


def test_the_indexes_are_removed_even_after_an_error(embedded: psycopg.Connection) -> None:
    def indexes() -> int:
        return len(
            embedded.execute("SELECT FROM pg_indexes WHERE indexdef LIKE '%hnsw%'").fetchall()
        )

    with pytest.raises(RuntimeError), temporary_indexes(embedded):
        assert indexes() == 2
        raise RuntimeError

    assert indexes() == 0


def outcome(films: list[int], total_ms: float) -> Outcome:
    return Outcome(
        category="plot",
        query="a snowy inn",
        score=Score(0, 0),
        precision=0,
        top=[FilmTitle(id, str(id)) for id in films],
        expected=[],
        embedding_ms=0,
        database_ms=total_ms,
    )


def test_agreement_is_the_share_of_the_same_films_in_any_order() -> None:
    exact = [outcome([1, 2], 1), outcome([3, 4], 1)]
    assert agreement(exact, [outcome([2, 1], 1), outcome([3, 9], 1)]) == 0.75


def test_the_report_compares_the_index_with_exact_search(
    capsys: pytest.CaptureFixture[str],
) -> None:
    outcomes = {name: [outcome([1, 2], 100)] for name in INDEXED.values()}
    outcomes |= {name: [outcome([1, 9], 80)] for name in INDEXED}

    print_index_comparison(outcomes)

    lines = [line.split() for line in capsys.readouterr().out.splitlines()]
    assert ["semantic", "50.0%", "100", "80", "-20%"] in lines
