# filmseek

Search films by meaning: describe a plot in your own words and find the film. A learning and portfolio
project in Python, comparing keyword, semantic and hybrid search over about 42,000 film plots.

Status: in progress. Keyword, semantic and hybrid search work. The first version is described in
[spec 0001](docs/specs/0001-film-search.md), whose task list shows what is done.

## Running it

You need only Docker.

```sh
docker compose up --build
```

This prepares the database and starts the API: <http://localhost:8100/health> says whether it works, and
<http://localhost:8100/docs> lists what it offers. Postgres is on port 5442.

Then download the films (48 MB, once) and load them:

```sh
docker compose run --rm app filmseek load
```

Then make the embeddings that search by meaning needs. This can take a few hours on a laptop
CPU. You can stop it at any time; the next run continues where it stopped.

```sh
docker compose run --rm app filmseek embed
```

Now search: <http://localhost:8100/search?q=toys+come+alive+when+their+owner+leaves+the+room>. This is hybrid search,
which merges the results by keyword and by meaning. Add `&mode=keyword` or `&mode=semantic` to use only one of them.
Keyword search works without embeddings.

## Which search is best?

Two tests compare the searches, each with its own 30 queries: descriptions of a plot, exact names, and themes.

- **Find expected films:** each query has a fixed list of films that a good search should return. Recall@10 is the share
  of them in the top ten. MRR@10 shows how high the first one is.
- **Judge found films:** an LLM reads the top tens of two searches, without knowing which search made which, and picks
  the better one. It judges twice, with the two lists swapped, and a search wins only if it is picked both times.

The first test:

| Search | Recall@10 | MRR@10 | Median time |
|---|---|---|---|
| keyword | 0.29 | 0.20 | 237 ms |
| semantic | 0.23 | 0.25 | 120 ms |
| **hybrid** (the default) | 0.36 | 0.29 | 405 ms |
| semantic, chunked | 0.27 | 0.26 | 150 ms |
| hybrid, chunked | 0.40 | 0.31 | 406 ms |

The second test:

| Pair | First wins | Second wins | Ties | Result |
|---|---|---|---|---|
| keyword against semantic | 4 | 14 | 12 | semantic is better |
| keyword against hybrid | 4 | 16 | 10 | hybrid is better |
| semantic against hybrid | 8 | 7 | 15 | no clear winner |
| semantic against semantic, chunked | 2 | 2 | 26 | no clear winner |
| hybrid against hybrid, chunked | 1 | 3 | 26 | no clear winner |
| semantic, chunked against hybrid, chunked | 8 | 8 | 14 | no clear winner |

Semantic and hybrid search are both clearly better than keyword search in the second test; between the two there is no
clear winner. Hybrid is the default because it also finds more expected films than either, mainly because it is better
at exact names. It is slower than keyword or semantic search alone, and it needs the embeddings.

**Chunking helped a little.** The model reads only the start of a long plot, and 28% of the plots are too long for it. The
chunked searches split those into overlapping pieces, and a film ranks by its best piece. Semantic search then
found expected films for two more queries, and hybrid search for one more. That is less than the gain we had asked for
before measuring, so the default still uses whole plots. In the second test, chunking made no clear difference: 26 of
the 30 queries are ties, for semantic and for hybrid search.

**A vector index helped too little.** Semantic search compares the query with every film. An index (HNSW) looks at only a
part of them, which is faster but can miss some:

| Search | Exact | With the index | Change | Same top ten |
|---|---|---|---|---|
| semantic | 120 ms | 102 ms | -15% | 97% |
| **hybrid** (the default) | 405 ms | 367 ms | -10% | 98% |
| semantic, chunked | 150 ms | 105 ms | -30% | 98% |
| hybrid, chunked | 406 ms | 372 ms | -8% | 97% |

Before measuring, we had asked for 20% less time on the default search, so the API stays exact. Comparing 42,000 vectors is
already fast, and hybrid search spends most of its time on the keyword part.

An LLM found the expected films and picked the better results, no person has checked all of that, and 30 queries show only
large differences. [The search tests](evaluation/README.md) has the details, the limits and every verdict.

To measure the searches yourself:

```sh
docker compose run --rm app filmseek evaluate
```

This runs the first test and counts the saved verdicts of the second. Add `--save` to keep the results as files in
[`evaluation/`](evaluation). New verdicts need [a Claude Code session](evaluation/README.md#running-the-judging).

The checks that CI runs:

```sh
docker compose run --rm app ruff check
docker compose run --rm app ruff format --check
docker compose run --rm app pyright
docker compose run --rm app pytest
```

## Data

Film plots and metadata come from the [CMU Movie Summary Corpus](https://www.cs.cmu.edu/~ark/personas/)
(David Bamman, Brendan O'Connor and Noah Smith, "Learning Latent Personas of Film Characters", ACL 2013),
extracted from Wikipedia and Freebase in 2012 and released under a Creative Commons Attribution-ShareAlike
License. The data is not part of this repo. The code is MIT-licensed.
