import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from filmseek import cli
from filmseek.evaluation.evaluate import (
    EXPECTED_FILMS_QUERIES_FILE,
    FilmTitle,
    TestQuery,
    evaluate_all,
    read_queries,
)
from filmseek.evaluation.judge_found_films import (
    JUDGE_ANSWERS_FILE,
    Comparison,
    decide,
    read_judgements,
)
from filmseek.evaluation.rerank import RERANKED_FOLDER, RERANKERS
from filmseek.evaluation.results import (
    ACROSS_MODELS_FOLDER,
    EXPECTED_FILMS_RESULTS,
    FOUND_FILMS_RESULTS,
    MODELS_FILE,
    save_results,
)
from filmseek.evaluation.searches import (
    ACROSS_MODELS,
    KEYWORD,
    PAIRS,
    UNNAMED_MODEL,
    VARIANTS,
    MeasuredModel,
    Search,
    measured_models,
    model_folder,
)
from filmseek.search.embed import embed_chunks, embed_films
from filmseek.settings import Settings
from tests.fake_embedder import FakeEmbedder
from tests.sample_films import SAMPLE_FILMS

FOLDER = model_folder(UNNAMED_MODEL)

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
    searches = [KEYWORD, *(Search(kind, embedder) for kind in VARIANTS)]
    outcomes = evaluate_all(sample_films, queries, searches)
    directory = tmp_path / "results"

    now = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    files = save_results(directory, now, 20, searches, outcomes)

    in_model_folder = [directory / f"{FOLDER}/{kind}.json" for kind in VARIANTS]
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
    assert semantic["embedding_model"] == UNNAMED_MODEL
    winter = semantic["queries"][1]
    assert winter["top"][0] == {"id": 8, "title": "Snowed In (2003)"}
    assert len(winter["top"]) == 10
    assert not any(film.plot in text for film in SAMPLE_FILMS)


def first_model(embedder: FakeEmbedder) -> MeasuredModel:
    return MeasuredModel(
        embedder, tuple(VARIANTS), PAIRS, ("film_embeddings", "film_chunk_embeddings")
    )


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
    monkeypatch.setattr(cli, "measured_models", lambda: [first_model(embedder)])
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
    assert sorted(file.name for file in (project / "results").iterdir()) == [FOLDER, "keyword.json"]
    assert sorted(file.name for file in (project / "results" / FOLDER).iterdir()) == [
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


def test_saving_keeps_the_results_of_the_rerankers(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = project / "results" / RERANKED_FOLDER / "index.json"
    file.parent.mkdir(parents=True)
    file.write_text("kept", encoding="utf-8")

    run(monkeypatch, "evaluate", "--save")

    assert [path.name for path in file.parent.iterdir()] == ["index.json"]
    assert file.read_text(encoding="utf-8") == "kept"


@pytest.fixture
def second_embedder(
    project: Path, embedder: FakeEmbedder, monkeypatch: pytest.MonkeyPatch
) -> FakeEmbedder:
    """Adds a model that is measured without pieces and has no embeddings yet."""
    # It does not know the topic of snow, so its results for "winter" are different.
    second = FakeEmbedder("maker/other", [{"thief", "policeman", "crime"}])
    models = [
        first_model(embedder),
        MeasuredModel(second, ("semantic", "hybrid"), (), ("film_embeddings",)),
    ]
    monkeypatch.setattr(cli, "measured_models", lambda: models)
    return second


def test_one_run_saves_the_results_of_both_models(
    project: Path,
    sample_films: psycopg.Connection,
    second_embedder: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    list(embed_films(sample_films, second_embedder))

    run(monkeypatch, "evaluate", "--save")

    assert json.loads((project / "models.json").read_text("utf-8")) == [
        {
            "name": UNNAMED_MODEL,
            "folder": FOLDER,
            "searches": list(VARIANTS),
            "pairs": [list(pair) for pair in PAIRS],
        },
        {
            "name": "maker/other",
            "folder": "other",
            "searches": ["semantic", "hybrid"],
            "pairs": [],
        },
    ]
    saved = {
        file.relative_to(project).as_posix(): json.loads(file.read_text("utf-8"))
        for folder in ("results", "found-films-results")
        for file in (project / folder).rglob("*.json")
    }
    assert set(saved) == {
        "results/keyword.json",
        *(f"results/{FOLDER}/{kind}.json" for kind in VARIANTS),
        "results/other/semantic.json",
        "results/other/hybrid.json",
        *(f"found-films-results/{FOLDER}/{first}-vs-{second}.json" for first, second in PAIRS),
        "found-films-results/across-models/semantic.json",
        "found-films-results/across-models/hybrid.json",
    }
    # One run, so the times of the models can be compared.
    assert len({content["saved_at"] for content in saved.values()}) == 1
    other = saved["results/other/semantic.json"]
    assert (other["search"], other["embedding_model"]) == ("semantic@other", "maker/other")
    # Each model searched with its own embeddings: only the first one knows what snow is.
    first = saved[f"results/{FOLDER}/semantic.json"]
    assert first["queries"][1]["top"][0]["title"] == "Snowed In (2003)"
    assert other["queries"][1]["top"][0]["title"] != "Snowed In (2003)"

    across = saved["found-films-results/across-models/semantic.json"]
    assert (across["first"], across["second"]) == ("semantic", "semantic@other")
    assert across["embedding_models"] == [UNNAMED_MODEL, "maker/other"]
    assert "embedding_model" not in across
    assert across["tallies"]["plot"]["not_judged"] == 1


def test_a_model_without_embeddings_is_left_out_but_then_nothing_can_be_saved(
    project: Path,
    second_embedder: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run(monkeypatch, "evaluate")
    report = capsys.readouterr().out
    assert "Leaving out maker/other" in report
    assert "hybrid search, 2 queries" in report
    assert "@other" not in report

    with pytest.raises(SystemExit, match="--save needs the embeddings of every model"):
        run(monkeypatch, "evaluate", "--save")
    # It stopped before measuring.
    assert "2 queries" not in capsys.readouterr().out
    assert not (project / "results").exists()


def test_the_new_model_can_be_measured_alone(
    sample_films: psycopg.Connection,
    second_embedder: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    sample_films.execute("TRUNCATE film_embeddings, film_chunk_embeddings")
    with pytest.raises(SystemExit, match="No model has embeddings"):
        run(monkeypatch, "evaluate")
    list(embed_films(sample_films, second_embedder))

    run(monkeypatch, "evaluate")

    report = capsys.readouterr().out
    assert "hybrid@other search, 2 queries" in report
    assert "The vector index against" not in report


@pytest.mark.parametrize("command", [["evaluate"], ["judge-found-films", "prepare"]])
def test_a_model_with_only_some_embeddings_is_an_error(
    sample_films: psycopg.Connection,
    second_embedder: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
    command: list[str],
) -> None:
    list(embed_films(sample_films, second_embedder))
    sample_films.execute("DELETE FROM film_embeddings WHERE model = 'maker/other' AND film_id < 4")

    with pytest.raises(SystemExit, match="3 of the films miss embeddings of maker/other"):
        run(monkeypatch, *command)


def test_a_verdict_across_models_leaves_those_within_a_model_alone(
    project: Path,
    sample_films: psycopg.Connection,
    second_embedder: FakeEmbedder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def judge_everything() -> None:
        run(monkeypatch, "judge-found-films", "prepare")
        packets = project / "data/judge-found-films"
        pairs = json.loads((packets / "pairs.json").read_text("utf-8"))
        given = [
            {"packet": packet["number"], "answer": "tie", "reason": "Equal."} for packet in pairs
        ]
        for number in (1, 2):
            (packets / f"round-{number}/answers.yaml").write_text(json.dumps(given), "utf-8")
        run(monkeypatch, "judge-found-films", "record", "--judge", "a-model")

    answers = project / "judge-answers.yaml"
    judge_everything()
    before = read_judgements(answers)

    list(embed_films(sample_films, second_embedder))
    judge_everything()

    after = read_judgements(answers)
    assert [judgement for judgement in after if judgement in before] == before
    new = [judgement for judgement in after if judgement not in before]
    assert new
    for judgement in new:
        kind, other = sorted(judgement.top)
        assert other == f"{kind}@other"


def test_the_projects_saved_files_match_its_list_of_models() -> None:
    models = json.loads(MODELS_FILE.read_text("utf-8"))
    folders = {model["folder"] for model in models}
    # Two models whose names end the same would overwrite each other's files.
    assert len(folders) == len(models) > 0
    assert [(model["name"], model["searches"], model["pairs"]) for model in models] == [
        (model.name, list(model.kinds), [list(pair) for pair in model.pairs])
        for model in measured_models()
        # A model is measured from the moment it has embeddings, but is listed once it is saved.
        if model.name in {saved["name"] for saved in models}
    ]

    # The re-rankers' folder is written by another command, and only once they have run.
    names = {file.name for file in EXPECTED_FILMS_RESULTS.iterdir()} - {RERANKED_FOLDER}
    assert names == {"keyword.json", *folders}
    # A model without pairs of its own has no folder here. Two models also have pairs across them.
    across = {ACROSS_MODELS_FOLDER} if len(models) > 1 else set[str]()
    with_pairs = {model["folder"] for model in models if model["pairs"]}
    assert {file.name for file in FOUND_FILMS_RESULTS.iterdir()} == with_pairs | across
    for model in models:
        assert model["folder"] == model_folder(model["name"])
        searches = {f"{kind}.json" for kind in model["searches"]}
        pairs = {f"{first}-vs-{second}.json" for first, second in model["pairs"]}
        for results, names in ((EXPECTED_FILMS_RESULTS, searches), (FOUND_FILMS_RESULTS, pairs)):
            files = list((results / model["folder"]).iterdir()) if names else []
            assert {file.name for file in files} == names
            for file in files:
                assert json.loads(file.read_text("utf-8"))["embedding_model"] == model["name"]
    if across:
        files = list((FOUND_FILMS_RESULTS / ACROSS_MODELS_FOLDER).iterdir())
        assert {file.name for file in files} == {f"{kind}.json" for kind in ACROSS_MODELS}
        for file in files:
            saved = json.loads(file.read_text("utf-8"))
            assert saved["embedding_models"] == [model["name"] for model in models]


def test_the_projects_folder_of_the_rerankers_holds_what_its_index_lists() -> None:
    folder = EXPECTED_FILMS_RESULTS / RERANKED_FOLDER
    if not folder.exists():
        pytest.skip("The re-rankers have not run yet")
    models = json.loads((folder / "index.json").read_text("utf-8"))
    assert models == list(RERANKERS)
    assert {file.name for file in folder.iterdir()} == {
        "index.json",
        *(f"{model}.json" for model in models),
    }
    for model in models:
        saved = json.loads((folder / f"{model}.json").read_text("utf-8"))
        assert saved["reranker"] == model


def test_every_comparison_that_was_judged_is_still_judged() -> None:
    judgements = read_judgements(JUDGE_ANSWERS_FILE)
    files = list((FOUND_FILMS_RESULTS / FOLDER).iterdir())
    assert len(files) == len(PAIRS)
    for file in files:
        saved = json.loads(file.read_text("utf-8"))
        comparisons = [
            Comparison(
                category=query["category"],
                query=query["query"],
                first=saved["first"],
                second=saved["second"],
                top={
                    search: [FilmTitle(**film) for film in films]
                    for search, films in query["top"].items()
                },
            )
            for query in saved["queries"]
        ]
        assert len(comparisons) == 30
        better = [verdict.better for verdict in decide(comparisons, judgements)]
        assert None not in better
        assert better == [query["better"] for query in saved["queries"]]


def test_the_projects_saved_files_list_the_expected_films() -> None:
    queries = read_queries(EXPECTED_FILMS_QUERIES_FILE)
    expected = [
        (test.query, [{"id": id, "title": title} for id, title in test.films.items()])
        for group in queries.values()
        for test in group
    ]
    for file in EXPECTED_FILMS_RESULTS.rglob("*.json"):
        # The list of the re-rankers. Their own files have queries like the others.
        if file == EXPECTED_FILMS_RESULTS / RERANKED_FOLDER / "index.json":
            continue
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

    directory = project / "found-films-results" / FOLDER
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
    assert (saved["films"], saved["embedding_model"]) == (20, UNNAMED_MODEL)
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
