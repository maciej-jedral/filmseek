# 0005. Films are embedded by Voyage, queries on this machine

- **Status:** Accepted
- **Date:** 2027-01-01

## Context

With `BAAI/bge-small-en-v1.5`, no search found any expected film for the plot descriptions of the first test. The model is
small and reads only the start of long plots. Much stronger models are too slow for 41,892 films on a laptop CPU.

[Spec 0004](../specs/0004-second-embedding-model.md) set a rule before measuring. For hybrid search, a new model had to raise
recall@10 by 0.05, not lose clearly to the old one in the judges' eyes, and take at most 700 ms. It passed:

| Hybrid search | `bge-small-en-v1.5` | `voyage-4-large` |
|---|---|---|
| Recall@10 | 0.364 | 0.447 |
| Queries won, of 30 | 4 | 11 (no clear winner) |
| Median time | 383 ms | 525 ms |

Two earlier runs took 735 and 763 ms, while other programs were using the laptop. The run that decided was made with them
closed, and it was agreed beforehand that it would count whatever it showed.

## Decision

`voyage-4-large` is the default model. Voyage's API embeds the films, once. `voyage-4-nano`, an open model in the same vector
space, embeds the queries on the CPU inside the application. `BAAI/bge-small-en-v1.5` stays available through the setting
`FILMSEEK_EMBEDDING_MODEL`. This replaces [ADR 0002](0002-local-embedding-model.md).

## Alternatives considered

- **Keep `bge-small-en-v1.5`** — faster, and needs no account, but it finds fewer of the expected films.
- **A stronger model that is fully local** — 8 to 34 hours of embedding on the laptop.
- **Queries through an API too** — every search would depend on an outside service.

## Consequences

- Searching stays local, free and without a key. Only the plots, which are public, are sent to Voyage.
- Embedding the films needs a Voyage account and a key. Without them, the old model is one setting away.
- If Voyage withdraws the large model, existing embeddings keep working, but new films cannot be added. Moving to
  another model means embedding every film again.
- Hybrid search is about 140 ms slower, mostly because the query model is bigger. On a busy laptop it can take longer than
  700 ms.
- The query model runs code from its own repository, so its version is pinned. Read the new code before changing it.
