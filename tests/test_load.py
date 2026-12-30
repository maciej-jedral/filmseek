import io
import tarfile
from pathlib import Path

import psycopg
import pytest

from filmseek.films import Film, find_film
from filmseek.loading.corpus import parse_year
from filmseek.loading.load import LoadResult, load

LONG_PLOT = "A lighthouse keeper adopts a seal. " * 4


def write_archive(path: Path, metadata: list[str], plots: list[str]) -> Path:
    with tarfile.open(path, "w:gz") as tar:
        for name, lines in [("movie.metadata.tsv", metadata), ("plot_summaries.txt", plots)]:
            content = "".join(line + "\n" for line in lines).encode()
            member = tarfile.TarInfo(f"MovieSummaries/{name}")
            member.size = len(content)
            tar.addfile(member, io.BytesIO(content))
    return path


def metadata_line(film_id: int, title: str, date: str = "2001-08-24") -> str:
    genres = '{"/m/07s9rl0": "Drama", "/m/0hqxf": "Family Film"}'
    return f"{film_id}\t/m/x\t{title}\t{date}\t\t98.0\t{{}}\t{{}}\t{genres}"


def test_films_are_cleaned_and_loaded_and_the_rest_is_counted(
    migrated: psycopg.Connection, tmp_path: Path
) -> None:
    archive = write_archive(
        tmp_path / "films.tar.gz",
        [
            metadata_line(1, "Seal &amp; Son"),
            metadata_line(2, "No plot"),
            metadata_line(3, "Short once cleaned"),
        ],
        [
            f"1\t{LONG_PLOT}{{{{cn}}}}",
            "3\tToo short. {{cite web|" + "word " * 30 + "}}",
            f"4\t{LONG_PLOT}",
        ],
    )

    result = load(migrated, archive)

    assert result == LoadResult(loaded=1, without_metadata=1, without_plot=1, too_short=1)
    assert find_film(migrated, 1) == Film(
        id=1,
        title="Seal & Son",
        year=2001,
        genres=["Drama", "Family Film"],
        plot=LONG_PLOT.strip(),
    )
    assert migrated.execute("SELECT count(*) FROM films").fetchone() == (1,)


def test_loading_again_updates_films_without_duplicates(
    migrated: psycopg.Connection, tmp_path: Path
) -> None:
    for title in ["Old title", "New title"]:
        archive = write_archive(
            tmp_path / "films.tar.gz", [metadata_line(1, title)], [f"1\t{LONG_PLOT}"]
        )
        load(migrated, archive)

    assert migrated.execute("SELECT title FROM films").fetchall() == [("New title",)]


@pytest.mark.parametrize(
    ("date", "year"),
    [
        ("2001-08-24", 2001),
        ("1988", 1988),
        ("1888", 1888),
        ("2014-01", 2014),
        ("", None),
        ("1010-12-02", None),
        ("1887", None),
        ("2015", None),
    ],
)
def test_parse_year(date: str, year: int | None) -> None:
    assert parse_year(date) == year
