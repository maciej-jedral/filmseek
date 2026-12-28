# filmseek

Search films by meaning: describe a plot in your own words and find the film. A learning and portfolio
project in Python, comparing keyword, semantic and hybrid search over about 42,000 film plots.

Status: in progress. Keyword and semantic search work; hybrid search is not built yet. The first version is described in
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

Now search: <http://localhost:8100/search?q=a+man+relives+the+same+day+over+and+over>. Add `&mode=keyword` to
search by words instead; that works without embeddings.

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
