"""Measures Claude models as re-rankers: they reorder the first 100 films of a search.

`prepare` writes the films of each query to files, and `record` checks and saves what the models
answered. The models are subagents in a Claude Code session: evaluation/README.md has the steps.
"""

import json
import random
import shutil
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path, PurePosixPath
from statistics import mean, median
from typing import Any

import psycopg
import yaml
from pydantic import BaseModel, ConfigDict, Field

from filmseek.evaluation.evaluate import (
    TOP,
    FilmTitle,
    Score,
    TestQuery,
    average,
    by_category,
    film_title,
    precision,
    recall,
    score,
)
from filmseek.evaluation.judging import explain, film_section
from filmseek.evaluation.results import write_json
from filmseek.evaluation.searches import Search
from filmseek.films import Film, count_films, find_films

# The ids of the models that re-rank, in the order in which the page shows them.
RERANKERS = ("claude-haiku-5-5", "claude-sonnet-5-6", "claude-opus-5-6")
# Set in .claude/agents/reranker.md, so that the session's own setting does not decide it.
EFFORT = "medium"
# How many films of the search a model gets.
CANDIDATES = 100
# The most characters in a file with films, so that an agent can read it in one go.
FILE_CHARACTERS = 50_000

INSTRUCTIONS_FILE = Path("evaluation/find-expected-films/rerank-instructions.md")
# The folder with the results, next to the folders of the embedding models.
RERANKED_FOLDER = "reranked"


class RerankError(Exception):
    """The films cannot be prepared, or the answers cannot be recorded."""


class PreparedQuery(BaseModel):
    category: str
    query: str
    # In the order of the search, best first. No agent is told about it.
    films: list[FilmTitle]


class Prepared(BaseModel):
    """The content of prepared.json: what the search found on the day of the experiment."""

    prepared_on: date
    search: str
    # How many films are in the database.
    films: int
    queries: list[PreparedQuery]


class RerankAnswer(BaseModel):
    """One answer, as an agent writes it in a YAML file."""

    # A misspelt field is an error, and a reason of only spaces counts as empty.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    films: list[int]
    reason: str = Field(min_length=1)


class Block(BaseModel):
    """A part of a message in a transcript, such as the call of a tool or its result."""

    type: str
    id: str | None = None
    name: str | None = None
    input: dict[str, Any] = {}
    tool_use_id: str | None = None
    is_error: bool | None = None


class Message(BaseModel):
    model: str | None = None
    content: str | list[Block]

    @property
    def blocks(self) -> list[Block]:
        return [] if isinstance(self.content, str) else self.content


class Step(BaseModel):
    """A line of a transcript of Claude Code. Only the fields that are used are listed."""

    type: str
    timestamp: datetime
    message: Message
    effort: str | None = None
    # True for a message that Claude Code itself added.
    isMeta: bool = False
    # What a tool returned, in a form that differs for each tool.
    toolUseResult: Any = None


@dataclass(frozen=True)
class RunTime:
    """How long a run took until its first answer, and how much of that went to opening files."""

    total: float
    # Until the last file was open. The rest is thinking and answering.
    opening: float


@dataclass(frozen=True)
class Run:
    """A valid answer of one model to one query, and how long it took."""

    answer: RerankAnswer
    time: RunTime


@dataclass(frozen=True)
class RankingSummary:
    """The averages over some queries."""

    score: Score
    precision: float


@dataclass(frozen=True)
class RerankedQuery:
    category: str
    query: str
    expected: list[FilmTitle]
    # The model's ten films, best first.
    top: list[FilmTitle]
    missed: list[FilmTitle]
    # Why the first film fits best.
    reason: str
    seconds: float
    # The part of the seconds that went to opening the files.
    opening_seconds: float
    # The ids of the films that the model got, in the order of the search.
    search_top: list[int]


@dataclass(frozen=True)
class RerankedResults:
    """The content of the file of one model."""

    reranker: str
    effort: str
    # The day on which the search ran, so its scores below are of the same day.
    date: str
    films: int
    # The search whose films were re-ranked.
    search: str
    # Overall and for each category, with re-ranking and without.
    summaries: dict[str, RankingSummary]
    search_summaries: dict[str, RankingSummary]
    # Medians, so the two parts need not add up to the whole. The search's own time comes from its
    # saved results.
    rerank_seconds: float
    opening_seconds: float
    answering_seconds: float
    search_ms: float
    queries: list[RerankedQuery]


@dataclass(frozen=True)
class Recording:
    results: list[RerankedResults]
    # The share of the expected films that the models could choose at all.
    candidate_recall: float
    files: list[Path]


@dataclass(frozen=True)
class Ranking:
    """A list of films for one query, with what it is measured by."""

    category: str
    found: list[int]
    expected: set[int]


def prepare(
    connection: psycopg.Connection,
    directory: Path,
    queries: dict[str, list[TestQuery]],
    search: Search,
    today: date,
    rng: random.Random,
    discard: bool = False,
) -> Prepared:
    """Replace what is in the directory by the films that the search finds for each query."""
    if not discard and has_answers(directory) and not recorded_marker(directory).exists():
        raise RerankError(
            f"{directory}/ holds answers that are not recorded. Record them with "
            "`filmseek rerank record`, or drop them with `prepare --discard`"
        )

    # All searches run before anything is removed, because one can fail.
    prepared = Prepared(
        prepared_on=today,
        search=search.name,
        films=count_films(connection),
        queries=[
            PreparedQuery(
                category=category,
                query=test.query,
                films=[film_title(film) for film in search.run(connection, test.query, CANDIDATES)],
            )
            for category, group in queries.items()
            for test in group
        ],
    )

    if directory.exists():
        shutil.rmtree(directory)
    for model in RERANKERS:
        answer_file(directory, model, 1).parent.mkdir(parents=True)
        transcript_file(directory, model, 1).parent.mkdir(parents=True)
    for number, query in enumerate(prepared.queries, start=1):
        films = find_films(connection, {film.id for film in query.films})
        # Sorted first, so that the order depends on nothing but chance. All models get the same
        # files, so they see the same order.
        shuffled = rng.sample([films[film_id] for film_id in sorted(films)], len(films))
        folder = directory / query_name(number)
        folder.mkdir()
        for part, text in enumerate(film_files(query.query, shuffled), start=1):
            (folder / f"films-{part}.md").write_text(text, encoding="utf-8")
    prepared_file(directory).write_text(prepared.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return prepared


def film_files(query: str, films: list[Film]) -> list[str]:
    """The texts of the files of one query. Each starts with the query and holds whole films."""
    header = f"Query: {query}\n\n## Films\n\n"
    texts: list[str] = []
    text = header
    for film in films:
        section = "\n".join(film_section(film)) + "\n"
        # A film that is too long for any file gets one of its own.
        if text != header and len(text) + len(section) > FILE_CHARACTERS:
            texts.append(text)
            text = header
        text += section
    return [*texts, text]


def record(
    directory: Path,
    queries: dict[str, list[TestQuery]],
    results: Path,
    search_file: Path,
) -> Recording:
    """Save one file for each model, given the saved results of the search for its time.

    Every model needs a valid answer and transcript for every query; otherwise nothing is written.
    """
    if not prepared_file(directory).exists():
        raise RerankError("There are no films to re-rank; run `filmseek rerank prepare`")
    prepared = Prepared.model_validate_json(prepared_file(directory).read_text(encoding="utf-8"))
    tests = [test for group in queries.values() for test in group]
    if [query.query for query in prepared.queries] != [test.query for test in tests]:
        raise RerankError("The test queries are not the ones that were prepared")
    if not search_file.exists():
        raise RerankError(f"{search_file} is missing; run `filmseek evaluate --save`")
    search_ms = json.loads(search_file.read_text(encoding="utf-8"))["summaries"]["overall"][
        "total_ms"
    ]

    problems: list[str] = []
    runs = {model: read_runs(directory, model, prepared, problems) for model in RERANKERS}
    if problems:
        raise RerankError("Nothing was recorded:\n" + "\n".join(problems))

    search_summaries = summarise_rankings(
        [
            Ranking(query.category, [film.id for film in query.films][:TOP], set(test.films))
            for query, test in zip(prepared.queries, tests, strict=True)
        ]
    )
    saved = [
        RerankedResults(
            reranker=model,
            effort=EFFORT,
            date=prepared.prepared_on.isoformat(),
            films=prepared.films,
            search=prepared.search,
            summaries=summarise_rankings(
                [
                    Ranking(query.category, run.answer.films, set(test.films))
                    for query, test, run in zip(prepared.queries, tests, runs[model], strict=True)
                ]
            ),
            search_summaries=search_summaries,
            rerank_seconds=median(run.time.total for run in runs[model]),
            opening_seconds=median(run.time.opening for run in runs[model]),
            answering_seconds=median(run.time.total - run.time.opening for run in runs[model]),
            search_ms=search_ms,
            queries=[
                reranked_query(query, test, run)
                for query, test, run in zip(prepared.queries, tests, runs[model], strict=True)
            ],
        )
        for model in RERANKERS
    ]

    files = [results / RERANKED_FOLDER / f"{result.reranker}.json" for result in saved]
    for file, result in zip(files, saved, strict=True):
        write_json(file, asdict(result))
    # Last, so that the list never names a file that is not there. A static page cannot list files.
    index = results / RERANKED_FOLDER / "index.json"
    index.write_text(json.dumps(RERANKERS, indent=2) + "\n", encoding="utf-8")
    recorded_marker(directory).touch()
    return Recording(
        results=saved,
        candidate_recall=mean(
            recall([film.id for film in query.films], set(test.films))
            for query, test in zip(prepared.queries, tests, strict=True)
        ),
        files=[*files, index],
    )


def reranked_query(query: PreparedQuery, test: TestQuery, run: Run) -> RerankedQuery:
    films = {film.id: film for film in query.films}
    expected = [FilmTitle(id, title) for id, title in test.films.items()]
    return RerankedQuery(
        category=query.category,
        query=query.query,
        expected=expected,
        top=[films[film_id] for film_id in run.answer.films],
        missed=[film for film in expected if film.id not in run.answer.films],
        reason=run.answer.reason,
        seconds=run.time.total,
        opening_seconds=run.time.opening,
        search_top=[film.id for film in query.films],
    )


def summarise_rankings(rankings: list[Ranking]) -> dict[str, RankingSummary]:
    return {
        label: RankingSummary(
            score=average([score(ranking.found, ranking.expected) for ranking in group]),
            precision=mean(precision(ranking.found, ranking.expected) for ranking in group),
        )
        for label, group in by_category(rankings).items()
    }


def read_runs(directory: Path, model: str, prepared: Prepared, problems: list[str]) -> list[Run]:
    """Read the answers of one model with their transcripts, adding what is wrong to the problems.

    The runs are complete only if there are no problems.
    """
    runs: list[Run] = []
    without_answer: list[str] = []
    without_transcript: list[str] = []
    for number, query in enumerate(prepared.queries, start=1):
        answers = answer_file(directory, model, number)
        transcript = transcript_file(directory, model, number)
        answer = time = None
        if answers.exists():
            try:
                answer = read_answer(answers, {film.id for film in query.films})
            except RerankError as error:
                problems.append(f"{answers}: {error}")
        else:
            without_answer.append(query_name(number))
        if transcript.exists():
            try:
                time = check_transcript(transcript, directory, model, number)
            except RerankError as error:
                problems.append(f"{transcript}: {error}")
        else:
            without_transcript.append(query_name(number))
        if answer is not None and time is not None:
            runs.append(Run(answer, time))

    if without_answer:
        problems.append(f"{model}: no answer to {', '.join(without_answer)}")
    if without_transcript:
        problems.append(f"{model}: no transcript of {', '.join(without_transcript)}")
    return runs


def read_answer(file: Path, candidates: set[int]) -> RerankAnswer:
    try:
        content: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
        answer = RerankAnswer.model_validate(content)
    # A ValueError is a file that is not UTF-8 text. Pydantic's ValidationError is one as well.
    except (yaml.YAMLError, ValueError) as error:
        raise RerankError(f"malformed: {explain(error)}") from error

    wrong: list[str] = []
    if len(answer.films) != TOP:
        wrong.append(f"{len(answer.films)} films instead of {TOP}")
    if len(set(answer.films)) < len(answer.films):
        wrong.append("a film is repeated")
    unknown = [film_id for film_id in answer.films if film_id not in candidates]
    if unknown:
        wrong.append(f"not among the films of this query: {', '.join(map(str, unknown))}")
    if wrong:
        raise RerankError("; ".join(wrong))
    return answer


def check_transcript(file: Path, directory: Path, model: str, number: int) -> RunTime:
    """Return the time until the first answer, or raise an error that says what was wrong."""
    try:
        steps = read_steps(file)
    except ValueError as error:
        raise RerankError(f"malformed: {explain(error)}") from error

    made = [step for step in steps if step.type == "assistant"]
    # The first message that Claude Code did not add is the task. What the owner said to the
    # session can stand before it, but is not of type "user".
    started = next((s.timestamp for s in steps if s.type == "user" and not s.isMeta), None)
    if started is None or not made:
        raise RerankError("malformed: no task, or nothing that the agent did")

    wrong: list[str] = []
    # A message about an error, such as a limit of the plan, has "<synthetic>" as its model.
    if other := {str(step.message.model) for step in made} - {model}:
        wrong.append(f"wrong model: {', '.join(sorted(other))}")
    if other := {str(step.effort) for step in made} - {EFFORT}:
        wrong.append(f"wrong effort: {', '.join(sorted(other))}")

    succeeded = successful_calls(steps)
    unread = {path.name for path in (directory / query_name(number)).glob("films-*.md")}
    # Claude Code saw the folders from outside Docker, so only the end of a path can be compared.
    folder = (directory.name, query_name(number))
    answer_path = answer_file(directory, model, number)
    answer_parts = (directory.name, *answer_path.relative_to(directory).parts)
    answered: datetime | None = None
    written: str | None = None
    # The ids of the calls that opened a file of this run.
    reading: set[str] = set()
    for step in made:
        for call in step.message.blocks:
            if call.type != "tool_use":
                continue
            path = PurePosixPath(str(call.input.get("file_path", "")))
            if call.name == "Write" and ends_with(path, answer_parts):
                answered = answered or step.timestamp
                if call.id in succeeded:
                    written = str(call.input.get("content", ""))
            elif call.name == "Read" and ends_with(path.parent, folder):
                if call.id in succeeded and is_whole_file(succeeded[call.id]):
                    unread.discard(path.name)
                reading.add(str(call.id))
            elif call.name == "Read" and ends_with(path, INSTRUCTIONS_FILE.parts):
                reading.add(str(call.id))
            # The tool with which a subagent gives its last message to the session.
            elif call.name != "SubagentHandback":
                wrong.append(f"did something else: {call.name} {json.dumps(call.input)[:200]}")

    if unread:
        wrong.append(f"did not read the whole of {', '.join(sorted(unread))}")
    if written is None:
        wrong.append("did not write its answer")
    # Only the agent may write its answer. This also finds a transcript of another run.
    elif answer_path.exists() and answer_path.read_bytes() != written.encode():
        wrong.append("wrote another answer than the one in the file")
    if wrong or answered is None:
        raise RerankError("; ".join(wrong))
    # A file is open when its result is there. One that is opened after the answer does not count.
    opened = max(
        (
            step.timestamp
            for step in steps
            if step.timestamp <= answered
            and any(block.tool_use_id in reading for block in step.message.blocks)
        ),
        default=started,
    )
    return RunTime(
        total=(answered - started).total_seconds(), opening=(opened - started).total_seconds()
    )


def read_steps(file: Path) -> list[Step]:
    """Read what was said and done. A transcript also has lines for Claude Code's own use."""
    lines: list[Any] = [
        json.loads(line) for line in file.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    return [
        Step.model_validate(line)
        for line in lines
        if isinstance(line, dict) and line.get("type") in ("user", "assistant")  # pyright: ignore[reportUnknownMemberType]
    ]


def successful_calls(steps: list[Step]) -> dict[str | None, Any]:
    """What each call of a tool returned, by the id of the call, without those that failed."""
    return {
        block.tool_use_id: step.toolUseResult
        for step in steps
        if step.type == "user"
        for block in step.message.blocks
        if block.type == "tool_result" and not block.is_error
    }


def is_whole_file(result: Any) -> bool:
    """Whether the result of Read has every line, and not only a part that the agent asked for."""
    try:
        return result["file"]["numLines"] == result["file"]["totalLines"]
    except (KeyError, TypeError):
        return False


def ends_with(path: PurePosixPath, parts: tuple[str, ...]) -> bool:
    return path.parts[-len(parts) :] == parts


def query_name(number: int) -> str:
    return f"query-{number:02}"


def answer_file(directory: Path, model: str, number: int) -> Path:
    return directory / "answers" / model / f"{query_name(number)}.yaml"


def transcript_file(directory: Path, model: str, number: int) -> Path:
    return directory / "transcripts" / model / f"{query_name(number)}.jsonl"


def prepared_file(directory: Path) -> Path:
    return directory / "prepared.json"


def recorded_marker(directory: Path) -> Path:
    """An empty file that says that the answers in the directory have been recorded."""
    return directory / "recorded"


def has_answers(directory: Path) -> bool:
    return any(path.is_file() for path in (directory / "answers").rglob("*"))
