from functools import cache, cached_property
from typing import TYPE_CHECKING, Protocol

from filmseek.search.tables import EmbeddingTable
from filmseek.search.voyage import VOYAGE_MODEL, VoyageEmbedder
from filmseek.settings import EmbeddingModel, get_settings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

# The model's authors recommend this in front of a query, and only a query.
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    """Turns texts into vectors: lists of numbers that are close together for similar meanings."""

    @property
    def model(self) -> str: ...

    @property
    def table(self) -> EmbeddingTable:
        """Where the embeddings of whole plots are."""
        ...

    def embed_query(self, query: str) -> list[float]: ...

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class PiecesEmbedder(Embedder, Protocol):
    """An embedder that cannot read every plot whole, so that long plots are also split."""

    @property
    def max_tokens(self) -> int:
        """The longest text the model reads; it ignores the rest."""
        ...

    def count_tokens(self, words: list[str]) -> list[int]:
        """How many tokens each word has. A text has as many as its words together."""
        ...


class LocalEmbedder:
    """Runs the model on this machine's CPU. The first use loads it, which takes some seconds."""

    table: EmbeddingTable = "film_embeddings"

    def __init__(self, model: str) -> None:
        self.model = model

    @cached_property
    def _transformer(self) -> "SentenceTransformer":
        # Imported here, because the import alone is slow and most commands do not need it.
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(self.model, device="cpu")

    @property
    def max_tokens(self) -> int:
        # The model adds a token at the start and one at the end of every text.
        added: int = self._transformer.tokenizer.num_special_tokens_to_add()
        length = self._transformer.max_seq_length
        assert length is not None
        return length - added

    def count_tokens(self, words: list[str]) -> list[int]:
        # The tokenizer refuses an empty list.
        if not words:
            return []
        encoded = self._transformer.tokenizer(words, add_special_tokens=False)
        return [len(tokens) for tokens in encoded["input_ids"]]

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([QUERY_PREFIX + query])[0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        # Normalised: every vector gets length 1, so only its direction carries meaning.
        # Small batches: texts are padded to the longest one in their batch, which wastes work.
        # The library's own types for this method are incomplete, hence the ignore.
        vectors = self._transformer.encode(  # pyright: ignore[reportUnknownMemberType]
            texts, batch_size=8, normalize_embeddings=True, show_progress_bar=False
        )
        return vectors.tolist()


@cache
def embedder_for(model: EmbeddingModel) -> LocalEmbedder | VoyageEmbedder:
    if model == VOYAGE_MODEL:
        return VoyageEmbedder(get_settings().voyage_api_key)
    return LocalEmbedder(model)


def get_embedder() -> LocalEmbedder | VoyageEmbedder:
    """The embedder of the model that the settings name."""
    return embedder_for(get_settings().embedding_model)
