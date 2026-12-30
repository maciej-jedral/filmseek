"""Keeps the results of `filmseek evaluate` in the repo: a JSON file for each kind of search."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from filmseek.evaluate import FilmTitle, Outcome, Summary, by_category, summarise

RESULTS_DIRECTORY = Path("evaluation/results")


@dataclass(frozen=True)
class QueryResult:
    category: str
    query: str
    top: list[FilmTitle]
    missed: list[FilmTitle]
    unjudged: list[FilmTitle]


@dataclass(frozen=True)
class SavedResults:
    """The content of one file. The commit that changes the file shows which code made it."""

    search: str
    saved_at: str
    films: int
    # The model the project uses. Keyword search does not need it.
    embedding_model: str
    # The averages: overall and for each category.
    summaries: dict[str, Summary]
    queries: list[QueryResult]


def save_results(
    directory: Path,
    saved_at: datetime,
    films: int,
    embedding_model: str,
    outcomes: dict[str, list[Outcome]],
) -> list[Path]:
    """Write one file for each kind of search, given its outcomes by name, over any older one."""
    directory.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    for search, group in outcomes.items():
        results = SavedResults(
            search=search,
            saved_at=saved_at.isoformat(timespec="seconds"),
            films=films,
            embedding_model=embedding_model,
            summaries={label: summarise(part) for label, part in by_category(group).items()},
            queries=[query_result(outcome) for outcome in group],
        )
        # asdict turns the nested dataclasses into dicts, which is what the json module can write.
        text = json.dumps(asdict(results), ensure_ascii=False, indent=2)
        file = directory / f"{search}.json"
        file.write_text(text + "\n", encoding="utf-8")
        files.append(file)
    return files


def query_result(outcome: Outcome) -> QueryResult:
    return QueryResult(
        category=outcome.category,
        query=outcome.query,
        top=outcome.top,
        missed=outcome.missed,
        unjudged=outcome.unjudged,
    )
