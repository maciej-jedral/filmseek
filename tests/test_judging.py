import json
import random
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml

from filmseek.evaluation.judge_found_films import (
    Comparison,
    ComparisonQuery,
    RoundAnswer,
    compare_searches,
    decide,
    read_judgements,
    still_to_judge,
)
from filmseek.evaluation.judging import JudgingError, prepare, record
from filmseek.evaluation.searches import KEYWORD, PAIRS, Pair, Search
from filmseek.search.embed import embed_chunks, embed_films
from tests.fake_embedder import FakeEmbedder

TODAY = date(2026, 12, 30)
QUERIES = {
    "plot": [ComparisonQuery(query="winter"), ComparisonQuery(query="a thief by the ocean")],
    "exact": [ComparisonQuery(query="policeman")],
}

type Answers = list[dict[str, Any]]


@pytest.fixture
def comparisons(sample_films: psycopg.Connection, embedder: FakeEmbedder) -> list[Comparison]:
    """The 8 comparisons of the three queries whose two lists differ."""
    list(embed_films(sample_films, embedder))
    list(embed_chunks(sample_films, embedder))
    searches = {kind: Search(kind, embedder) for pair in PAIRS for kind in pair}
    searches["keyword"] = KEYWORD
    pairs = [Pair(searches[first], searches[second]) for first, second in PAIRS]
    comparisons = compare_searches(sample_films, QUERIES, pairs)
    # For "winter" and "policeman", hybrid search returns what semantic search does. The invented
    # plots are too short to split, so the chunked searches return what the whole-plot ones do.
    different = [comparison for comparison in comparisons if not comparison.is_identical]
    assert (len(comparisons), len(different)) == (18, 8)
    return different


@pytest.fixture
def packets(
    sample_films: psycopg.Connection, comparisons: list[Comparison], tmp_path: Path
) -> Path:
    """The folder with the prepared packets."""
    directory = tmp_path / "packets"
    prepare(sample_films, directory, comparisons, random.Random(1))
    return directory


def answers(directory: Path, answer: str = "A") -> Answers:
    """The same answer to every packet."""
    pairs = json.loads((directory / "pairs.json").read_text(encoding="utf-8"))
    return [
        {"packet": packet["number"], "answer": answer, "reason": "Copper: it fits."}
        for packet in pairs
    ]


def write(directory: Path, round_number: int, content: Any) -> None:
    file = directory / f"round-{round_number}" / "answers.yaml"
    file.write_text(yaml.safe_dump(content), encoding="utf-8")


def lists(packet: str) -> tuple[str, str]:
    """The text of list A and that of list B."""
    before_b, after_a = packet.split("## List B")
    return before_b.split("## List A")[1].strip(), after_a.split("## The films")[0].strip()


def test_every_comparison_gets_a_packet_in_both_rounds_with_the_sides_swapped(
    packets: Path,
) -> None:
    names = [f"packet-{number:03}.md" for number in range(1, 9)]
    for number in (1, 2):
        files = sorted(file.name for file in (packets / f"round-{number}").iterdir())
        assert files == names

    for name in names:
        a, b = lists((packets / "round-1" / name).read_text(encoding="utf-8"))
        assert a != b
        assert lists((packets / "round-2" / name).read_text(encoding="utf-8")) == (b, a)


def test_the_sides_of_the_first_round_are_random(packets: Path) -> None:
    pairs = json.loads((packets / "pairs.json").read_text(encoding="utf-8"))
    assert {packet["sides"][0][0] == list(packet["top"])[0] for packet in pairs} == {True, False}


def test_a_packet_has_whole_plots_but_no_name_of_a_search(packets: Path) -> None:
    texts = [file.read_text(encoding="utf-8") for file in packets.glob("round-*/*.md")]
    for text in texts:
        assert not any(name in text.lower() for name in ["keyword", "semantic", "hybrid"])

    policeman = next(text for text in texts if "Query: policeman" in text)
    assert "1. Copper [4]" in policeman
    # The film is in both lists, but is described once.
    assert policeman.count("### Copper [4]") == 1
    assert "Year: 1978. Genres: Crime." in policeman
    assert policeman.count("A village policeman hunts the thief who stole a bell.") == 1
    assert "Year: unknown. Genres: unknown." in "".join(texts)


def test_an_empty_list_is_shown_as_it_is(packets: Path) -> None:
    texts = [file.read_text(encoding="utf-8") for file in packets.glob("round-1/*.md")]
    assert any("(no films)" in lists(text) for text in texts if "Query: winter" in text)


def test_answers_are_recorded_under_the_name_of_the_search(
    packets: Path, comparisons: list[Comparison], tmp_path: Path
) -> None:
    file = tmp_path / "judge-answers.yaml"
    # Always "A" means the opposite search in the second round, so no search wins.
    write(packets, 1, answers(packets, "A"))
    write(packets, 2, answers(packets, "A"))

    assert record(packets, file, "a-model", TODAY) == 8

    # Every entry has its own date, not a YAML reference to the first one.
    assert file.read_text(encoding="utf-8").count("2026-12-30") == 8

    judgements = read_judgements(file)
    assert len(judgements) == 8
    for judgement in judgements:
        assert {answer.answer for answer in judgement.rounds} == set(judgement.top)
        assert judgement.rounds[0].reason == "Copper: it fits."
        assert (judgement.judge, judgement.judged_on) == ("a-model", TODAY)
    assert {verdict.better for verdict in decide(comparisons, judgements)} == {"tie"}


def test_a_search_that_both_rounds_prefer_wins(
    packets: Path, comparisons: list[Comparison], tmp_path: Path
) -> None:
    write(packets, 1, answers(packets, "A"))
    write(packets, 2, answers(packets, "B"))
    record(packets, tmp_path / "judge-answers.yaml", "a-model", TODAY)

    pairs = json.loads((packets / "pairs.json").read_text(encoding="utf-8"))
    was_a = {(packet["query"], *sorted(packet["top"])): packet["sides"][0][0] for packet in pairs}
    verdicts = decide(comparisons, read_judgements(tmp_path / "judge-answers.yaml"))
    for verdict in verdicts:
        key = (verdict.comparison.query, *sorted(verdict.comparison.top))
        assert verdict.better == was_a[key]


def changed(**fields: str | int) -> Callable[[Answers], Answers]:
    """Change the first answer."""
    return lambda given: [given[0] | fields, *given[1:]]


def without_the_first(given: Answers) -> Answers:
    return given[1:]


def with_the_first_twice(given: Answers) -> Answers:
    return [*given, given[0]]


def with_an_unknown_packet(given: Answers) -> Answers:
    return [*given, given[0] | {"packet": 99}]


def not_a_list(given: Answers) -> str:
    return "no list"


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (without_the_first, "no answer to packets 1"),
        (with_the_first_twice, "repeated answer to packet 1"),
        (with_an_unknown_packet, "unknown packet 99"),
        (changed(answer="C"), "malformed: 0.answer"),
        (changed(reason=" "), "malformed: 0.reason"),
        (changed(reason="List A fits."), "must name films"),
        (changed(extra=1), "malformed: 0.extra"),
        (not_a_list, "malformed"),
    ],
)
def test_a_bad_answer_is_named_and_nothing_is_written(
    packets: Path, tmp_path: Path, change: Callable[[Answers], Any], problem: str
) -> None:
    file = tmp_path / "judge-answers.yaml"
    file.write_text("[]\n", encoding="utf-8")
    write(packets, 1, answers(packets))
    write(packets, 2, change(answers(packets)))

    with pytest.raises(JudgingError, match=problem):
        record(packets, file, "a-model", TODAY)

    assert file.read_text(encoding="utf-8") == "[]\n"


def test_a_file_that_is_not_yaml_is_malformed(packets: Path, tmp_path: Path) -> None:
    write(packets, 1, answers(packets))
    (packets / "round-2/answers.yaml").write_text("- reason: 'open", encoding="utf-8")

    with pytest.raises(JudgingError, match="malformed"):
        record(packets, tmp_path / "judge-answers.yaml", "a-model", TODAY)


def test_answers_may_be_spread_over_several_files(packets: Path, tmp_path: Path) -> None:
    given = answers(packets)
    write(packets, 1, given)
    write(packets, 2, given[:3])
    (packets / "round-2/more.yaml").write_text(yaml.safe_dump(given[3:]), encoding="utf-8")

    assert record(packets, tmp_path / "judge-answers.yaml", "a-model", TODAY) == 8


def test_recording_without_packets_is_refused(tmp_path: Path) -> None:
    with pytest.raises(JudgingError, match="no packets"):
        record(tmp_path / "packets", tmp_path / "judge-answers.yaml", "a-model", TODAY)


def test_a_recorded_batch_is_not_prepared_again(
    sample_films: psycopg.Connection, comparisons: list[Comparison], tmp_path: Path
) -> None:
    directory, file = tmp_path / "packets", tmp_path / "judge-answers.yaml"
    first = still_to_judge(decide(comparisons, []), queries=1)
    assert {comparison.query for comparison in first} == {"winter"}
    prepare(sample_films, directory, first, random.Random(1))
    write(directory, 1, answers(directory))
    write(directory, 2, answers(directory))
    record(directory, file, "a-model", TODAY)

    second = still_to_judge(decide(comparisons, read_judgements(file)), queries=1)

    assert {comparison.query for comparison in second} == {"a thief by the ocean"}
    # The answers are recorded, so they may go.
    prepare(sample_films, directory, second, random.Random(1))
    assert len(list(directory.glob("round-1/*"))) == len(second)
    write(directory, 1, answers(directory))
    write(directory, 2, answers(directory))
    record(directory, file, "a-model", TODAY)
    # The second batch is added to the first.
    assert len(read_judgements(file)) == len(first) + len(second)


def test_a_new_judgement_replaces_the_outdated_one(
    sample_films: psycopg.Connection, comparisons: list[Comparison], tmp_path: Path
) -> None:
    directory, file = tmp_path / "packets", tmp_path / "judge-answers.yaml"
    for judge in ["old-model", "new-model"]:
        prepare(sample_films, directory, comparisons, random.Random(1))
        write(directory, 1, answers(directory))
        write(directory, 2, answers(directory, "tie"))
        record(directory, file, judge, TODAY)

    judgements = read_judgements(file)
    assert len(judgements) == 8
    assert {judgement.judge for judgement in judgements} == {"new-model"}
    assert judgements[0].rounds[1] == RoundAnswer("tie", "Copper: it fits.")


def test_answers_that_are_not_recorded_are_kept_unless_discarded(
    sample_films: psycopg.Connection, comparisons: list[Comparison], packets: Path
) -> None:
    write(packets, 2, answers(packets))

    with pytest.raises(JudgingError, match="not recorded"):
        prepare(sample_films, packets, comparisons, random.Random(1))
    assert (packets / "round-2/answers.yaml").exists()

    prepare(sample_films, packets, comparisons, random.Random(1), discard=True)
    assert not (packets / "round-2/answers.yaml").exists()
