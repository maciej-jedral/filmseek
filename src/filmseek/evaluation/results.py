"""Keeps the results of `filmseek evaluate` in the repo, as JSON files.

Each embedding model has its own folder. Keyword search and the comparisons across models do not
belong to one model, so they are outside these folders.
"""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from filmseek.evaluation.evaluate import FilmTitle, Outcome, Summary, by_category, summarise
from filmseek.evaluation.judge_found_films import (
    RoundAnswer,
    Tally,
    Verdict,
    clear_winner,
    count_agreements,
    of_pair,
    tally,
)
from filmseek.evaluation.searches import MeasuredModel, Pair, Search, model_folder

# Relative to the working directory, which is the repo, not to this folder.
EXPECTED_FILMS_RESULTS = Path("evaluation/find-expected-films/results")
FOUND_FILMS_RESULTS = Path("evaluation/judge-found-films/results")
# Lists the models and what is saved for each, because a static page cannot list folders.
MODELS_FILE = Path("evaluation/models.json")
# The folder of the comparisons between two models, next to the folders of the models.
ACROSS_MODELS_FOLDER = "across-models"


@dataclass(frozen=True)
class SavedModel:
    """An entry of models.json."""

    name: str
    # The folder with this model's files, inside the results folder of each test.
    folder: str
    # The names of its files there, without .json. Those of pairs are "first-vs-second".
    searches: list[str]
    pairs: list[tuple[str, str]]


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
    # A file has only one of these two: the second for a pair that compares two models.
    embedding_model: str
    embedding_models: list[str]
    # The better search, or null if there is no clear winner.
    clear_winner: str | None
    # Overall and for each category.
    tallies: dict[str, Tally]
    # In how many of the comparisons that judges saw, both rounds gave the same answer.
    rounds_agree: int
    judged_in_two_rounds: int
    queries: list[ComparedQuery]


def save_results(
    directory: Path,
    saved_at: datetime,
    films: int,
    searches: Sequence[Search],
    outcomes: dict[str, list[Outcome]],
) -> list[Path]:
    """Write one file for each search, given the outcomes by its name, over any older one.

    They go in the folder of its model, except the file of keyword search, which uses none.
    """
    files: list[Path] = []
    for search in searches:
        group = outcomes[search.name]
        results = SavedResults(
            search=search.name,
            saved_at=saved_at.isoformat(timespec="seconds"),
            films=films,
            embedding_model=search.model,
            summaries={label: summarise(part) for label, part in by_category(group).items()},
            queries=[query_result(outcome) for outcome in group],
        )
        folder = directory if search.model is None else directory / model_folder(search.model)
        file = folder / f"{search.kind}.json"
        # asdict turns the nested dataclasses into dicts, which the json module can write.
        write_json(file, asdict(results))
        files.append(file)
    return files


def save_comparisons(
    directory: Path,
    saved_at: datetime,
    films: int,
    pairs: Sequence[Pair],
    verdicts: list[Verdict],
) -> list[Path]:
    """Write one file for each pair of searches, over any older one.

    They go in the folder of the pair's model, or in "across-models" if it has two.
    """
    files: list[Path] = []
    for pair in pairs:
        first, second = pair.first, pair.second
        group = of_pair(verdicts, first.name, second.name)
        rounds_agree, judged_in_two_rounds = count_agreements(group)
        results = SavedComparisons(
            first=first.name,
            second=second.name,
            saved_at=saved_at.isoformat(timespec="seconds"),
            films=films,
            embedding_model=pair.models[0],
            embedding_models=pair.models,
            clear_winner=clear_winner(group),
            tallies={label: tally(part) for label, part in by_category(group).items()},
            rounds_agree=rounds_agree,
            judged_in_two_rounds=judged_in_two_rounds,
            queries=[compared_query(verdict) for verdict in group],
        )
        content = asdict(results)
        if len(pair.models) > 1:
            del content["embedding_model"]
            file = directory / ACROSS_MODELS_FOLDER / f"{first.kind}.json"
        else:
            del content["embedding_models"]
            file = directory / model_folder(pair.models[0]) / f"{first.kind}-vs-{second.kind}.json"
        write_json(file, content)
        files.append(file)
    return files


def save_models(file: Path, models: Sequence[MeasuredModel]) -> None:
    """Write the list of models, over any older one."""
    saved = [
        SavedModel(model.name, model_folder(model.name), list(model.kinds), list(model.pairs))
        for model in models
    ]
    write_json(file, [asdict(model) for model in saved])


def write_json(file: Path, content: dict[str, Any] | list[dict[str, Any]]) -> None:
    text = json.dumps(content, ensure_ascii=False, indent=2)
    file.parent.mkdir(parents=True, exist_ok=True)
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
