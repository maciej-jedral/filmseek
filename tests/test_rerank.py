import json
import random
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml

from filmseek import cli
from filmseek.evaluation.evaluate import TestQuery
from filmseek.evaluation.rerank import (
    FILE_CHARACTERS,
    INSTRUCTIONS_FILE,
    RERANKERS,
    RerankError,
    film_files,
    prepare,
    record,
)
from filmseek.evaluation.searches import Search
from filmseek.search.embed import embed_films
from filmseek.settings import Settings
from tests.fake_embedder import FakeEmbedder
from tests.sample_films import SAMPLE_FILMS

TODAY = date(2027, 1, 2)
QUERIES = {
    "exact": [TestQuery(query="policeman", films={4: "Copper (1978)", 5: "Dust (1932)"})],
    "plot": [TestQuery(query="winter", films={8: "Snowed In (2003)"})],
}
# The ten films of every made-up answer. Both expected films of "policeman" are among them, in
# second and tenth place, and the one of "winter" is not.
CHOSEN = [1, 4, 2, 3, 6, 7, 9, 10, 11, 5]
OPUS = "claude-opus-5-6"

# Where Claude Code sees the project, which is another place than in Docker.
OUTSIDE = "/home/someone/filmseek"
START = datetime(2027, 1, 2, 12, 0, tzinfo=UTC)

type Lines = list[dict[str, Any]]


@pytest.fixture
def search(sample_films: psycopg.Connection, embedder: FakeEmbedder) -> Search:
    list(embed_films(sample_films, embedder))
    return Search("hybrid", embedder)


@pytest.fixture
def directory(sample_films: psycopg.Connection, search: Search, tmp_path: Path) -> Path:
    """The folder with the prepared films."""
    directory = tmp_path / "data/rerank"
    prepare(sample_films, directory, QUERIES, search, TODAY, random.Random(1))
    return directory


@pytest.fixture
def search_file(tmp_path: Path) -> Path:
    """The saved results of hybrid search, of which only the time is used."""
    file = tmp_path / "hybrid.json"
    file.write_text('{"summaries": {"overall": {"total_ms": 500.0}}}', encoding="utf-8")
    return file


def call(
    seconds: float, name: str, arguments: dict[str, Any], result: Any = None, failed: bool = False
) -> Lines:
    """The call of a tool and its result, which a transcript has on two lines."""
    id = f"toolu_{name}_{seconds}"
    return [
        {
            "type": "assistant",
            "timestamp": (START + timedelta(seconds=seconds)).isoformat(),
            "effort": "medium",
            "message": {
                "model": OPUS,
                "content": [{"type": "tool_use", "id": id, "name": name, "input": arguments}],
            },
        },
        {
            "type": "user",
            # A result can come late, for example after a check of the permission.
            "timestamp": (START + timedelta(seconds=seconds + 0.5)).isoformat(),
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": id, "is_error": failed}]
            },
            "toolUseResult": result,
        },
    ]


def read(seconds: float, path: str, lines: int = 90, failed: bool = False) -> Lines:
    result = {"type": "text", "file": {"numLines": lines, "totalLines": 90}}
    return call(seconds, "Read", {"file_path": f"{OUTSIDE}/{path}"}, result, failed)


def write(seconds: float, path: str, content: str) -> Lines:
    return call(seconds, "Write", {"file_path": f"{OUTSIDE}/{path}", "content": content})


def transcript(number: int, answer: str) -> Lines:
    """What a good run looks like: it takes 20 seconds for the first query and 40 for the second."""
    return [
        # What the owner said to the session, long before.
        {"type": "attachment", "timestamp": "2027-01-02T08:00:00Z", "attachment": {"type": "x"}},
        {"type": "user", "timestamp": START.isoformat(), "message": {"content": "Your task"}},
        {
            "type": "user",
            "isMeta": True,
            "timestamp": START.isoformat(),
            "message": {"content": "A reminder"},
        },
        {"type": "api-request", "timestamp": START.isoformat()},
        *read(1, INSTRUCTIONS_FILE.as_posix()),
        *read(2, f"data/rerank/query-0{number}/films-1.md"),
        *write(number * 20, f"data/rerank/answers/{OPUS}/query-0{number}.yaml", answer),
        *call(number * 20 + 9, "SubagentHandback", {"message": "Done"}),
    ]


def as_model(lines: Lines, model: str) -> str:
    return "\n".join(json.dumps(line) for line in lines).replace(OPUS, model) + "\n"


def save_run(
    directory: Path, model: str, number: int, answer: str, lines: Lines | None = None
) -> None:
    name = f"{model}/query-0{number}"
    (directory / f"answers/{name}.yaml").write_text(answer, encoding="utf-8")
    text = as_model(transcript(number, answer) if lines is None else lines, model)
    (directory / f"transcripts/{name}.jsonl").write_text(text, encoding="utf-8")


def answer(films: Any = CHOSEN, **fields: Any) -> str:
    return yaml.safe_dump({"films": films, "reason": "Söze: it fits."} | fields, allow_unicode=True)


@pytest.fixture
def answered(directory: Path) -> Path:
    """The folder with a good answer and transcript of each run."""
    for model in RERANKERS:
        for number in (1, 2):
            save_run(directory, model, number, answer())
    return directory


def prepared_films(directory: Path, number: int) -> list[int]:
    """The films of a query in the order in which an agent reads them."""
    texts = [
        file.read_text(encoding="utf-8")
        for file in sorted((directory / f"query-0{number}").glob("*"))
    ]
    return [int(id) for id in re.findall(r"^### .* \[(\d+)]$", "".join(texts), re.MULTILINE)]


def test_every_query_gets_a_folder_with_its_films_in_random_order(directory: Path) -> None:
    prepared = json.loads((directory / "prepared.json").read_text(encoding="utf-8"))
    assert (prepared["prepared_on"], prepared["search"]) == ("2027-01-02", "hybrid")
    assert [query["query"] for query in prepared["queries"]] == ["policeman", "winter"]
    for number, query in enumerate(prepared["queries"], start=1):
        by_search = [film["id"] for film in query["films"]]
        shown = prepared_films(directory, number)
        assert sorted(shown) == sorted(by_search) == list(range(1, 21))
        assert shown != by_search
        assert shown != sorted(shown)


def test_the_files_have_whole_plots_but_do_not_tell_which_film_is_expected(directory: Path) -> None:
    files = list((directory / "query-01").iterdir())
    assert [file.name for file in files] == ["films-1.md"]
    text = files[0].read_text(encoding="utf-8")
    assert text.startswith("Query: policeman\n")
    for film in SAMPLE_FILMS:
        assert text.count(film.plot) == 1
    assert "### Copper [4]\n\nYear: 1978. Genres: Crime.\n" in text
    for word in ("expected", "hybrid", "score", "rank"):
        assert word not in text.lower()


def test_films_are_spread_over_files_without_splitting_or_losing_one() -> None:
    lengths = [30_000, 15_000, 10_000, 60_000, 100, 49_000, 2_000]
    films = [
        replace(SAMPLE_FILMS[0], id=id, plot=str(id) * length) for id, length in enumerate(lengths)
    ]

    texts = film_files("a query", films)

    in_files = [[film.id for film in films if film.plot in text] for text in texts]
    assert in_files == [[0, 1], [2], [3], [4, 5], [6]]
    for text, ids in zip(texts, in_files, strict=True):
        assert text.startswith("Query: a query\n")
        # Only a film that is too long by itself makes a file longer.
        assert len(text) <= FILE_CHARACTERS or ids == [3]


def test_answers_that_are_not_recorded_are_kept_unless_discarded(
    sample_films: psycopg.Connection, search: Search, directory: Path
) -> None:
    def again(discard: bool = False) -> None:
        prepare(sample_films, directory, QUERIES, search, TODAY, random.Random(1), discard)

    # Without answers there is nothing to lose.
    again()
    save_run(directory, OPUS, 1, answer())
    with pytest.raises(RerankError, match="not recorded"):
        again()
    assert (directory / f"answers/{OPUS}/query-01.yaml").exists()

    again(discard=True)
    assert not (directory / f"answers/{OPUS}/query-01.yaml").exists()


def test_recorded_answers_may_be_replaced(
    sample_films: psycopg.Connection,
    search: Search,
    answered: Path,
    search_file: Path,
    tmp_path: Path,
) -> None:
    record(answered, QUERIES, tmp_path / "results", search_file)
    prepare(sample_films, answered, QUERIES, search, TODAY, random.Random(1))
    assert not (answered / "recorded").exists()


def test_each_model_gets_a_file_with_its_scores_and_those_of_the_search(
    answered: Path, search_file: Path, tmp_path: Path
) -> None:
    recording = record(answered, QUERIES, tmp_path / "results", search_file)

    folder = tmp_path / "results/reranked"
    assert json.loads((folder / "index.json").read_text("utf-8")) == list(RERANKERS)
    names = [*(f"{model}.json" for model in RERANKERS), "index.json"]
    assert recording.files == [folder / name for name in names]
    assert {file.name for file in folder.iterdir()} == set(names)
    # The invented films are only 20, so the search finds them all.
    assert recording.candidate_recall == 1

    text = (folder / f"{OPUS}.json").read_text("utf-8")
    saved = json.loads(text)
    assert (saved["reranker"], saved["effort"]) == (OPUS, "medium")
    assert (saved["date"], saved["films"], saved["search"]) == ("2027-01-02", 20, "hybrid")
    assert list(saved["summaries"]) == list(saved["search_summaries"])
    assert saved["summaries"] == {
        "overall": {"score": {"recall": 0.5, "reciprocal_rank": 0.25}, "precision": 0.1},
        "exact": {"score": {"recall": 1, "reciprocal_rank": 0.5}, "precision": 0.2},
        "plot": {"score": {"recall": 0, "reciprocal_rank": 0}, "precision": 0},
    }
    # Hybrid search finds "Snowed In" first.
    assert saved["search_summaries"]["plot"] == {
        "score": {"recall": 1, "reciprocal_rank": 1},
        "precision": 0.1,
    }
    assert (saved["rerank_seconds"], saved["search_ms"]) == (30, 500)
    # The last file is open after 2.5 seconds, in both runs.
    assert (saved["opening_seconds"], saved["answering_seconds"]) == (2.5, 27.5)

    policeman, winter = saved["queries"]
    assert (policeman["category"], policeman["query"]) == ("exact", "policeman")
    assert [film["id"] for film in policeman["top"]] == CHOSEN
    assert policeman["top"][1] == {"id": 4, "title": "Copper (1978)"}
    assert (policeman["missed"], policeman["seconds"]) == ([], 20)
    assert policeman["opening_seconds"] == 2.5
    assert policeman["reason"] == "Söze: it fits."
    assert winter["expected"] == winter["missed"] == [{"id": 8, "title": "Snowed In (2003)"}]
    assert winter["search_top"][0] == 8
    assert sorted(winter["search_top"]) == list(range(1, 21))
    assert not any(film.plot in text for film in SAMPLE_FILMS)


def refused(directory: Path, search_file: Path, tmp_path: Path) -> str:
    """Record, which must fail without writing anything, and return the message."""
    with pytest.raises(RerankError) as caught:
        record(directory, QUERIES, tmp_path / "results", search_file)
    assert not (tmp_path / "results").exists()
    assert not (directory / "recorded").exists()
    return str(caught.value)


@pytest.mark.parametrize(
    ("bad", "problem"),
    [
        (answer(CHOSEN[:9]), "9 films instead of 10"),
        (answer([*CHOSEN, 12]), "11 films instead of 10"),
        (answer([*CHOSEN[:9], 1]), "a film is repeated"),
        (answer([*CHOSEN[:9], 99]), "not among the films of this query: 99"),
        (answer(["Copper", *CHOSEN[1:]]), "malformed: films.0"),
        (answer(reason=" "), "malformed: reason"),
        (answer(extra=1), "malformed: extra"),
        ("films: [1, 2", "malformed"),
        ("", "malformed"),
    ],
)
def test_a_bad_answer_is_refused(
    answered: Path, search_file: Path, tmp_path: Path, bad: str, problem: str
) -> None:
    save_run(answered, OPUS, 2, bad)
    message = refused(answered, search_file, tmp_path)
    assert f"{OPUS}/query-02.yaml: {problem}" in message


def test_all_problems_are_named_at_once(answered: Path, search_file: Path, tmp_path: Path) -> None:
    (answered / f"answers/{OPUS}/query-01.yaml").unlink()
    (answered / f"answers/{OPUS}/query-02.yaml").unlink()
    (answered / "transcripts/claude-haiku-5-5/query-02.jsonl").unlink()
    save_run(answered, "claude-sonnet-5-6", 1, answer(CHOSEN[:9]))

    message = refused(answered, search_file, tmp_path)

    assert f"{OPUS}: no answer to query-01, query-02" in message
    assert "claude-haiku-5-5: no transcript of query-02" in message
    assert "claude-sonnet-5-6/query-01.yaml: 9 films" in message


FILMS = "data/rerank/query-01/films-1.md"
ANSWER = f"data/rerank/answers/{OPUS}/query-01.yaml"


def with_model(lines: Lines) -> Lines:
    lines[-2]["message"]["model"] = "<synthetic>"
    return lines


def with_effort(lines: Lines) -> Lines:
    lines[-2]["effort"] = "high"
    return lines


def without_films(lines: Lines) -> Lines:
    return [*lines[:6], *lines[8:]]


def adding(more: Lines) -> Callable[[Lines], Lines]:
    return lambda lines: lines + more


def with_other_films(more: Lines) -> Callable[[Lines], Lines]:
    """Replace the reading of the films."""
    return lambda lines: without_films(lines) + more


def first(number: int) -> Callable[[Lines], Lines]:
    return lambda lines: lines[:number]


def not_a_transcript(lines: Lines) -> Lines:
    return [{"type": "user"}]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (with_model, "wrong model: <synthetic>"),
        (with_effort, "wrong effort: high"),
        (without_films, "did not read the whole of films-1.md"),
        (with_other_films(read(3, FILMS, failed=True)), "did not read the whole of films-1.md"),
        (with_other_films(read(3, FILMS, lines=50)), "did not read the whole of films-1.md"),
        (
            adding(read(3, "data/rerank/query-02/films-1.md")),
            "did something else: Read .*query-02",
        ),
        (
            adding(read(3, "data/rerank/prepared.json")),
            "did something else: Read .*prepared.json",
        ),
        (adding(write(3, "notes.md", "Notes")), "did something else: Write .*notes.md"),
        (adding(call(3, "Bash", {"command": "ls"})), "did something else: Bash .*ls"),
        (first(8), "did not write its answer"),
        (adding(write(50, ANSWER, "another")), "wrote another answer than the one in the file"),
        (first(4), "malformed: no task, or nothing"),
        (not_a_transcript, "malformed: timestamp"),
    ],
)
def test_a_run_that_did_not_follow_the_rules_is_refused(
    answered: Path,
    search_file: Path,
    tmp_path: Path,
    change: Callable[[Lines], Lines],
    problem: str,
) -> None:
    save_run(answered, OPUS, 1, answer(), change(transcript(1, answer())))
    message = refused(answered, search_file, tmp_path)
    assert re.search(f"{OPUS}/query-01.jsonl: {problem}", message), message


def test_a_transcript_that_is_not_json_is_refused(
    answered: Path, search_file: Path, tmp_path: Path
) -> None:
    (answered / f"transcripts/{OPUS}/query-01.jsonl").write_text("{", encoding="utf-8")
    assert "query-01.jsonl: malformed" in refused(answered, search_file, tmp_path)


def test_the_time_ends_at_the_first_answer_also_when_its_form_is_corrected(
    answered: Path, search_file: Path, tmp_path: Path
) -> None:
    lines = transcript(1, "films: [1, 4")
    lines += [
        {"type": "user", "timestamp": START.isoformat(), "message": {"content": "Correct it"}},
        *read(490, FILMS),
        *write(500, ANSWER, answer()),
    ]
    save_run(answered, OPUS, 1, answer(), lines)

    recording = record(answered, QUERIES, tmp_path / "results", search_file)

    policeman = recording.results[-1].queries[0]
    assert (policeman.seconds, policeman.opening_seconds) == (20, 2.5)


def test_recording_needs_prepared_films_and_the_time_of_the_search(
    answered: Path, search_file: Path, tmp_path: Path
) -> None:
    with pytest.raises(RerankError, match="no films to re-rank"):
        record(tmp_path / "empty", QUERIES, tmp_path / "results", search_file)
    other = {"plot": QUERIES["plot"]}
    with pytest.raises(RerankError, match="not the ones that were prepared"):
        record(answered, other, tmp_path / "results", search_file)
    search_file.unlink()
    assert "evaluate --save" in refused(answered, search_file, tmp_path)


def test_the_commands_work_together(
    sample_films: psycopg.Connection,
    search: Search,
    database_url: str,
    search_file: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = Settings(database_url=database_url, data_directory=tmp_path / "data")
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "embedder_for", lambda model: search.embedder)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    queries = {
        category: [test.model_dump() for test in group] for category, group in QUERIES.items()
    }
    (tmp_path / "queries.yaml").write_text(yaml.safe_dump(queries), encoding="utf-8")
    monkeypatch.setattr(cli, "EXPECTED_FILMS_QUERIES_FILE", tmp_path / "queries.yaml")
    monkeypatch.setattr(cli, "EXPECTED_FILMS_RESULTS", tmp_path / "results")
    (tmp_path / "results/voyage-4-large").mkdir(parents=True)
    search_file.rename(tmp_path / "results/voyage-4-large/hybrid.json")

    def run(*arguments: str) -> str:
        monkeypatch.setattr("sys.argv", ["filmseek", "rerank", *arguments])
        cli.main()
        return capsys.readouterr().out

    assert "Wrote the films of 2 queries" in run("prepare")
    with pytest.raises(SystemExit, match="no answer to query-01, query-02"):
        run("record")
    for model in RERANKERS:
        for number in (1, 2):
            save_run(tmp_path / "data/rerank", model, number, answer())
    with pytest.raises(SystemExit, match="not recorded"):
        run("prepare")

    report = run("record")

    assert re.search(rf"overall +recall@10.*\nhybrid .*\n(.*\n)*{OPUS} +0.50 +0.25 +0.10", report)
    assert "hybrid takes 0.5 s" in report
    assert re.search(rf"{OPUS} +30.0 s: 2.5 s to open the files, 27.5 s to think", report)
    assert "have 1.00 of the expected films" in report
    assert "Wrote" in run("prepare")
