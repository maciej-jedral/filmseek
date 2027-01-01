import math

from filmseek.evaluation.searches import UNNAMED_MODEL
from filmseek.search.tables import EmbeddingTable

TOPICS = [
    {"sea", "seal", "lighthouse", "ocean"},
    {"snow", "winter"},
    {"thief", "policeman", "crime"},
]


class FakeEmbedder:
    """Knows a few topics instead of a language, so tests need no model.

    A vector counts the words of each topic. "ocean" is therefore close to a text about a seal,
    although they share no word.
    """

    max_tokens = 510
    table: EmbeddingTable = "film_embeddings"

    def __init__(self, model: str = UNNAMED_MODEL, topics: list[set[str]] = TOPICS) -> None:
        self.model = model
        self.topics = topics
        self.texts: list[str] = []

    def count_tokens(self, words: list[str]) -> list[int]:
        return [1 for _ in words]

    def embed_query(self, query: str) -> list[float]:
        return self._embed(query)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.texts += texts
        return [self._embed(text) for text in texts]

    def _embed(self, text: str) -> list[float]:
        words = [word.strip(".,").lower() for word in text.split()]
        counts = [float(sum(word in topic for word in words)) for topic in self.topics]
        # The last number stands for "anything else", so that no vector is all zeros.
        vector = [*counts, 0.1] + [0.0] * (384 - len(self.topics) - 1)
        length = math.hypot(*vector)
        return [number / length for number in vector]
