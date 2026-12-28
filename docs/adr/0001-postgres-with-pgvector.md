# 0001. Postgres with pgvector

- **Status:** Accepted
- **Date:** 2026-12-28

## Context

Every film needs its text, its metadata and one or more vectors stored, and must be searchable by keyword
and by vector. There are about 42,000 films. The owner knows Postgres and is new to vector search.

## Decision

One Postgres database holds everything. The pgvector extension stores and compares the vectors; Postgres's
own full-text search does keyword search.

## Alternatives considered

- **Qdrant, or another dedicated vector database** — a second store to keep in step with the film data and
  a new API to learn, for a scale Postgres handles easily. A possible later comparison.
- **Vectors in memory with NumPy** — enough for this size, but teaches nothing about databases or indexes.

## Consequences

- Keyword, vector and hybrid search are SQL over the same tables.
- A vector column that is to be indexed has a fixed length, so a model with another vector length needs a
  migration.
