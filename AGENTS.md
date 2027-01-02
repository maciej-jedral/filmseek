# filmseek: agent briefing

Loaded into every session. It describes the current state only: update it at the end of every session that
changes what it says. The reasons live in `docs/adr/`, the plan in `docs/specs/`,
and ideas that nobody has agreed to build in `docs/ideas.md`.

## What this is

A Python project that searches about 42,000 films by meaning: FastAPI, Postgres with pgvector, and
embeddings made by Voyage for the films and by a local model for the queries. It is a learning and portfolio
project, independent of the owner's other projects. The first version is spec `docs/specs/0001-film-search.md`.
Spec `docs/specs/0002-judge-found-films.md` adds a second search test and saved results, and spec
`docs/specs/0003-results-page.md` a public page with those results, <https://maciej-jedral.github.io/filmseek/>. Spec
`docs/specs/0004-second-embedding-model.md` adds a second embedding model, `voyage-4-large`, and spec
`docs/specs/0005-claude-rerankers.md` measures Claude models that re-rank the results of hybrid search. All five are implemented.
Re-ranking is only an experiment: the API and the searches do not use it.
The default is hybrid search on whole plots with `voyage-4-large`, which passed the rule of spec 0004
(`docs/adr/0005-voyage-films-local-queries.md`). The first model, `BAAI/bge-small-en-v1.5`, stays as a setting and is still
measured. Chunking and the vector index exist only for the first model. Chunking (T7 of spec 0001) is built and
measured but not the default, because it raised semantic recall@10 by 0.04 and the rule asks for 0.05, and the
judges found no clear winner; only the search tests use it. The vector index (T8) is not kept either: it made
hybrid search 10% faster and the rule asks for 20%. `evaluate` builds it and removes it again.

## Code and commands

- `src/filmseek/`: `api.py` (FastAPI), `cli.py` (the `filmseek` command), `settings.py`, `films.py` (the film and
  its queries), and four folders:
  - `database/`: `connection.py`, `migrate.py`. A schema change is a new numbered SQL file in `database/migrations/`.
  - `loading/`: `download.py`, `corpus.py`, `cleaning.py`, `load.py`.
  - `search/`: `search.py` (the kinds of search), `embedder.py` (the first model, and the choice of a model),
    `voyage.py` (`voyage-4-large` through Voyage's API for films, `voyage-4-nano` on this machine for queries), `chunks.py`
    (splits long plots), `embed.py` (makes the embeddings of whole plots and of pieces), `tables.py` (the tables with
    embeddings; each model knows its own).
    It never imports from `evaluation/`.
  - `evaluation/`: `searches.py` lists what is measured: the models, their searches and the judged pairs. A search
    carries its own model; a name without a model, such as `hybrid`, always means `BAAI/bge-small-en-v1.5`,
    although it is no longer the default.
    `evaluate.py` measures; `results.py` saves the results. The judge-found-films test: `judge_found_films.py` compares
    searches and counts verdicts; `judging.py` writes the judges' packets and records their answers.
    `vector_index.py` builds the temporary vector indexes.
    `rerank.py` prepares and records the experiment of spec 0005 with Claude models.
- `evaluation/` at the top of the repo holds the data of both tests, not code. The queries are in
  `find-expected-films/queries.yaml` and `judge-found-films/queries.yaml`. Never reword them.
  It is also a website: `index.html` and plain JavaScript modules in `page/` show the saved results, without a framework
  or a build tool. Every number, and every sentence that names a winner, must come from the saved files. The page
  loads what `models.json` lists, and the re-rankers that `find-expected-films/results/reranked/index.json` lists. A new kind
  of search also needs a name and an explanation in `page/elements.js`, and a new re-ranker a name there.
- `docker compose run --rm --no-deps -p 127.0.0.1:8200:8200 app python -m http.server 8200 -d evaluation` serves that
  page on port 8200. A change under `evaluation/` that reaches `main` is published by
  `.github/workflows/pages.yml`.
- `docker compose up --build` migrates the database and serves the API on port 8100, reloading on changes.
- `docker compose run --rm app filmseek load` downloads the corpus to `data/` once and loads the films.
- `docker compose run --rm app filmseek embed` makes the missing embeddings of the model in
  `FILMSEEK_EMBEDDING_MODEL`: `voyage-4-large` (the default) or `BAAI/bge-small-en-v1.5`. `--limit N` embeds at most N films.
  Voyage needs `FILMSEEK_VOYAGE_API_KEY`, and a run stops before 25 million tokens. Both settings can stand in `.env`, which
  Git ignores. Never print the key. Tests use a fake embedder and a fake Voyage server. Embedding with the real one sends
  data and can cost money, so ask the owner first.
- `docker compose run --rm app filmseek evaluate` measures every kind of search with every model in
  `searches.py`, whatever `FILMSEEK_EMBEDDING_MODEL` says. Never reword a query or change its expected films.
  `evaluate --save` needs all embeddings of every model and rewrites all files: one per kind of search in
  `evaluation/find-expected-films/results/<model>/`, and one per pair of searches in
  `evaluation/judge-found-films/results/<model>/`. Keyword search uses no model, so its one file is
  `evaluation/find-expected-films/results/keyword.json`. Comparisons between two models go to
  `evaluation/judge-found-films/results/across-models/`. `evaluation/models.json` lists the saved models, with their
  searches and pairs.
  Each step that changes the search saves again and lists a new file in `evaluation/README.md`.
- `docker compose run --rm app filmseek judge-found-films prepare` and `record` are steps of the judging, which
  `evaluation/README.md` describes. Only `record` writes `judge-answers.yaml`; never edit it by hand.
- `docker compose run --rm app filmseek rerank prepare` and `record` are steps of the experiment with re-rankers, which
  `evaluation/README.md` describes. Its agents are defined in `.claude/agents/reranker.md`.
- Checks, the same as in CI, each after `docker compose run --rm app`: `ruff check`, `ruff format --check`,
  `pyright`, `pytest`. Tests use their own database, `filmseek_test`, which they drop and recreate.
- After changing dependencies in `pyproject.toml`, run `docker compose run --rm app uv lock`, then
  `docker compose build app`.

## Explain as you build

The owner is an experienced PHP/Symfony developer who is new to Python, embeddings and vector search. The
agent writes the code; the owner learns by reading it and asking questions.

- One PR per build step, small enough to read in one sitting.
- End each step with a **tour** in the chat: which files to read and in what order, which Python ideas are
  new and what they compare to in PHP or Symfony, how the search concept of this step works, and 2-3
  questions that check understanding. Wait for the owner's questions before starting the next step.
- Prefer plain, idiomatic Python over clever Python. A comment explains why, not what.

## Rules for agents

- **Grill, spec, confirm, build.** Anything non-trivial starts with a grilling and a spec that the owner
  accepts (`docs/specs/README.md`). Spec and build happen in separate sessions.
- **Respect deferrals.** What a spec lists under Non-goals stays out entirely.
- **Decisions that last get an ADR** (`docs/adr/README.md`). Read the relevant one before changing one.
- **Nothing runs on the host.** Python, `uv` and the tools run in Docker.
- **Work on a branch and open a PR.** The owner merges in the browser.
- **Never commit the film data.** It has its own licence and is downloaded by a command.
