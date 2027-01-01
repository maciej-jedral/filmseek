# 0002. Embedding model runs locally

- **Status:** Superseded by [0005](0005-voyage-films-local-queries.md)
- **Date:** 2026-12-28

## Context

Semantic search needs a model that turns text into vectors: once for every plot, and again for every query.
The project should cost nothing to run and show how the pieces work. Searches are in English only.

## Decision

`BAAI/bge-small-en-v1.5` runs on the CPU inside the application, through `sentence-transformers`. It
gives 384 numbers per text, reads at most 512 tokens and is MIT-licensed. The model name is a setting. The
model file is downloaded and cached, never committed.

## Alternatives considered

- **A paid API such as OpenAI's** — nothing to host, but every search depends on an outside service, and the
  model stays a black box.
- **`all-MiniLM-L6-v2`** — smaller and faster, but older and reads less text.
- **`granite-embedding-small-english-r2`** — reads whole plots, which would hide the chunking problem this
  project wants to learn from. A candidate for a later comparison.

## Consequences

- The application needs memory for the model, so a future release needs a bigger server than a plain API.
- Plots and queries must be embedded by the same model. Changing it means embedding every plot again.
- Text past 512 tokens is ignored unless long plots are split.
