"""The searches that the two tests measure, each with the embedding model that it uses."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from itertools import combinations
from typing import Final

import psycopg

from filmseek.films import count_films
from filmseek.search.embed import count_missing_embeddings
from filmseek.search.embedder import Embedder, embedder_for
from filmseek.search.search import (
    EmbeddingsMissingError,
    SearchResult,
    hybrid_search,
    keyword_search,
    semantic_search,
)
from filmseek.search.tables import EmbeddingTable
from filmseek.search.voyage import VOYAGE_MODEL

# The model that a search name without a model means, such as "hybrid". The recorded verdicts use
# such names, so this stays the same, although another model is the default now.
UNNAMED_MODEL: Final = "BAAI/bge-small-en-v1.5"

type SearchFunction = Callable[[psycopg.Connection, Embedder, str, int], list[SearchResult]]

# Every kind of search that uses a model. A variant stays here after another one becomes the
# default.
VARIANTS: dict[str, SearchFunction] = {
    "semantic": semantic_search,
    "semantic-indexed": partial(semantic_search, indexed=True),
    "hybrid": hybrid_search,
    "hybrid-indexed": partial(hybrid_search, indexed=True),
    "semantic-chunked": partial(semantic_search, table="film_chunk_embeddings"),
    "semantic-chunked-indexed": partial(
        semantic_search, table="film_chunk_embeddings", indexed=True
    ),
    "hybrid-chunked": partial(hybrid_search, table="film_chunk_embeddings"),
    "hybrid-chunked-indexed": partial(hybrid_search, table="film_chunk_embeddings", indexed=True),
}
# Each search that uses a vector index, with the exact search that it should agree with.
INDEXED = {name: name.removesuffix("-indexed") for name in VARIANTS if name.endswith("-indexed")}

# The kinds of search that the judges compare within the first model.
PAIRS = (
    ("keyword", "semantic"),
    ("keyword", "hybrid"),
    ("semantic", "hybrid"),
    ("semantic", "semantic-chunked"),
    ("hybrid", "hybrid-chunked"),
    ("semantic-chunked", "hybrid-chunked"),
)
# The kinds of search with which the judges compare one model with another.
ACROSS_MODELS = ("semantic", "hybrid")


def model_folder(model: str) -> str:
    """The part of the name after the last slash: BAAI/bge-small-en-v1.5 -> bge-small-en-v1.5."""
    return model.rsplit("/", maxsplit=1)[-1]


@dataclass(frozen=True)
class Search:
    """A kind of search together with its model, so that one run can use several models."""

    # "keyword" or a name in VARIANTS.
    kind: str
    # None for keyword search, which uses no model.
    embedder: Embedder | None

    @property
    def model(self) -> str | None:
        return None if self.embedder is None else self.embedder.model

    @property
    def name(self) -> str:
        """Such as "hybrid", or "hybrid@other-model" for any model but the unnamed one."""
        if self.model is None or self.model == UNNAMED_MODEL:
            return self.kind
        return f"{self.kind}@{model_folder(self.model)}"

    def run(self, connection: psycopg.Connection, query: str, limit: int) -> list[SearchResult]:
        if self.embedder is None:
            return keyword_search(connection, query, limit)
        return VARIANTS[self.kind](connection, self.embedder, query, limit)


KEYWORD = Search("keyword", None)


@dataclass(frozen=True)
class Pair:
    """Two searches that the judges compare."""

    first: Search
    second: Search

    @property
    def models(self) -> list[str]:
        """The one or two models that the searches use, in order."""
        used = [search.model for search in (self.first, self.second) if search.model is not None]
        # dict.fromkeys removes duplicates and, unlike a set, keeps the order.
        return list(dict.fromkeys(used))


@dataclass(frozen=True)
class MeasuredModel:
    """An embedding model, and what is measured with it."""

    embedder: Embedder
    # Names in VARIANTS.
    kinds: tuple[str, ...]
    # The kinds that the judges compare within this model.
    pairs: tuple[tuple[str, str], ...]
    # Where its embeddings are. It needs all of them.
    tables: tuple[EmbeddingTable, ...]

    @property
    def name(self) -> str:
        return self.embedder.model

    def search(self, kind: str) -> Search:
        return KEYWORD if kind == KEYWORD.kind else Search(kind, self.embedder)


def measured_models() -> list[MeasuredModel]:
    """Every model that is measured, whichever one the settings name. The oldest comes first."""
    return [
        MeasuredModel(
            embedder_for(UNNAMED_MODEL),
            kinds=tuple(VARIANTS),
            pairs=PAIRS,
            tables=("film_embeddings", "film_chunk_embeddings"),
        ),
        # It reads every plot whole, so it has no pieces.
        MeasuredModel(
            embedder_for(VOYAGE_MODEL),
            kinds=("semantic", "hybrid"),
            pairs=(),
            tables=("film_embeddings_1024",),
        ),
    ]


def with_embeddings(
    connection: psycopg.Connection, models: Sequence[MeasuredModel]
) -> list[MeasuredModel]:
    """Leave out the models without any embeddings. Only some embeddings are an error."""
    films = count_films(connection)
    usable: list[MeasuredModel] = []
    for model in models:
        missing = [
            count_missing_embeddings(connection, model.name, table) for table in model.tables
        ]
        if not any(missing):
            usable.append(model)
        elif min(missing) < films:
            raise EmbeddingsMissingError(
                f"{max(missing)} of the films miss embeddings of {model.name}; run `filmseek embed`"
                f" with FILMSEEK_EMBEDDING_MODEL={model.name} to make them"
            )
    if not usable:
        raise EmbeddingsMissingError("No model has embeddings; run `filmseek embed` to make them")
    return usable


def all_searches(models: Sequence[MeasuredModel]) -> list[Search]:
    """Keyword search once, and the searches of each model."""
    return [KEYWORD, *(model.search(kind) for model in models for kind in model.kinds)]


def all_pairs(models: Sequence[MeasuredModel]) -> list[Pair]:
    """The pairs within each model, and then those of each two models."""
    within = [
        Pair(model.search(first), model.search(second))
        for model in models
        for first, second in model.pairs
    ]
    across = [
        Pair(older.search(kind), newer.search(kind))
        for older, newer in combinations(models, 2)
        for kind in ACROSS_MODELS
    ]
    return within + across
