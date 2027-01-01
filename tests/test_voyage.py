import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from pydantic import SecretStr, ValidationError

from filmseek import cli
from filmseek.search.embed import count_missing_embeddings, embed_films
from filmseek.search.embedder import embedder_for
from filmseek.search.search import hybrid_search, semantic_search
from filmseek.search.tables import EmbeddingTable
from filmseek.search.voyage import PAUSES, VoyageEmbedder, VoyageError
from filmseek.settings import Settings
from tests.fake_embedder import FakeEmbedder

KEY = "secret-key"


def vector(text: str) -> list[float]:
    """A vector with 1,024 numbers that is the same for the same text."""
    return FakeEmbedder().embed_query(text) + [0.0] * (1024 - 384)


class FakeVoyage:
    """Stands in for Voyage's server. It counts 10 tokens per text."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        # What to do instead of answering well, one for each request.
        self.problems: list[httpx2.Response | Exception] = []
        # Can spoil a good answer.
        self.change: Callable[[dict[str, Any]], object] = lambda answer: None
        self.pauses: list[float] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.problems:
            problem = self.problems.pop(0)
            if isinstance(problem, Exception):
                raise problem
            return problem
        texts = json.loads(request.content)["input"]
        data = [{"index": index, "embedding": vector(text)} for index, text in enumerate(texts)]
        # In another order than the texts, so that only the index tells them apart.
        answer = {"data": data[::-1], "usage": {"total_tokens": 10 * len(texts)}}
        self.change(answer)
        return httpx2.Response(200, json=answer)

    def embedder(self, key: str | None = KEY, token_limit: int = 1_000_000) -> VoyageEmbedder:
        return VoyageEmbedder(
            None if key is None else SecretStr(key),
            httpx2.Client(transport=httpx2.MockTransport(self)),
            self.pauses.append,
            token_limit,
        )


@pytest.fixture
def voyage() -> FakeVoyage:
    return FakeVoyage()


def missing(connection: psycopg.Connection) -> int:
    return count_missing_embeddings(connection, "voyage-4-large", "film_embeddings_1024")


def test_films_are_sent_whole_and_saved_with_their_own_vectors(
    sample_films: psycopg.Connection, embedder: FakeEmbedder, voyage: FakeVoyage
) -> None:
    list(embed_films(sample_films, embedder))

    assert list(embed_films(sample_films, voyage.embedder(), batch_size=8)) == [8, 8, 4]

    request = voyage.requests[0]
    assert str(request.url) == "https://api.voyageai.com/v1/embeddings"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["input"][0] == "The Seal\nA lighthouse keeper in a fishing village adopts a seal."
    del body["input"]
    assert body == {
        "model": "voyage-4-large",
        "input_type": "document",
        "output_dimension": 1024,
        "truncation": False,
    }
    row = sample_films.execute(
        "SELECT film_id FROM film_embeddings_1024 ORDER BY embedding <=> %s::halfvec LIMIT 1",
        (vector("snow"),),
    ).fetchone()
    assert row == (8,)
    # Embeddings of the other model stay.
    assert count_missing_embeddings(sample_films, embedder.model, "film_embeddings") == 0


def test_a_batch_has_a_largest_number_of_characters(
    sample_films: psycopg.Connection, voyage: FakeVoyage
) -> None:
    # Film 2 alone is larger than a batch, and is still sent.
    sample_films.execute("UPDATE films SET plot = repeat('a', 500) WHERE id = 2")

    list(embed_films(sample_films, voyage.embedder(), batch_characters=200))

    batches = [json.loads(request.content)["input"] for request in voyage.requests]
    assert [len(batches[0]), len(batches[1])] == [1, 1]
    assert all(len(batch) == 1 or sum(map(len, batch)) <= 200 for batch in batches)
    assert any(len(batch) > 1 for batch in batches)
    assert sum(map(len, batches)) == 20


def test_it_stops_before_a_batch_that_could_pass_the_token_limit(
    sample_films: psycopg.Connection, voyage: FakeVoyage
) -> None:
    sample_films.execute("UPDATE films SET title = 'a', plot = repeat('b', 198)")
    # A film has 200 characters, which count as 101 tokens before sending and 10 afterwards. So the
    # third batch can reach 121 tokens, and the fourth 131.
    embedder = voyage.embedder(token_limit=122)

    with pytest.raises(VoyageError, match="past 122 tokens"):
        list(embed_films(sample_films, embedder, batch_size=1))

    assert len(voyage.requests) == 3
    assert embedder.tokens == 30
    # What was finished is saved, and a new run continues from there.
    assert missing(sample_films) == 17
    assert sum(embed_films(sample_films, voyage.embedder())) == 17


@pytest.mark.parametrize("key", [None, ""])
def test_without_a_key_nothing_is_sent(voyage: FakeVoyage, key: str | None) -> None:
    with pytest.raises(VoyageError, match="FILMSEEK_VOYAGE_API_KEY"):
        voyage.embedder(key).embed_texts(["a"])
    assert voyage.requests == []


@pytest.mark.parametrize(
    "problem",
    [httpx2.Response(429), httpx2.Response(503), httpx2.ReadTimeout("too slow")],
)
def test_a_passing_problem_is_tried_again(
    voyage: FakeVoyage, problem: httpx2.Response | Exception
) -> None:
    voyage.problems = [problem] * 5

    assert voyage.embedder().embed_texts(["a", "snow"]) == [vector("a"), vector("snow")]

    assert voyage.pauses == list(PAUSES)
    assert voyage.pauses == sorted(set(voyage.pauses))


def test_a_lasting_problem_stops_with_voyages_message(voyage: FakeVoyage) -> None:
    voyage.problems = [httpx2.Response(429, json={"detail": "Slow down"})] * 6

    with pytest.raises(VoyageError, match="Slow down"):
        voyage.embedder().embed_texts(["a"])
    assert len(voyage.requests) == 6


def test_requests_without_an_answer_count_towards_the_token_limit(voyage: FakeVoyage) -> None:
    # Voyage may have counted them. Each could be 51 tokens, so a third would be too many.
    voyage.problems = [httpx2.ReadTimeout("too slow")] * 6

    with pytest.raises(VoyageError, match="past 120 tokens"):
        voyage.embedder(token_limit=120).embed_texts(["a" * 100])
    assert len(voyage.requests) == 2


@pytest.mark.parametrize(
    "problem",
    [
        httpx2.Response(401, json={"detail": f"The key {KEY} is wrong"}),
        httpx2.ConnectError(f"The key {KEY} is wrong"),
    ],
)
def test_any_other_problem_stops_at_once_and_hides_the_key(
    voyage: FakeVoyage, problem: httpx2.Response | Exception
) -> None:
    voyage.problems = [problem]

    with pytest.raises(VoyageError, match="is wrong") as error:
        voyage.embedder().embed_texts(["a"])
    assert KEY not in str(error.value)
    assert len(voyage.requests) == 1


WRONG_ANSWERS: list[tuple[Callable[[dict[str, Any]], object], str]] = [
    (lambda answer: answer["data"].pop(), "1 vectors for 2 texts"),
    (lambda answer: answer["data"][0].update(index=0), "2 vectors for 2 texts"),
    (lambda answer: answer["data"][0]["embedding"].pop(), "1024 numbers"),
    (lambda answer: answer.pop("usage"), "unknown form"),
]


@pytest.mark.parametrize(("change", "message"), WRONG_ANSWERS)
def test_a_wrong_answer_is_an_error(
    voyage: FakeVoyage, change: Callable[[dict[str, Any]], object], message: str
) -> None:
    voyage.change = change
    with pytest.raises(VoyageError, match=message):
        voyage.embedder().embed_texts(["a", "b"])


def test_searching_needs_no_key_and_sends_nothing(
    sample_films: psycopg.Connection, voyage: FakeVoyage, monkeypatch: pytest.MonkeyPatch
) -> None:
    list(embed_films(sample_films, voyage.embedder()))
    voyage.requests.clear()
    embedder = voyage.embedder(key=None)
    # The real one would load the small model.
    monkeypatch.setattr(embedder, "embed_query", vector)

    for search in (semantic_search, hybrid_search):
        results = search(sample_films, embedder, "winter", 3)
        assert results[0].title == "Snowed In"
    assert voyage.requests == []


def test_the_settings_choose_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    assert isinstance(embedder_for("voyage-4-large"), VoyageEmbedder)
    assert embedder_for("BAAI/bge-small-en-v1.5").table == "film_embeddings"

    monkeypatch.setenv("FILMSEEK_VOYAGE_API_KEY", KEY)
    monkeypatch.delenv("FILMSEEK_EMBEDDING_MODEL", raising=False)
    assert Settings().embedding_model == "voyage-4-large"
    monkeypatch.setenv("FILMSEEK_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
    settings = Settings()
    assert settings.embedding_model == "BAAI/bge-small-en-v1.5"
    assert KEY not in repr(settings)

    monkeypatch.setenv("FILMSEEK_EMBEDDING_MODEL", "voyage-4")
    with pytest.raises(ValidationError, match="embedding_model") as error:
        Settings()
    assert KEY not in str(error.value)


@pytest.fixture
def embed(
    sample_films: psycopg.Connection,
    database_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[..., None]:
    """Runs `filmseek embed` with an embedder and the given arguments."""

    def run(embedder: FakeEmbedder | VoyageEmbedder, *arguments: str) -> None:
        settings = Settings(database_url=database_url, data_directory=tmp_path)
        monkeypatch.setattr(cli, "get_settings", lambda: settings)
        monkeypatch.setattr(cli, "get_embedder", lambda: embedder)
        monkeypatch.setattr("sys.argv", ["filmseek", "embed", *arguments])
        cli.main()

    return run


def test_the_command_embeds_a_few_films_with_voyage_and_then_the_rest(
    embed: Callable[..., None],
    sample_films: psycopg.Connection,
    voyage: FakeVoyage,
    capsys: pytest.CaptureFixture[str],
) -> None:
    embed(voyage.embedder(), "--limit", "3")
    report = capsys.readouterr().out
    assert "3 films to embed whole with voyage-4-large" in report
    assert "Voyage counted 30 tokens" in report
    assert missing(sample_films) == 17

    embed(voyage.embedder())
    assert "Voyage counted 170 tokens" in capsys.readouterr().out
    assert missing(sample_films) == 0
    # Voyage's model reads every plot whole.
    assert sample_films.execute("SELECT FROM film_chunk_embeddings").fetchall() == []


def test_the_command_stops_with_the_message_and_still_gives_the_tokens(
    embed: Callable[..., None], voyage: FakeVoyage, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit, match="FILMSEEK_VOYAGE_API_KEY"):
        embed(voyage.embedder(key=None))
    assert "Voyage counted 0 tokens" in capsys.readouterr().out


def test_the_limit_makes_pieces_of_the_same_films_only(
    embed: Callable[..., None], sample_films: psycopg.Connection, embedder: FakeEmbedder
) -> None:
    def embedded(table: EmbeddingTable) -> list[int]:
        rows = sample_films.execute(f"SELECT DISTINCT film_id FROM {table} ORDER BY 1").fetchall()
        return [film_id for (film_id,) in rows]

    embed(embedder, "--limit", "3")
    assert embedded("film_embeddings") == embedded("film_chunk_embeddings") == [1, 2, 3]

    # Film 2 misses only its pieces, and counts as one of the two.
    sample_films.execute("DELETE FROM film_chunk_embeddings WHERE film_id = 2")
    embed(embedder, "--limit", "2")
    assert embedded("film_embeddings") == embedded("film_chunk_embeddings") == [1, 2, 3, 4]

    embed(embedder)
    assert len(embedded("film_chunk_embeddings")) == 20
