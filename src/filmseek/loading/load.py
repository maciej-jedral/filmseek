from dataclasses import dataclass
from pathlib import Path

import psycopg

from filmseek.loading.cleaning import clean_plot, clean_text
from filmseek.loading.corpus import read_metadata, read_plots

MINIMUM_WORDS = 20


@dataclass(frozen=True)
class LoadResult:
    loaded: int
    without_metadata: int
    without_plot: int
    too_short: int


def load(connection: psycopg.Connection, archive: Path) -> LoadResult:
    """Load the films from the archive. Films that are already in the database are updated."""
    metadata = read_metadata(archive)
    rows: list[tuple[int, str, int | None, list[str], str]] = []
    films_with_plot = 0
    without_metadata = 0
    too_short = 0

    for film_id, raw_plot in read_plots(archive):
        film = metadata.get(film_id)
        if film is None:
            without_metadata += 1
            continue
        films_with_plot += 1
        plot = clean_plot(raw_plot)
        if len(plot.split()) < MINIMUM_WORDS:
            too_short += 1
            continue
        rows.append((film_id, clean_text(film.title), film.year, film.genres, plot))

    # One transaction: either every film is loaded or none is.
    with connection.transaction(), connection.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO films (id, title, year, genres, plot)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                title = excluded.title,
                year = excluded.year,
                genres = excluded.genres,
                plot = excluded.plot
            """,
            rows,
        )
    return LoadResult(
        loaded=len(rows),
        without_metadata=without_metadata,
        without_plot=len(metadata) - films_with_plot,
        too_short=too_short,
    )
