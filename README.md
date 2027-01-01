# filmseek

Search films by meaning: describe a plot in your own words and find the film. A learning and portfolio
project in Python, comparing keyword, semantic and hybrid search over about 42,000 film plots.

For example, these are the first five films for "toys come alive when their owner leaves the room":

| | Keyword | Semantic | Hybrid |
|---|---|---|---|
| 1 | Demonic Toys: Personal Demons | Toy Story 3 | Tin Toy |
| 2 | Demonic Toys | Tin Toy | Toy Story |
| 3 | Come Come Come Upward | Toy Story 2 | Demonic Toys |
| 4 | Toy Story | Toy Story | Toy Story 3 |
| 5 | Tin Toy | The Toy that Saved Christmas | Toy Story 2 |

It does not always go this well: [the tests below](#which-search-is-best) show where the searches fail.

## How it works

- **Keyword search** finds plots that share words with the query, using the full-text search of Postgres. It does not
  know that a rare word says more than a common one, because Postgres does not weigh that.
- **Semantic search** compares meanings. A small model (`bge-small-en-v1.5`) turns every plot into an embedding, a list of
  384 numbers, and does the same with the query. The films whose numbers are closest to the query's come first.
- **Hybrid search** takes the best 100 films of each and merges the two lists by position (reciprocal rank fusion). A
  film that is high in both lists comes out on top.

It is built with Python, FastAPI, and Postgres with the pgvector extension. The model runs on your own CPU, so
searching needs no paid service. The reasons for these choices are in [the decision records](docs/adr), and the plan
is in [spec 0001](docs/specs/0001-film-search.md).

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

Recall@10 again, for each kind of query:

| Search | Plot descriptions | Exact names | Themes |
|---|---|---|---|
| keyword | 0.00 | 0.82 | 0.05 |
| semantic | 0.00 | 0.47 | 0.22 |
| **hybrid** (the default) | 0.00 | 0.90 | 0.19 |
| semantic, chunked | 0.00 | 0.57 | 0.24 |
| hybrid, chunked | 0.00 | 1.00 | 0.19 |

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

### What was learned

- **Describing a plot in other words is still unsolved.** No search found any expected film for those ten queries, which
  avoid the plot's own words on purpose. Chunking did not change that, so text that the model never read is not the main
  reason. [Ideas for later](docs/ideas.md) lists what could be tried next.
- **Keyword and semantic search are better at different things:** keyword search at exact names, and semantic search at
  themes. Hybrid search is good at names and nearly as good as semantic search at themes, though no search finds most of
  the expected films there.
- **The usual improvements have to earn their place.** Chunking and a vector index are common advice, but with these films
  and this model neither gained enough. Setting the limits before measuring made it easy to leave them out.
- **One test is not enough.** Keyword search finds more expected films than semantic search, but the judge
  prefers the results of semantic search.
- **Measuring time is easy to get wrong.** An earlier run showed the index saving 26% on hybrid search, because the laptop
  was busy during part of it. Once the searches took turns on each query, it was 10%.

### Measuring it yourself

```sh
docker compose run --rm app filmseek evaluate
```

This runs the first test and counts the saved verdicts of the second. Add `--save` to keep the results as files in
[`evaluation/`](evaluation). New verdicts need [a Claude Code session](evaluation/README.md#running-the-judging).

## Checks

CI runs these on every pull request:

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
