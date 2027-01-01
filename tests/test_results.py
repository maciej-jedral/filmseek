import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from filmseek import cli
from filmseek.evaluation.evaluate import (
    EXPECTED_FILMS_QUERIES_FILE,
    VARIANTS,
    TestQuery,
    evaluate,
    read_queries,
)
from filmseek.evaluation.judge_found_films import PAIRS
from filmseek.evaluation.results import (
    EXPECTED_FILMS_RESULTS,
    FOUND_FILMS_RESULTS,
    MODELS_FILE,
    model_folder,
    read_models,
    save_results,
)
from filmseek.search.embed import embed_chunks, embed_films
from filmseek.settings import Settings
from tests.fake_embedder import FakeEmbedder
from tests.sample_films import SAMPLE_FILMS

QUERIES = """
exact:
  - query: policeman
    films: {5: Dust (1932)}
plot:
  - query: winter
    films: {8: Snowed In (2003)}
"""


FOUND_FILMS_QUERIES = """
plot:
  - query: winter
exact:
  - query: policeman
"""


def test_each_search_gets_a_file_with_scores_and_films_but_no_plots(
    sample_films: psycopg.Connection, embedder: FakeEmbedder, tmp_path: Path
) -> None:
    list(embed_films(sample_films, embedder))
    list(embed_chunks(sample_films, embedder))
    queries = {
        "exact": [TestQuery(query="policeman", films={4: "Copper (1978)", 5: "Dust (1932)"})],
        "plot": [TestQuery(query="winter", films={8: "Snowed In (2003)"})],
    }
    outcomes = {
        name: evaluate(sample_films, embedder, queries, search) for name, search in VARIANTS.items()
    }
    directory = tmp_path / "results"

    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    files = save_results(directory, now, 20, "maker/fake", outcomes)

    in_model_folder = [directory / f"fake/{name}.json" for name in VARIANTS if name != "keyword"]
    assert files == [directory / "keyword.json", *in_model_folder]
    keyword = json.loads(files[0].read_text(encoding="utf-8"))
    assert keyword["search"] == "keyword"
    assert keyword["saved_at"] == "2026-12-30T12:00:00+00:00"
    assert (keyword["films"], keyword["embedding_model"]) == (20, None)
    assert list(keyword["summaries"]) == ["overall", "exact", "plot"]
    exact = keyword["summaries"]["exact"]
    assert exact["score"] == {"recall": 0.5, "reciprocal_rank": 1}
    assert exact["precision"] == 0.1
    assert exact["total_ms"] > 0 and exact["database_ms"] > 0 and exact["embedding_ms"] == 0
    assert keyword["queries"][0] == {
        "category": "exact",
        "query": "policeman",
        "expected": [{"id": 4, "title": "Copper (1978)"}, {"id": 5, "title": "Dust (1932)"}],
        "top": [{"id": 4, "title": "Copper (1978)"}],
        "missed": [{"id": 5, "title": "Dust (1932)"}],
    }

    text = files[1].read_text(encoding="utf-8")
    semantic = json.loads(text)
    assert semantic["embedding_model"] == "maker/fake"
    winter = semantic["queries"][1]
    assert winter["top"][0] == {"id": 8, "title": "Snowed In (2003)"}
    assert len(winter["top"]) == 10
    assert not any(film.plot in text for film in SAMPLE_FILMS)


@pytest.fixture
def project(
    sample_films: psycopg.Connection,
    embedder: FakeEmbedder,
    database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """A folder with small test queries, which the command line uses with the invented films."""
    list(embed_films(sample_films, embedder))
    list(embed_chunks(sample_films, embedder))
    settings = Settings(database_url=database_url, data_directory=tmp_path / "data")
    (tmp_path / "queries.yaml").write_text(QUERIES, encoding="utf-8")
    monkeypatch.setattr(cli, "EXPECTED_FILMS_QUERIES_FILE", tmp_path / "queries.yaml")
    monkeypatch.setattr(cli, "EXPECTED_FILMS_RESULTS", tmp_path / "results")
    (tmp_path / "found-films-queries.yaml").write_text(FOUND_FILMS_QUERIES, encoding="utf-8")
    monkeypatch.setattr(cli, "FOUND_FILMS_QUERIES_FILE", tmp_path / "found-films-queries.yaml")
    monkeypatch.setattr(cli, "JUDGE_ANSWERS_FILE", tmp_path / "judge-answers.yaml")
    monkeypatch.setattr(cli, "FOUND_FILMS_RESULTS", tmp_path / "found-films-results")
    monkeypatch.setattr(cli, "MODELS_FILE", tmp_path / "models.json")
    monkeypatch.setattr(cli, "get_embedder", lambda: embedder)
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    return tmp_path


def run(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr("sys.argv", ["filmseek", *arguments])
    cli.main()


def test_the_command_prints_the_report_and_saves_only_when_asked(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run(monkeypatch, "evaluate")
    assert "semantic search, 2 queries" in capsys.readouterr().out
    assert not (project / "results").exists()

    run(monkeypatch, "evaluate", "--save")
    assert "semantic search, 2 queries" in capsys.readouterr().out
    assert sorted(file.name for file in (project / "results").iterdir()) == ["fake", "keyword.json"]
    assert sorted(file.name for file in (project / "results/fake").iterdir()) == [
        "hybrid-chunked-indexed.json",
        "hybrid-chunked.json",
        "hybrid-indexed.json",
        "hybrid.json",
        "semantic-chunked-indexed.json",
        "semantic-chunked.json",
        "semantic-indexed.json",
        "semantic.json",
    ]


def test_saving_again_replaces_the_files(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = project / "results/keyword.json"
    file.parent.mkdir()
    file.write_text("old", encoding="utf-8")

    run(monkeypatch, "evaluate", "--save")

    assert json.loads(file.read_text(encoding="utf-8"))["films"] == 20


def test_each_model_keeps_its_own_files(
    project: Path,
    sample_films: psycopg.Connection,
    embedder: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def contents(folder: str) -> dict[Path, str]:
        return {file: file.read_text("utf-8") for file in (project / folder).iterdir()}

    first_model = {"name": "fake", "folder": "fake"}
    second_model = {"name": "maker/other", "folder": "other"}
    models = project / "models.json"

    run(monkeypatch, "evaluate", "--save")
    assert json.loads(models.read_text("utf-8")) == [first_model]
    before = contents("results/fake") | contents("found-films-results/fake")
    # Marks the file that the second model must replace.
    (project / "results/keyword.json").write_text("old", encoding="utf-8")

    monkeypatch.setattr(embedder, "model", "maker/other")
    list(embed_films(sample_films, embedder))
    list(embed_chunks(sample_films, embedder))
    run(monkeypatch, "evaluate", "--save")
    # A second time, which must not list the model twice.
    run(monkeypatch, "evaluate", "--save")

    assert json.loads(models.read_text("utf-8")) == [first_model, second_model]
    assert contents("results/fake") | contents("found-films-results/fake") == before
    for folder in ("results", "found-films-results"):
        saved = contents(f"{folder}/other")
        assert {file.name for file in saved} == {file.name for file in contents(f"{folder}/fake")}
        assert {json.loads(text)["embedding_model"] for text in saved.values()} == {"maker/other"}
    keyword = json.loads((project / "results/keyword.json").read_text("utf-8"))
    assert keyword["embedding_model"] is None


def test_the_projects_saved_files_match_its_list_of_models() -> None:
    models = read_models(MODELS_FILE)
    folders = {model.folder for model in models}
    # Two models whose names end the same would overwrite each other's files.
    assert len(folders) == len(models) > 0

    searches = {f"{name}.json" for name in VARIANTS if name != "keyword"}
    pairs = {f"{first}-vs-{second}.json" for first, second in PAIRS}
    assert {file.name for file in EXPECTED_FILMS_RESULTS.iterdir()} == {"keyword.json", *folders}
    assert {file.name for file in FOUND_FILMS_RESULTS.iterdir()} == folders
    for model in models:
        assert model.folder == model_folder(model.name)
        for results, names in ((EXPECTED_FILMS_RESULTS, searches), (FOUND_FILMS_RESULTS, pairs)):
            files = list((results / model.folder).iterdir())
            assert {file.name for file in files} == names
            for file in files:
                assert json.loads(file.read_text("utf-8"))["embedding_model"] == model.name


def test_the_projects_saved_files_list_the_expected_films() -> None:
    queries = read_queries(EXPECTED_FILMS_QUERIES_FILE)
    expected = [
        (test.query, [{"id": id, "title": title} for id, title in test.films.items()])
        for group in queries.values()
        for test in group
    ]
    for file in EXPECTED_FILMS_RESULTS.rglob("*.json"):
        saved = json.loads(file.read_text("utf-8"))["queries"]
        assert [(query["query"], query["expected"]) for query in saved] == expected


def test_the_commands_of_the_judge_found_films_test_work_together(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Only the 4 comparisons with keyword search differ: for both queries, every other search
    # gives the same list.
    run(monkeypatch, "judge-found-films", "prepare", "--queries", "1")
    output = capsys.readouterr().out
    assert "Wrote 2 packets" in output
    assert "2 more comparisons need a verdict" in output

    packets = project / "data/judge-found-films"
    pairs = json.loads((packets / "pairs.json").read_text(encoding="utf-8"))
    for number in (1, 2):
        # The judges always prefer what is not keyword search.
        given = [
            {
                "packet": packet["number"],
                "answer": "B" if packet["sides"][number - 1][0] == "keyword" else "A",
                "reason": "Snowed In fits.",
            }
            for packet in pairs
        ]
        (packets / f"round-{number}/answers.yaml").write_text(json.dumps(given), encoding="utf-8")
    run(monkeypatch, "judge-found-films", "record", "--judge", "a-model")
    assert "Recorded 2 comparisons" in capsys.readouterr().out

    run(monkeypatch, "evaluate", "--save")
    assert "keyword against semantic, 2 queries: no clear winner" in capsys.readouterr().out

    directory = project / "found-films-results/fake"
    assert sorted(file.name for file in directory.iterdir()) == [
        "hybrid-vs-hybrid-chunked.json",
        "keyword-vs-hybrid.json",
        "keyword-vs-semantic.json",
        "semantic-chunked-vs-hybrid-chunked.json",
        "semantic-vs-hybrid.json",
        "semantic-vs-semantic-chunked.json",
    ]
    text = (directory / "keyword-vs-semantic.json").read_text(encoding="utf-8")
    saved = json.loads(text)
    assert (saved["first"], saved["second"]) == ("keyword", "semantic")
    assert (saved["films"], saved["embedding_model"]) == (20, "fake")
    assert (saved["rounds_agree"], saved["judged_in_two_rounds"]) == (1, 1)
    assert saved["clear_winner"] is None
    assert saved["tallies"]["overall"] == {
        "first_wins": 0,
        "second_wins": 1,
        "ties": 0,
        "not_judged": 1,
    }
    winter, policeman = saved["queries"]
    assert (winter["category"], winter["query"]) == ("plot", "winter")
    assert winter["better"] == "semantic"
    assert winter["rounds"] == [{"answer": "semantic", "reason": "Snowed In fits."}] * 2
    assert list(winter["top"]) == ["keyword", "semantic"]
    assert winter["top"]["keyword"] == []
    assert winter["top"]["semantic"][0] == {"id": 8, "title": "Snowed In (2003)"}
    assert policeman["better"] is None
    assert not any(film.plot in text for film in SAMPLE_FILMS)

    identical = json.loads((directory / "semantic-vs-hybrid.json").read_text(encoding="utf-8"))
    assert [query["better"] for query in identical["queries"]] == ["tie", "tie"]


def test_the_number_of_queries_to_prepare_must_be_positive(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        run(monkeypatch, "judge-found-films", "prepare", "--queries", "0")
    assert "--queries" in capsys.readouterr().err
