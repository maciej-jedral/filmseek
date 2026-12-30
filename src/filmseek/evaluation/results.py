"""Keeps the results of `filmseek evaluate` in the repo, as JSON files."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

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


@dataclass(frozen=True)
class QueryResult:
    category: str
    query: str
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
    # The model the project uses. Keyword search does not need it.
    embedding_model: str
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
        file = directory / f"{search}.json"
        write_json(file, results)
        files.append(file)
    return files


def save_comparisons(
    directory: Path,
    saved_at: datetime,
    films: int,
    embedding_model: str,
    verdicts: list[Verdict],
) -> list[Path]:
    """Write one file for each pair of searches, over any older one."""
    directory.mkdir(parents=True, exist_ok=True)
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
        file = directory / f"{first}-vs-{second}.json"
        write_json(file, results)
        files.append(file)
    return files


def write_json(file: Path, results: SavedResults | SavedComparisons) -> None:
    # asdict turns the nested dataclasses into dicts, which is what the json module can write.
    text = json.dumps(asdict(results), ensure_ascii=False, indent=2)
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
        top=outcome.top,
        missed=outcome.missed,
    )
