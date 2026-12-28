"""Reads the CMU Movie Summary Corpus straight from its archive, without unpacking it to disk."""

import json
import tarfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

CORPUS_URL = "https://www.cs.cmu.edu/~ark/personas/data/MovieSummaries.tar.gz"
CORPUS_SHA256 = "6c3bd3d42046c4b87e2267f2e2599ba6f651b8ad23a8998237c3d2bb338ac559"

# The first known film is from 1888; the corpus was collected in 2012 and lists some planned films.
KNOWN_YEARS = range(1888, 2015)


@dataclass(frozen=True)
class Metadata:
    title: str
    year: int | None
    genres: list[str]


def read_metadata(archive: Path) -> dict[int, Metadata]:
    metadata: dict[int, Metadata] = {}
    for line in read_lines(archive, "MovieSummaries/movie.metadata.tsv"):
        # Wikipedia id, Freebase id, title, release date, revenue, runtime, languages, countries,
        # genres. The names starting with an underscore are not used.
        film_id, _freebase, title, date, _revenue, _runtime, _languages, _countries, genres = (
            line.split("\t")
        )
        # Genres are a JSON object of Freebase ids and names: {"/m/07s9rl0": "Drama"}.
        metadata[int(film_id)] = Metadata(
            title, parse_year(date), list(json.loads(genres).values())
        )
    return metadata


def read_plots(archive: Path) -> Iterator[tuple[int, str]]:
    for line in read_lines(archive, "MovieSummaries/plot_summaries.txt"):
        film_id, plot = line.split("\t")
        yield int(film_id), plot


def read_lines(archive: Path, name: str) -> Iterator[str]:
    with tarfile.open(archive) as tar:
        file = tar.extractfile(name)
        if file is None:
            raise ValueError(f"{name} in {archive} is not a file")
        for line in file:
            yield line.decode().rstrip("\n")


def parse_year(date: str) -> int | None:
    """Take the year from "2001-08-24", "2001-08" or "2001"; None if it is missing or impossible."""
    year = date[:4]
    if year.isdecimal() and int(year) in KNOWN_YEARS:
        return int(year)
    return None
