import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from filmseek import cli
from filmseek.embed import embed_films
from filmseek.evaluate import (
    VARIANTS,
    Judgements,
    TestQuery,
    answer_keys,
    evaluate,
)
from filmseek.results import ResultsError, results_file, save_results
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


def test_the_file_holds_scores_and_films_but_no_plots(
    sample_films: psycopg.Connection, embedder: FakeEmbedder, tmp_path: Path
) -> None:
    list(embed_films(sample_films, embedder))
    queries = {
        "exact": [TestQuery(query="policeman", films={5: "Dust (1932)"})],
        "plot": [TestQuery(query="winter", films={8: "Snowed In (2003)"})],
    }
    keys = answer_keys(queries, [Judgements(query="policeman", fits={4: "Copper (1978)"})])
    outcomes = {
        name: evaluate(sample_films, embedder, queries, keys, search)
        for name, search in VARIANTS.items()
    }
    file = tmp_path / "results" / "first.json"

    save_results(file, datetime(2026, 12, 30, 12, 0, tzinfo=UTC), 20, "fake", outcomes)

    text = file.read_text(encoding="utf-8")
    saved = json.loads(text)
    assert saved["name"] == "first"
    assert saved["saved_at"] == "2026-12-30T12:00:00+00:00"
    assert (saved["films"], saved["embedding_model"]) == (20, "fake")
    assert list(saved["searches"]) == ["keyword", "semantic"]

    keyword = saved["searches"]["keyword"]
    assert list(keyword["summaries"]) == ["overall", "exact", "plot"]
    exact = keyword["summaries"]["exact"]
    assert exact["original"] == {"recall": 0, "reciprocal_rank": 0}
    assert exact["completed"] == {"recall": 0.5, "reciprocal_rank": 1}
    assert exact["precision"] == 0.1
    assert exact["total_ms"] > 0 and exact["database_ms"] > 0 and exact["embedding_ms"] == 0
    assert keyword["queries"][0] == {
        "category": "exact",
        "query": "policeman",
        "top": [{"id": 4, "title": "Copper (1978)"}],
        "missed": [{"id": 5, "title": "Dust (1932)"}],
        "unjudged": [],
    }

    semantic = saved["searches"]["semantic"]["queries"][1]
    assert semantic["top"][0] == {"id": 8, "title": "Snowed In (2003)"}
    assert (len(semantic["top"]), len(semantic["unjudged"])) == (10, 9)
    assert not any(film.plot in text for film in SAMPLE_FILMS)


@pytest.mark.parametrize("name", ["", "T5", "a b", "a_b", "../a", "a.json", "a\n", "é"])
def test_a_bad_name_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ResultsError, match="lowercase letters"):
        results_file(tmp_path, name, replace=True)


def test_a_name_that_exists_needs_replace(tmp_path: Path) -> None:
    file = results_file(tmp_path, "t5-first", replace=False)
    file.touch()

    with pytest.raises(ResultsError, match="--replace"):
        results_file(tmp_path, "t5-first", replace=False)
    assert results_file(tmp_path, "t5-first", replace=True) == file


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
    (tmp_path / "queries.yaml").write_text(QUERIES, encoding="utf-8")
    (tmp_path / "judgements.yaml").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(cli, "QUERIES_FILE", tmp_path / "queries.yaml")
    monkeypatch.setattr(cli, "JUDGEMENTS_FILE", tmp_path / "judgements.yaml")
    monkeypatch.setattr(cli, "RESULTS_DIRECTORY", tmp_path / "results")
    monkeypatch.setattr(cli, "get_embedder", lambda: embedder)
    monkeypatch.setattr(cli, "get_settings", lambda: Settings(database_url=database_url))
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

    run(monkeypatch, "evaluate", "--save", "first")
    assert "semantic search, 2 queries" in capsys.readouterr().out
    assert json.loads((project / "results/first.json").read_text(encoding="utf-8"))["films"] == 20


def test_an_existing_file_is_refused_before_any_search_and_replaced_when_asked(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    file = project / "results/first.json"
    file.parent.mkdir()
    file.write_text("old", encoding="utf-8")

    with pytest.raises(SystemExit, match="--replace"):
        run(monkeypatch, "evaluate", "--save", "first")
    assert capsys.readouterr().out == ""
    assert file.read_text(encoding="utf-8") == "old"

    run(monkeypatch, "evaluate", "--save", "first", "--replace")
    assert json.loads(file.read_text(encoding="utf-8"))["name"] == "first"


def test_replace_without_save_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit) as error:
        run(monkeypatch, "evaluate", "--replace")
    assert error.value.code == 2
