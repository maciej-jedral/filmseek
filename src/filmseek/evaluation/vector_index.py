"""Vector indexes that exist only while the searches are measured."""

from collections.abc import Generator
from contextlib import contextmanager

import psycopg


@contextmanager
def temporary_indexes(connection: psycopg.Connection) -> Generator[None]:
    """Build a vector index on whole plots and one on pieces, and remove them after the block.

    They are built in a transaction that is always rolled back. So they never stay behind, not even
    after a crash, and no other connection sees them.
    """
    with connection.transaction(force_rollback=True):
        # Building is much faster while the whole index fits in this memory.
        connection.execute("SET LOCAL maintenance_work_mem = '256MB'")
        connection.execute("SET LOCAL max_parallel_maintenance_workers = 3")
        # HNSW links every vector to some near ones. A search walks along the links towards the
        # query instead of looking at every vector. vector_cosine_ops makes the index fit <=>.
        connection.execute("""
            CREATE INDEX film_embeddings_nearest
            ON film_embeddings USING hnsw (embedding vector_cosine_ops)
        """)
        connection.execute("""
            CREATE INDEX film_chunk_embeddings_nearest
            ON film_chunk_embeddings USING hnsw (embedding vector_cosine_ops)
        """)
        yield
