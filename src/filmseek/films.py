from dataclasses import dataclass

import psycopg
from psycopg.rows import class_row


@dataclass(frozen=True)
class Film:
    id: int
    title: str
    year: int | None
    genres: list[str]
    plot: str


def count_films(connection: psycopg.Connection) -> int:
    row = connection.execute("SELECT count(*) FROM films").fetchone()
    assert row is not None
    return row[0]


def find_films(connection: psycopg.Connection, film_ids: set[int]) -> dict[int, Film]:
    """Read several films at once, by id. An id that is not loaded is left out."""
    with connection.cursor(row_factory=class_row(Film)) as cursor:
        cursor.execute(
            "SELECT id, title, year, genres, plot FROM films WHERE id = ANY(%s)", (list(film_ids),)
        )
        return {film.id: film for film in cursor}


def find_film(connection: psycopg.Connection, film_id: int) -> Film | None:
    # class_row builds a Film from each row, matching columns to fields by name.
    with connection.cursor(row_factory=class_row(Film)) as cursor:
        cursor.execute("SELECT id, title, year, genres, plot FROM films WHERE id = %s", (film_id,))
        return cursor.fetchone()
