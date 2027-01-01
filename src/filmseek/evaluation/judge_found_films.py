"""The judge-found-films test: which of two searches gives the better results?

This module knows the comparisons and what their verdicts add up to. judging.py exchanges files with
the judges.
"""

from dataclasses import dataclass
from datetime import date
from itertools import zip_longest
from math import comb
from pathlib import Path

import psycopg
import yaml
from pydantic import BaseModel, Field, TypeAdapter

from filmseek.evaluation.evaluate import TOP, VARIANTS, FilmTitle, film_title
from filmseek.search.embedder import Embedder

# Relative to the working directory, which is the repo, not to this folder.
FOUND_FILMS_QUERIES_FILE = Path("evaluation/judge-found-films/queries.yaml")
JUDGE_ANSWERS_FILE = Path("evaluation/judge-found-films/judge-answers.yaml")

# The searches that are compared, by their fixed names in VARIANTS. A verdict is about these names,
# so it stays valid when another search becomes the default.
PAIRS = [
    ("keyword", "semantic"),
    ("keyword", "hybrid"),
    ("semantic", "hybrid"),
    ("semantic", "semantic-chunked"),
    ("hybrid", "hybrid-chunked"),
    ("semantic-chunked", "hybrid-chunked"),
]

TIE = "tie"
# A difference this unlikely to be luck counts as a clear one.
SIGNIFICANT = 0.05


class ComparisonQuery(BaseModel):
    """A query for which a judge compares the results of two searches."""

    query: str = Field(min_length=1)
    # Only for checking that the test sets do not overlap. This is not an expected film, so it must
    # never be shown to a judge. Themes have none, because they were not written from a film.
    written_from: FilmTitle | None = None


@dataclass(frozen=True)
class Comparison:
    """The results of two searches for the same query."""

    category: str
    query: str
    first: str
    second: str
    # The top ten of each of the two searches, best first.
    top: dict[str, list[FilmTitle]]

    @property
    def top_ids(self) -> dict[str, list[int]]:
        return {search: [film.id for film in films] for search, films in self.top.items()}

    @property
    def is_identical(self) -> bool:
        ids = self.top_ids
        return ids[self.first] == ids[self.second]


@dataclass(frozen=True)
class RoundAnswer:
    """What a judge said in one round, with "A" or "B" replaced by the search it stood for."""

    # The name of a search, or "tie".
    answer: str
    reason: str


class Judgement(BaseModel):
    """An entry of judge-answers.yaml: how one comparison was judged."""

    query: str
    # The film ids that each of the two searches returned at the time, best first.
    top: dict[str, list[int]] = Field(min_length=2, max_length=2)
    rounds: list[RoundAnswer] = Field(min_length=2, max_length=2)
    judge: str
    judged_on: date

    @property
    def key(self) -> tuple[str, ...]:
        """The query and the two searches: there is one entry for each such combination."""
        return (self.query, *sorted(self.top))


@dataclass(frozen=True)
class Verdict:
    comparison: Comparison
    # The name of the better search, "tie", or None if the comparison is not judged.
    better: str | None
    # Empty if the comparison is not judged, or needed no judge.
    rounds: list[RoundAnswer]

    @property
    def category(self) -> str:
        return self.comparison.category


@dataclass(frozen=True)
class Tally:
    """How often each search of a pair won."""

    first_wins: int
    second_wins: int
    ties: int
    not_judged: int


def read_comparison_queries(file: Path) -> dict[str, list[ComparisonQuery]]:
    """Read the queries of the judge-found-films test, grouped by category."""
    adapter = TypeAdapter(dict[str, list[ComparisonQuery]])
    return adapter.validate_python(yaml.safe_load(file.read_text(encoding="utf-8")))


def read_judgements(file: Path) -> list[Judgement]:
    """Read the recorded answers. There is no file before the first ones are recorded."""
    if not file.exists():
        return []
    adapter = TypeAdapter(list[Judgement])
    return adapter.validate_python(yaml.safe_load(file.read_text(encoding="utf-8")))


def compare_searches(
    connection: psycopg.Connection,
    embedder: Embedder,
    queries: dict[str, list[ComparisonQuery]],
) -> list[Comparison]:
    """Run every query through every compared search, and put the results in pairs."""
    searches = dict.fromkeys(name for pair in PAIRS for name in pair)
    comparisons: list[Comparison] = []
    for category, group in queries.items():
        for test in group:
            top = {
                name: [
                    film_title(result)
                    for result in VARIANTS[name](connection, embedder, test.query, TOP)
                ]
                for name in searches
            }
            comparisons += [
                Comparison(
                    category=category,
                    query=test.query,
                    first=first,
                    second=second,
                    top={first: top[first], second: top[second]},
                )
                for first, second in PAIRS
            ]
    return comparisons


def decide(comparisons: list[Comparison], judgements: list[Judgement]) -> list[Verdict]:
    """Give each comparison its verdict, as far as the recorded answers allow."""
    by_key = {judgement.key: judgement for judgement in judgements}
    verdicts: list[Verdict] = []
    for comparison in comparisons:
        judgement = by_key.get((comparison.query, *sorted(comparison.top)))
        if comparison.is_identical:
            verdicts.append(Verdict(comparison, TIE, []))
        elif judgement is None or judgement.top != comparison.top_ids:
            # Never judged, or judged on results that a search no longer returns.
            verdicts.append(Verdict(comparison, None, []))
        else:
            one, two = judgement.rounds
            # A preference that changes when the lists swap sides is not a preference.
            better = one.answer if one.answer == two.answer else TIE
            verdicts.append(Verdict(comparison, better, judgement.rounds))
    return verdicts


def still_to_judge(verdicts: list[Verdict], queries: int | None = None) -> list[Comparison]:
    """The comparisons without a verdict, if asked only those of the first few queries.

    The queries are then taken in turn from each category, so that a small batch has all kinds.
    """
    waiting = [verdict.comparison for verdict in verdicts if verdict.better is None]
    if queries is None:
        return waiting

    # Per category, its queries in order. A dict without values serves as a set that keeps order.
    by_category: dict[str, dict[str, None]] = {}
    for comparison in waiting:
        by_category.setdefault(comparison.category, {})[comparison.query] = None
    # zip_longest gives the first query of every category, then the second of every category, ...
    # and None for a category that has run out.
    turns = zip_longest(*by_category.values())
    in_turn = [query for turn in turns for query in turn if query is not None]
    chosen = set(in_turn[:queries])
    return [comparison for comparison in waiting if comparison.query in chosen]


def of_pair(verdicts: list[Verdict], first: str, second: str) -> list[Verdict]:
    return [
        verdict
        for verdict in verdicts
        if (verdict.comparison.first, verdict.comparison.second) == (first, second)
    ]


def tally(verdicts: list[Verdict]) -> Tally:
    """Count the verdicts of one pair of searches."""
    return Tally(
        first_wins=sum(verdict.better == verdict.comparison.first for verdict in verdicts),
        second_wins=sum(verdict.better == verdict.comparison.second for verdict in verdicts),
        ties=sum(verdict.better == TIE for verdict in verdicts),
        not_judged=sum(verdict.better is None for verdict in verdicts),
    )


def sign_test(wins: int, losses: int) -> float:
    """How likely a difference at least this large is if both searches are equally good.

    Each win is then a coin toss. This counts the ways in which that many tosses can end at least
    as unevenly, in either direction, and divides by all the ways they can end.
    """
    tosses = wins + losses
    one_side = sum(comb(tosses, k) for k in range(min(wins, losses) + 1))
    # An even score counts its middle twice, which would give more than 1.
    return min(1.0, 2 * one_side / 2**tosses)


def clear_winner(verdicts: list[Verdict]) -> str | None:
    """The better search of a pair, or None if the difference can be luck or judging is not done."""
    counts = tally(verdicts)
    if counts.not_judged or sign_test(counts.first_wins, counts.second_wins) >= SIGNIFICANT:
        return None
    comparison = verdicts[0].comparison
    return comparison.first if counts.first_wins > counts.second_wins else comparison.second


def count_agreements(verdicts: list[Verdict]) -> tuple[int, int]:
    """In how many comparisons both rounds gave the same answer, and how many had two rounds."""
    judged = [verdict.rounds for verdict in verdicts if verdict.rounds]
    return sum(one.answer == two.answer for one, two in judged), len(judged)
