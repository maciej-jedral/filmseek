"""Keeps the results of `filmseek evaluate` in the repo, as JSON files.

Each embedding model has its own folder, so that saving the results of one leaves the others alone.
"""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from filmseek.evaluation.evaluate import FilmTitle, Outcome, Summary, by_category, summarise
from filmseek.evaluation.judge_found_films import (
    PAIRS,
    RoundAnswer,
    Tally,
    Verdict,
    clear_winner,
    count_agreements,
    of_pair,
    tally,
)

# Relative to the working directory, which is the repo, not to this folder.
EXPECTED_FILMS_RESULTS = Path("evaluation/find-expected-films/results")
FOUND_FILMS_RESULTS = Path("evaluation/judge-found-films/results")
# Lists the models with saved results, because a static page cannot list folders.
MODELS_FILE = Path("evaluation/models.json")


@dataclass(frozen=True)
class SavedModel:
    """An entry of models.json."""

    name: str
    # The folder with this model's files, inside the results folder of each test.
    folder: str


@dataclass(frozen=True)
class QueryResult:
    category: str
    query: str
    expected: list[FilmTitle]
    top: list[FilmTitle]
    missed: list[FilmTitle]


@dataclass(frozen=True)
class SavedResults:
    """The content of the file of one kind of search.

    The commit that changes the file shows which code made it.
    """

    search: str
    saved_at: str
    films: int
    # Null for keyword search, which uses no model.
    embedding_model: str | None
    # The averages: overall and for each category.
    summaries: dict[str, Summary]
    queries: list[QueryResult]


@dataclass(frozen=True)
class ComparedQuery:
    """How two searches compare on one query."""

    category: str
    query: str
    # The better search, "tie", or null if the comparison is not judged.
    better: str | None
    rounds: list[RoundAnswer]
    # The top ten of each search.
    top: dict[str, list[FilmTitle]]


@dataclass(frozen=True)
class SavedComparisons:
    """The content of the file of one pair of searches in the judge-found-films test."""

    first: str
    second: str
    saved_at: str
    films: int
    embedding_model: str
    # The better search, or null if there is no clear winner.
    clear_winner: str | None
    # Overall and for each category.
    tallies: dict[str, Tally]
    # In how many of the comparisons that judges saw, both rounds gave the same answer.
    rounds_agree: int
    judged_in_two_rounds: int
    queries: list[ComparedQuery]


def model_folder(model: str) -> str:
    """The part of the name after the last slash: BAAI/bge-small-en-v1.5 -> bge-small-en-v1.5."""
    return model.rsplit("/", maxsplit=1)[-1]


def save_results(
    directory: Path,
    saved_at: datetime,
    films: int,
    embedding_model: str,
    outcomes: dict[str, list[Outcome]],
) -> list[Path]:
    """Write one file for each kind of search, given its outcomes by name, over any older one.

    They go in the model's folder, except the file of keyword search, which all models share.
    """
    model_directory = directory / model_folder(embedding_model)
    model_directory.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    for search, group in outcomes.items():
        uses_model = search != "keyword"
        results = SavedResults(
            search=search,
            saved_at=saved_at.isoformat(timespec="seconds"),
            films=films,
            embedding_model=embedding_model if uses_model else None,
            summaries={label: summarise(part) for label, part in by_category(group).items()},
            queries=[query_result(outcome) for outcome in group],
        )
        file = (model_directory if uses_model else directory) / f"{search}.json"
        # asdict turns the nested dataclasses into dicts, which the json module can write.
        write_json(file, asdict(results))
        files.append(file)
    return files


def save_comparisons(
    directory: Path,
    saved_at: datetime,
    films: int,
    embedding_model: str,
    verdicts: list[Verdict],
) -> list[Path]:
    """Write one file for each pair of searches to the model's folder, over any older one."""
    model_directory = directory / model_folder(embedding_model)
    model_directory.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    for first, second in PAIRS:
        group = of_pair(verdicts, first, second)
        rounds_agree, judged_in_two_rounds = count_agreements(group)
        results = SavedComparisons(
            first=first,
            second=second,
            saved_at=saved_at.isoformat(timespec="seconds"),
            films=films,
            embedding_model=embedding_model,
            clear_winner=clear_winner(group),
            tallies={label: tally(part) for label, part in by_category(group).items()},
            rounds_agree=rounds_agree,
            judged_in_two_rounds=judged_in_two_rounds,
            queries=[compared_query(verdict) for verdict in group],
        )
        file = model_directory / f"{first}-vs-{second}.json"
        write_json(file, asdict(results))
        files.append(file)
    return files


def read_models(file: Path) -> list[SavedModel]:
    """Read the models with saved results. There is no file before the first save."""
    if not file.exists():
        return []
    return TypeAdapter(list[SavedModel]).validate_json(file.read_text(encoding="utf-8"))


def add_model(file: Path, model: str) -> None:
    """Add the model to the end of the list, unless it is there already."""
    models = read_models(file)
    added = SavedModel(name=model, folder=model_folder(model))
    if added not in models:
        write_json(file, [asdict(saved) for saved in [*models, added]])


def write_json(file: Path, content: dict[str, Any] | list[dict[str, Any]]) -> None:
    text = json.dumps(content, ensure_ascii=False, indent=2)
    file.write_text(text + "\n", encoding="utf-8")


def compared_query(verdict: Verdict) -> ComparedQuery:
    return ComparedQuery(
        category=verdict.category,
        query=verdict.comparison.query,
        better=verdict.better,
        rounds=verdict.rounds,
        top=verdict.comparison.top,
    )


def query_result(outcome: Outcome) -> QueryResult:
    return QueryResult(
        category=outcome.category,
        query=outcome.query,
        expected=outcome.expected,
        top=outcome.top,
        missed=outcome.missed,
    )
