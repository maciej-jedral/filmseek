"""Keeps the results of `filmseek evaluate` in the repo, as JSON files."""

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from filmseek.evaluate import FilmTitle, Outcome, Summary, by_category, summarise
from filmseek.pick_better_results import (
    PAIRS,
    RoundAnswer,
    Tally,
    Verdict,
    clear_winner,
    count_agreements,
    of_pair,
    tally,
)

RESULTS_DIRECTORY = Path("evaluation/find-expected-films/results")
BETTER_RESULTS_FILE = Path("evaluation/pick-better-results/results.json")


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
class PairResult:
    """How two searches compare."""

    first: str
    second: str
    # The better search, or null if there is no clear winner.
    clear_winner: str | None
    # Overall and for each category.
    tallies: dict[str, Tally]


@dataclass(frozen=True)
class QueryVerdict:
    first: str
    second: str
    # The better search, "tie", or null if the comparison is not judged.
    better: str | None
    rounds: list[RoundAnswer]


@dataclass(frozen=True)
class ComparedQuery:
    category: str
    query: str
    # The top ten of each search.
    top: dict[str, list[FilmTitle]]
    verdicts: list[QueryVerdict]


@dataclass(frozen=True)
class SavedComparisons:
    """The content of the file of the pick-better-results test."""

    saved_at: str
    films: int
    embedding_model: str
    # In how many of the comparisons that judges saw, both rounds gave the same answer.
    rounds_agree: int
    judged_in_two_rounds: int
    pairs: list[PairResult]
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
    file: Path,
    saved_at: datetime,
    films: int,
    embedding_model: str,
    verdicts: list[Verdict],
) -> None:
    """Write the results of the pick-better-results test, over any older ones."""
    rounds_agree, judged_in_two_rounds = count_agreements(verdicts)
    by_query: dict[str, list[Verdict]] = {}
    for verdict in verdicts:
        by_query.setdefault(verdict.comparison.query, []).append(verdict)
    results = SavedComparisons(
        saved_at=saved_at.isoformat(timespec="seconds"),
        films=films,
        embedding_model=embedding_model,
        rounds_agree=rounds_agree,
        judged_in_two_rounds=judged_in_two_rounds,
        pairs=[pair_result(of_pair(verdicts, *pair), *pair) for pair in PAIRS],
        queries=[compared_query(group) for group in by_query.values()],
    )
    file.parent.mkdir(parents=True, exist_ok=True)
    write_json(file, results)


def write_json(file: Path, results: SavedResults | SavedComparisons) -> None:
    # asdict turns the nested dataclasses into dicts, which is what the json module can write.
    text = json.dumps(asdict(results), ensure_ascii=False, indent=2)
    file.write_text(text + "\n", encoding="utf-8")


def pair_result(verdicts: list[Verdict], first: str, second: str) -> PairResult:
    return PairResult(
        first=first,
        second=second,
        clear_winner=clear_winner(verdicts),
        tallies={label: tally(group) for label, group in by_category(verdicts).items()},
    )


def compared_query(verdicts: list[Verdict]) -> ComparedQuery:
    """Bring together the verdicts of one query, whose searches are each in several pairs."""
    top: dict[str, list[FilmTitle]] = {}
    for verdict in verdicts:
        top |= verdict.comparison.top
    return ComparedQuery(
        category=verdicts[0].category,
        query=verdicts[0].comparison.query,
        top=top,
        verdicts=[
            QueryVerdict(
                first=verdict.comparison.first,
                second=verdict.comparison.second,
                better=verdict.better,
                rounds=verdict.rounds,
            )
            for verdict in verdicts
        ],
    )


def query_result(outcome: Outcome) -> QueryResult:
    return QueryResult(
        category=outcome.category,
        query=outcome.query,
        top=outcome.top,
        missed=outcome.missed,
    )
