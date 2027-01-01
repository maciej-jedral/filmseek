"""Embeds films through Voyage AI's API, and queries with Voyage's small model on this machine."""

import time
from collections.abc import Callable
from functools import cached_property
from typing import TYPE_CHECKING, Final

import httpx2
from pydantic import BaseModel, SecretStr, ValidationError

from filmseek.search.tables import EmbeddingTable

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

VOYAGE_MODEL: Final = "voyage-4-large"
URL = "https://api.voyageai.com/v1/embeddings"
DIMENSIONS = 1024

# Its vectors can be compared with those of the large model, so searching needs no API.
QUERY_MODEL = "voyageai/voyage-4-nano"
# The model runs code from its own repository. This is the version whose code was read.
QUERY_MODEL_REVISION = "587d8d6dcaec029a9779c2098d6af020e4a07c01"

# What one request holds at most. Voyage allows 1,000 texts and 120,000 tokens; this many
# characters are about 50,000 tokens.
BATCH_FILMS = 128
BATCH_CHARACTERS = 200_000
# What one run may use. All the films are about 17 million tokens.
TOKEN_LIMIT = 25_000_000
# English text has fewer tokens than this: about one in four characters.
CHARACTERS_PER_TOKEN = 2

TIMEOUT_SECONDS = 60
# How long to wait before each new try.
PAUSES = (2, 4, 8, 16, 32)


class VoyageError(Exception):
    """Voyage did not give the embeddings, or was not asked for them."""


class Vector(BaseModel):
    index: int
    embedding: list[float]


class Usage(BaseModel):
    total_tokens: int


class Answer(BaseModel):
    """The parts of Voyage's answer that are used."""

    data: list[Vector]
    usage: Usage


class VoyageEmbedder:
    model = VOYAGE_MODEL
    table: EmbeddingTable = "film_embeddings_1024"

    def __init__(
        self,
        api_key: SecretStr | None,
        client: httpx2.Client | None = None,
        pause: Callable[[float], None] = time.sleep,
        token_limit: int = TOKEN_LIMIT,
    ) -> None:
        self._api_key = api_key
        # Tests pass a client that talks to a fake server, and a pause that does not wait.
        self._client = client or httpx2.Client(timeout=TIMEOUT_SECONDS)
        self._pause = pause
        self._token_limit = token_limit
        # What Voyage counted.
        self.tokens = 0
        # An estimate for failed requests, which Voyage may have counted without telling us.
        self._uncertain_tokens = 0

    @cached_property
    def _transformer(self) -> "SentenceTransformer":
        # Imported here, because the imports alone are slow and most commands do not need them.
        import torch
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(
            QUERY_MODEL,
            revision=QUERY_MODEL_REVISION,
            trust_remote_code=True,
            device="cpu",
            truncate_dim=DIMENSIONS,
            # The model is stored in bfloat16, which is slower on a CPU without support for it.
            model_kwargs={"dtype": torch.float32},
        )

    def embed_query(self, query: str) -> list[float]:
        # encode_query adds the model's own prompt for queries. The vector is cut to its first 1,024
        # numbers and only then normalised.
        # The library's own types for this method are incomplete, hence the ignore.
        vector = self._transformer.encode_query(  # pyright: ignore[reportUnknownMemberType]
            query, normalize_embeddings=True, show_progress_bar=False
        )
        return vector.tolist()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed the texts of films with one request."""
        if self._api_key is None or not self._api_key.get_secret_value():
            raise VoyageError(
                "Embedding with Voyage needs an API key: set FILMSEEK_VOYAGE_API_KEY, for example "
                "in .env. Or set FILMSEEK_EMBEDDING_MODEL=BAAI/bge-small-en-v1.5, which needs none"
            )
        answer = self._ask(texts, self._api_key.get_secret_value())

        # By index, because nothing promises that the vectors come in the order of the texts.
        vectors = {vector.index: vector.embedding for vector in answer.data}
        if len(answer.data) != len(texts) or vectors.keys() != set(range(len(texts))):
            raise VoyageError(f"Voyage gave {len(answer.data)} vectors for {len(texts)} texts")
        if any(len(vector) != DIMENSIONS for vector in vectors.values()):
            raise VoyageError(f"Voyage gave a vector that does not have {DIMENSIONS} numbers")
        return [vectors[index] for index in range(len(texts))]

    def _ask(self, texts: list[str], key: str) -> Answer:
        """Send the texts, and try again when Voyage is busy or does not answer."""
        estimate = sum(len(text) for text in texts) // CHARACTERS_PER_TOKEN + 1
        pauses = iter(PAUSES)
        while True:
            if self.tokens + self._uncertain_tokens + estimate > self._token_limit:
                raise VoyageError(
                    f"Stopped, because the next batch could take this run past "
                    f"{self._token_limit:,} tokens"
                )
            try:
                response = self._client.post(
                    URL,
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": VOYAGE_MODEL,
                        "input": texts,
                        "input_type": "document",
                        "output_dimension": DIMENSIONS,
                        # An error is better than a plot that is cut silently.
                        "truncation": False,
                    },
                )
            except httpx2.TimeoutException:
                problem = f"no answer within {TIMEOUT_SECONDS} seconds"
                self._uncertain_tokens += estimate
            except httpx2.HTTPError as error:
                raise VoyageError(without_key(f"Could not reach Voyage: {error}", key)) from None
            else:
                if response.is_success:
                    return self._read(response)
                problem = without_key(f"status {response.status_code}: {response.text}", key)
                if response.status_code >= 500:
                    self._uncertain_tokens += estimate
                elif response.status_code != 429:
                    raise VoyageError(f"Voyage refused the request, {problem}")

            # next() gives None when there are no pauses left.
            seconds = next(pauses, None)
            if seconds is None:
                raise VoyageError(f"Voyage failed {len(PAUSES) + 1} times, {problem}")
            self._pause(seconds)

    def _read(self, response: httpx2.Response) -> Answer:
        try:
            answer = Answer.model_validate_json(response.content)
        except ValidationError as error:
            raise VoyageError(f"Voyage gave an answer of an unknown form: {error}") from None
        self.tokens += answer.usage.total_tokens
        return answer


def without_key(text: str, key: str) -> str:
    """Hide the key, in case an error message repeats it."""
    return text.replace(key, "***")
