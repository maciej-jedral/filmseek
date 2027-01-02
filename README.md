# filmseek

Search films by meaning: describe a plot in your own words and find the film. A learning and portfolio
project in Python, comparing keyword, semantic and hybrid search over about 42,000 film plots.

**[See which search works best](https://maciej-jedral.github.io/filmseek/)**: a page with charts, and every query with the films that each search found.

## How it works

- **Keyword search** finds plots that share words with the query, using the full-text search of Postgres. It does not
  know that a rare word says more than a common one, because Postgres does not weigh that.
- **Semantic search** compares meanings. A model turns every plot into an embedding, a list of 1,024 numbers, and a smaller
  model does the same with the query. The films whose numbers are closest to the query's come first.
- **Hybrid search** takes the best 100 films of each and merges the two lists by position (reciprocal rank fusion). A
  film that is high in both lists comes out on top.

It is built with Python, FastAPI, and Postgres with the pgvector extension. Voyage AI's large model
(`voyage-4-large`) embeds the films once, through an API. Queries are embedded on your own CPU by its small open model
(`voyage-4-nano`), so searching needs no key and no paid service. An older model that does everything locally is
[one setting away](#choosing-the-model). The reasons for these choices are in [the decision records](docs/adr), and the plan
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

Then [choose a model](#choosing-the-model) and make the embeddings that search by meaning needs. You can stop it at any
time; the next run continues where it stopped.

```sh
docker compose run --rm app filmseek embed
```

Now search: <http://localhost:8100/search?q=toys+come+alive+when+their+owner+leaves+the+room>. This is hybrid search,
which merges the results by keyword and by meaning. Add `&mode=keyword` or `&mode=semantic` to use only one of them.
Keyword search works without embeddings. The first search by meaning downloads the model for queries.

### Choosing the model

| | `voyage-4-large` (the default) | `BAAI/bge-small-en-v1.5` |
|---|---|---|
| Who embeds the films | Voyage AI, through its API | your own CPU, in a few hours |
| What it needs | an account and a key | nothing |
| What it costs | nothing within Voyage's 200 million free tokens; the films take about 17 million | nothing |
| Who embeds the queries | your own CPU | your own CPU |
| Expected films found by hybrid search | 0.45 | 0.36 |

**For `voyage-4-large`**, make an API key at [Voyage AI](https://www.voyageai.com/) and put it in a file named `.env`, which
Git ignores:

```sh
FILMSEEK_VOYAGE_API_KEY=your-key
```

Without a payment method on the account, its rate limits are probably too low for `embed`. With one, tokens past the free ones
are billed, so a run stops before 25 million. The plots, which are public, are sent to Voyage; your queries are not. To
try it on a few films first, use `embed --limit 200`.

**For `BAAI/bge-small-en-v1.5`**, put this in `.env` instead, before you run `embed`:

```sh
FILMSEEK_EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
```

You can embed with both and switch at any time: change the setting and run `docker compose up` again.

## Which search is best?

Two tests compare the searches, each with its own 30 queries: descriptions of a plot, exact names, and themes.

- **Find expected films:** each query has a fixed list of films that a good search should return. Recall@10 is the share
  of them in the top ten. MRR@10 shows how high the first one is.
- **Judge found films:** an LLM reads the top tens of two searches, without knowing which search made which, and picks
  the better one. It judges twice, with the two lists swapped, and a search wins only if it is picked both times.

The first test, with both models. The chunked searches split long plots into pieces, because `bge-small-en-v1.5` reads only the
start of a long text; `voyage-4-large` reads every plot whole:

| Search | Model | Recall@10 | MRR@10 | Median time |
|---|---|---|---|---|
| keyword | none | 0.29 | 0.20 | 203 ms |
| semantic | `bge-small-en-v1.5` | 0.23 | 0.25 | 153 ms |
| hybrid | `bge-small-en-v1.5` | 0.36 | 0.29 | 383 ms |
| semantic, chunked | `bge-small-en-v1.5` | 0.27 | 0.26 | 191 ms |
| hybrid, chunked | `bge-small-en-v1.5` | 0.40 | 0.31 | 428 ms |
| semantic | `voyage-4-large` | 0.43 | 0.40 | 280 ms |
| **hybrid** (the default) | `voyage-4-large` | 0.45 | 0.34 | 525 ms |
| hybrid, re-ranked by Haiku 5.5 | `voyage-4-large` | 0.79 | 0.83 | about 10 s |
| hybrid, re-ranked by Sonnet 5.6 | `voyage-4-large` | 0.79 | 0.83 | about 5 s |
| hybrid, re-ranked by Opus 5.6 | `voyage-4-large` | 0.79 | 0.83 | about 4 s |

**Why hybrid search:** in the second test, with `bge-small-en-v1.5`, semantic and hybrid search are both clearly better than
keyword search, and between the two there is no clear winner. Hybrid search also finds more expected films than either,
mainly because it is better at exact names. It is slower than either alone. With `voyage-4-large`, its lead over
semantic search is small, and
the judge has not compared the two.

**Why `voyage-4-large`:** it passed a [rule](docs/specs/0004-second-embedding-model.md) that was set before measuring.
Hybrid search
with it finds 0.08 more of the expected films (at least 0.05 was needed), the judge does not clearly prefer the old
model (the new one
won 11 queries, the old one 4, and 15 were ties), and it takes 525 ms (at most 700 was allowed).

**Re-ranking was only measured**, and is not built into the search. A Claude model reads the first 100 films of hybrid search and
picks the best ten. It finds many more expected films, but would take an estimated 4 to 10 seconds, and [the test may favour
it](evaluation/README.md#with-re-ranking), because Claude also made the list of expected films.

An LLM found the expected films and picked the better results, no person has checked all of that, and 30 queries show only
large differences. [The results page](https://maciej-jedral.github.io/filmseek/) shows both tests in full, and [the search tests](evaluation/README.md) explains
how they work and what their limits are.

### What was learned

- **The model matters more than the tricks around it.** Changing the model raised the recall of semantic search from 0.23 to 0.43;
  splitting long plots into pieces raised it to 0.27.
- **Describing a plot in other words is still mostly unsolved.** Those ten queries avoid the plot's own words on purpose.
  With `bge-small-en-v1.5`, no search found any expected film for them, with or without pieces. `voyage-4-large` is the
  first to find some, for two of the ten. [Ideas for later](docs/ideas.md) lists what could be tried next.
- **Keyword and semantic search are better at different things:** keyword search at exact names, and semantic search at
  themes. Hybrid search gets the names, but with `voyage-4-large` keyword search pulls it down at themes: it finds 0.29 of the
  expected films there, and semantic search alone 0.49.
- **The right film is often found, but too low.** The first 100 films of hybrid search have 0.79 of the expected films, and its
  top ten only 0.45. Each of three Claude models moved all of those into the top ten, so here the smallest did as well as the largest.
- **The usual improvements have to earn their place.** Chunking and a vector index are common advice, but with these films
  and `bge-small-en-v1.5` neither gained enough: [pieces](evaluation/README.md#whole-plots-or-pieces) found a few more expected
  films, and [the index](evaluation/README.md#with-a-vector-index) saved 10% of the time. Setting the limits before
  measuring made it easy to leave them out.
- **One test is not enough.** Keyword search finds more expected films than semantic search, but the judge
  prefers the results of semantic search.
- **Measuring time is easy to get wrong.** An earlier run showed the index saving 26% on hybrid search, because the laptop
  was busy during part of it. Once the searches took turns on each query, it was 10%. And hybrid search with `voyage-4-large`
  took 763 ms while other programs were running, but 525 ms once they were closed.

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
