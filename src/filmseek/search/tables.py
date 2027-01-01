"""The tables that hold embeddings."""

from typing import Literal

# Whole plots, plots in pieces, and whole plots of models with longer vectors. Only these names can
# end up in a query, so building SQL with one is safe; the type checker refuses any other text.
type EmbeddingTable = Literal["film_embeddings", "film_chunk_embeddings", "film_embeddings_1024"]

# The type of each table's vectors. A query's vector needs the same one.
VECTOR_TYPES: dict[EmbeddingTable, Literal["vector", "halfvec"]] = {
    "film_embeddings": "vector",
    "film_chunk_embeddings": "vector",
    "film_embeddings_1024": "halfvec",
}
