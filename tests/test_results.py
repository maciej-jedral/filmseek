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
from filmseek.results import save_results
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


def test_each_search_gets_a_file_with_scores_and_films_but_no_plots(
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
    directory = tmp_path / "results"

    files = save_results(directory, datetime(2026, 12, 30, 12, 0, tzinfo=UTC), 20, "fake", outcomes)

    assert files == [directory / f"{name}.json" for name in ["keyword", "semantic", "hybrid"]]
    keyword = json.loads(files[0].read_text(encoding="utf-8"))
    assert keyword["search"] == "keyword"
    assert keyword["saved_at"] == "2026-12-30T12:00:00+00:00"
    assert (keyword["films"], keyword["embedding_model"]) == (20, "fake")
    assert list(keyword["summaries"]) == ["overall", "exact", "plot"]
    exact = keyword["summaries"]["exact"]
    assert exact["independent"] == {"recall": 0, "reciprocal_rank": 0}
    assert exact["extended"] == {"recall": 0.5, "reciprocal_rank": 1}
    assert exact["precision"] == 0.1
    assert exact["total_ms"] > 0 and exact["database_ms"] > 0 and exact["embedding_ms"] == 0
    assert keyword["queries"][0] == {
        "category": "exact",
        "query": "policeman",
        "top": [{"id": 4, "title": "Copper (1978)"}],
        "missed": [{"id": 5, "title": "Dust (1932)"}],
        "unjudged": [],
    }

    text = files[1].read_text(encoding="utf-8")
    winter = json.loads(text)["queries"][1]
    assert winter["top"][0] == {"id": 8, "title": "Snowed In (2003)"}
    assert (len(winter["top"]), len(winter["unjudged"])) == (10, 9)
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
    (tmp_path / "films-found-by-llm.yaml").write_text(QUERIES, encoding="utf-8")
    (tmp_path / "films-found-by-search.yaml").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(cli, "FILMS_FOUND_BY_LLM_FILE", tmp_path / "films-found-by-llm.yaml")
    monkeypatch.setattr(cli, "FILMS_FOUND_BY_SEARCH_FILE", tmp_path / "films-found-by-search.yaml")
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

    run(monkeypatch, "evaluate", "--save")
    assert "semantic search, 2 queries" in capsys.readouterr().out
    files = sorted((project / "results").iterdir())
    assert [file.name for file in files] == ["hybrid.json", "keyword.json", "semantic.json"]


def test_saving_again_replaces_the_files(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    file = project / "results/keyword.json"
    file.parent.mkdir()
    file.write_text("old", encoding="utf-8")

    run(monkeypatch, "evaluate", "--save")

    assert json.loads(file.read_text(encoding="utf-8"))["films"] == 20
