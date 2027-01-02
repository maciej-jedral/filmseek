"""Exchanges files with the judges of the judge-found-films test.

`prepare` writes a packet for each comparison, and `record` reads what the judges answered. The
judges are LLMs in a Claude Code session: evaluation/README.md has the steps.
"""

import json
import random
import re
import shutil
from datetime import date
from pathlib import Path
from typing import Any, Literal

import psycopg
import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

from filmseek.evaluation.judge_found_films import (
    TIE,
    Comparison,
    Judgement,
    RoundAnswer,
    read_judgements,
)
from filmseek.films import Film, find_films

ROUNDS = (1, 2)
JUDGE_ANSWERS_HEADER = """\
# What the judges of the judge-found-films test answered, after "A" and "B" were replaced by the
# searches they stood for. Written by `filmseek judge-found-films record`: do not edit it.
"""


class JudgingError(Exception):
    """The packets cannot be written, or the answers cannot be recorded."""


class PreparedPacket(BaseModel):
    """What the judges are not told about a packet. Both rounds use the same number."""

    number: int
    query: str
    # The film ids of each search, best first.
    top: dict[str, list[int]]
    # For each round, the search that is list A and the one that is list B.
    sides: list[tuple[str, str]]


class JudgeAnswer(BaseModel):
    """One answer, as a judge writes it in a YAML file."""

    # A misspelt field is an error, and a reason of only spaces counts as empty.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    packet: int
    answer: Literal["A", "B", "tie"]
    reason: str = Field(min_length=1)

    @field_validator("reason")
    @classmethod
    def names_no_side(cls, reason: str) -> str:
        if re.search(r"\b[Ll]ists? [AB]\b", reason):
            raise ValueError("the reason must name films, not list A or B")
        return reason


def prepare(
    connection: psycopg.Connection,
    directory: Path,
    comparisons: list[Comparison],
    rng: random.Random,
    discard: bool = False,
) -> None:
    """Replace what is in the directory by packets for these comparisons, for both rounds."""
    if not discard and answer_files(directory) and not recorded_marker(directory).exists():
        raise JudgingError(
            f"{directory}/ holds answers that are not recorded. Record them with "
            "`filmseek judge-found-films record`, or drop them with `prepare --discard`"
        )

    films = find_films(
        connection,
        {film.id for comparison in comparisons for top in comparison.top.values() for film in top},
    )
    # In random order, so that a judge rarely sees the same query or the same list twice in a row.
    shuffled = rng.sample(comparisons, len(comparisons))

    if directory.exists():
        shutil.rmtree(directory)
    for number in ROUNDS:
        round_directory(directory, number).mkdir(parents=True)

    packets: list[PreparedPacket] = []
    for number, comparison in enumerate(shuffled, start=1):
        a, b = rng.sample([comparison.first, comparison.second], 2)
        packet = PreparedPacket(
            number=number,
            query=comparison.query,
            top=comparison.top_ids,
            sides=[(a, b), (b, a)],
        )
        packets.append(packet)
        for round_number, sides in zip(ROUNDS, packet.sides, strict=True):
            file = round_directory(directory, round_number) / f"packet-{number:03}.md"
            file.write_text(packet_text(packet, sides, films), encoding="utf-8")

    text = json.dumps([packet.model_dump() for packet in packets], ensure_ascii=False, indent=2)
    pairs_file(directory).write_text(text + "\n", encoding="utf-8")


def packet_text(packet: PreparedPacket, sides: tuple[str, str], films: dict[int, Film]) -> str:
    """What a judge reads. It must not show which search made which list."""
    lines = [f"# Packet {packet.number}", "", f"Query: {packet.query}", ""]
    for side, search in zip("AB", sides, strict=True):
        lines += [f"## List {side}", ""]
        lines += [
            f"{position}. {label(films[film_id])}"
            for position, film_id in enumerate(packet.top[search], start=1)
        ] or ["(no films)"]
        lines.append("")

    lines += ["## The films", ""]
    # In order of id, because the order of either list would give that list more weight.
    for film_id in sorted({film_id for ids in packet.top.values() for film_id in ids}):
        lines += film_section(films[film_id])
    return "\n".join(lines)


def film_section(film: Film) -> list[str]:
    """Everything that an LLM gets to know about a film, as lines of Markdown."""
    year = film.year or "unknown"
    genres = ", ".join(film.genres) or "unknown"
    return [f"### {label(film)}", "", f"Year: {year}. Genres: {genres}.", "", film.plot, ""]


def label(film: Film) -> str:
    # Several films can share a title, so the id tells which plot belongs to which place.
    return f"{film.title} [{film.id}]"


def record(directory: Path, file: Path, judge: str, judged_on: date) -> int:
    """Add the judges' answers to the file, and return how many comparisons they judged.

    Every prepared packet needs one good answer in both rounds; otherwise nothing is written.
    """
    if not pairs_file(directory).exists():
        raise JudgingError("There are no packets; run `filmseek judge-found-films prepare`")
    adapter = TypeAdapter(list[PreparedPacket])
    packets = adapter.validate_json(pairs_file(directory).read_text(encoding="utf-8"))

    problems: list[str] = []
    numbers = {packet.number for packet in packets}
    rounds = [read_round(round_directory(directory, n), numbers, problems) for n in ROUNDS]
    if problems:
        raise JudgingError("Nothing was recorded:\n" + "\n".join(problems))

    judgements = {judgement.key: judgement for judgement in read_judgements(file)}
    for packet in packets:
        judgement = Judgement(
            query=packet.query,
            top=packet.top,
            rounds=[
                resolve(answers[packet.number], sides)
                for answers, sides in zip(rounds, packet.sides, strict=True)
            ],
            judge=judge,
            judged_on=judged_on,
        )
        # This replaces an outdated judgement of the same comparison.
        judgements[judgement.key] = judgement
    write_judgements(file, list(judgements.values()))
    recorded_marker(directory).touch()
    return len(packets)


def read_round(directory: Path, expected: set[int], problems: list[str]) -> dict[int, JudgeAnswer]:
    """Read the answers of one round by packet number, adding what is wrong to the problems."""
    adapter = TypeAdapter(list[JudgeAnswer])
    answers: dict[int, JudgeAnswer] = {}
    malformed = False
    for file in files_with_answers(directory):
        try:
            content: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
            given = adapter.validate_python(content)
        # A ValueError is a file that is not UTF-8 text. Pydantic's ValidationError is one as well.
        except (yaml.YAMLError, ValueError) as error:
            problems.append(f"{file}: malformed: {explain(error)}")
            malformed = True
            continue
        for answer in given:
            if answer.packet not in expected:
                problems.append(f"{file}: unknown packet {answer.packet}")
            elif answer.packet in answers:
                problems.append(f"{file}: repeated answer to packet {answer.packet}")
            else:
                answers[answer.packet] = answer

    missing = sorted(expected - answers.keys())
    # The answers in a malformed file would all seem to be missing, which hides the real problem.
    if missing and not malformed:
        problems.append(f"{directory}: no answer to packets {', '.join(map(str, missing))}")
    return answers


def explain(error: Exception) -> str:
    if isinstance(error, ValidationError):
        # "0.answer" is the answer field of the first entry.
        return "; ".join(
            f"{'.'.join(map(str, detail['loc']))}: {detail['msg']}" for detail in error.errors()
        )
    return str(error)


def resolve(answer: JudgeAnswer, sides: tuple[str, str]) -> RoundAnswer:
    """Replace "A" or "B" by the search that was on that side."""
    a, b = sides
    searches = {"A": a, "B": b, "tie": TIE}
    return RoundAnswer(searches[answer.answer], answer.reason)


def write_judgements(file: Path, judgements: list[Judgement]) -> None:
    # Sorted, so that a new batch does not move the older entries around in the Git diff.
    # mode="json" makes the dates text. YAML would replace a repeated date object by a reference.
    ordered = sorted(judgements, key=lambda entry: entry.key)
    entries = [entry.model_dump(mode="json") for entry in ordered]
    # default_flow_style=None writes the innermost lists on one line: [1, 2, 3].
    text = yaml.safe_dump(
        entries, allow_unicode=True, default_flow_style=None, sort_keys=False, width=100
    )
    file.write_text(JUDGE_ANSWERS_HEADER + text, encoding="utf-8")


def pairs_file(directory: Path) -> Path:
    return directory / "pairs.json"


def recorded_marker(directory: Path) -> Path:
    """An empty file that says that the answers in the directory have been recorded."""
    return directory / "recorded"


def round_directory(directory: Path, number: int) -> Path:
    return directory / f"round-{number}"


def files_with_answers(round_directory: Path) -> list[Path]:
    """Every file that is not a packet, so that an answer under an odd name is not overlooked."""
    return sorted(file for file in round_directory.glob("*") if not file.match("packet-*.md"))


def answer_files(directory: Path) -> list[Path]:
    return [file for n in ROUNDS for file in files_with_answers(round_directory(directory, n))]
