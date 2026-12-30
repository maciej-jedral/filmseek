"""Keeps the results of `filmseek evaluate` as JSON files in the repo, one for each milestone."""

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from filmseek.evaluate import FilmTitle, Outcome, Summary, by_category, summarise

RESULTS_DIRECTORY = Path("evaluation/results")


class ResultsError(Exception):
    """The results cannot be saved under this name."""


@dataclass(frozen=True)
class QueryResult:
    category: str
    query: str
    top: list[FilmTitle]
    missed: list[FilmTitle]
    unjudged: list[FilmTitle]


@dataclass(frozen=True)
class SearchResults:
    """How one kind of search did: the averages, overall and per category, and every query."""

    summaries: dict[str, Summary]
    queries: list[QueryResult]


@dataclass(frozen=True)
class SavedResults:
    """The content of one file. The commit that adds the file shows which code made it."""

    name: str
    saved_at: str
    films: int
    embedding_model: str
    searches: dict[str, SearchResults]


def results_file(directory: Path, name: str, replace: bool) -> Path:
    """The file for this name. Refuses a bad name, and one that is taken unless `replace` is set."""
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise ResultsError(f"Use only lowercase letters, digits and hyphens in a name: {name!r}")
    file = directory / f"{name}.json"
    if file.exists() and not replace:
        raise ResultsError(f"{file} exists already; add --replace to overwrite it")
    return file


def save_results(
    file: Path,
    saved_at: datetime,
    films: int,
    embedding_model: str,
    outcomes: dict[str, list[Outcome]],
) -> None:
    """Write what every kind of search did, given its outcomes by name."""
    results = SavedResults(
        name=file.stem,
        saved_at=saved_at.isoformat(timespec="seconds"),
        films=films,
        embedding_model=embedding_model,
        searches={search: search_results(group) for search, group in outcomes.items()},
    )
    file.parent.mkdir(parents=True, exist_ok=True)
    # asdict turns the nested dataclasses into dicts, which is what the json module can write.
    text = json.dumps(asdict(results), ensure_ascii=False, indent=2)
    file.write_text(text + "\n", encoding="utf-8")


def search_results(outcomes: list[Outcome]) -> SearchResults:
    return SearchResults(
        summaries={label: summarise(group) for label, group in by_category(outcomes).items()},
        queries=[
            QueryResult(
                category=outcome.category,
                query=outcome.query,
                top=outcome.top,
                missed=outcome.missed,
                unjudged=outcome.unjudged,
            )
            for outcome in outcomes
        ],
    )
