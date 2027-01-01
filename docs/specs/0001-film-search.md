# 0001. Film search: keyword, semantic and hybrid

- **Status:** Implemented
- **Date:** 2026-12-28
- **Implemented in:** [#1](https://github.com/maciej-jedral/filmseek/pull/1), [#2](https://github.com/maciej-jedral/filmseek/pull/2), [#3](https://github.com/maciej-jedral/filmseek/pull/3), [#4](https://github.com/maciej-jedral/filmseek/pull/4),
  [#5](https://github.com/maciej-jedral/filmseek/pull/5), [#9](https://github.com/maciej-jedral/filmseek/pull/9), [#18](https://github.com/maciej-jedral/filmseek/pull/18), [#21](https://github.com/maciej-jedral/filmseek/pull/21),
  [#22](https://github.com/maciej-jedral/filmseek/pull/22)

## Problem

The owner wants to learn Python, embeddings and vector search by building something real, and to show the
result as a portfolio project. Finding a film from a half-remembered plot suits this: keyword search often
fails at it, and anyone who watches films can judge the results.

## Goals

- Search about 42,000 films by keyword, by meaning, and by both together, through an API.
- Measure which kind of search works best, and report the numbers.
- Code that is small, typed and tested, and that a Python beginner can follow step by step.

## Non-goals

- Public deployment.
- An LLM that answers questions from the results (RAG).
- A search page; the API page that FastAPI generates is the interface.
- Queries in languages other than English.
- Qdrant, paid APIs, and a comparison of several embedding models.
- Filters by year or genre, accounts, rate limits.

## Requirements

**Data**

- **R1.** One command downloads the corpus, checks its SHA-256 and loads the films. Running it again neither
  downloads the archive again nor creates duplicates. A failed download or a wrong checksum stops it before
  anything is loaded, leaves no file behind and names the cause; the next run downloads again.
- **R2.** A film is loaded when it has both a plot and metadata, and its cleaned plot has at least 20 words.
  The command prints how many films it loaded and how many it skipped, by reason.
- **R3.** Cleaned plots contain no `{{`, `}}`, `[[`, `]]`, `<ref>` tags or HTML entities.
- **R4.** A release year outside 1888-2014 is stored as unknown.

**Search**

- **R5.** `GET /search?q=…&mode=keyword|semantic|hybrid&limit=…` returns films, best first, each at most once,
  with id, title, year, genres, the first 200 characters of the plot, and a score. Unknown year is `null`.
  `mode` defaults as set out under Choosing defaults; `limit` is 1-50, default 10.
- **R6.** `q` is trimmed and must then be 1-500 characters. A bad `q`, `mode` or `limit` gives a 422. A search
  with no matches gives a 200 with an empty list.
- **R7.** `GET /films/{id}` returns one film with its full plot, or a 404.
- **R8.** Semantic and hybrid search return a 503 with a clear message while any loaded film has no
  embedding from the configured model in the table the API searches. Keyword search still works.
- **R9.** `GET /health` returns 200 when the database answers and 503 when it does not.

**Embeddings**

- **R10.** One command embeds every film that has no embedding from the configured model. If interrupted, it
  continues where it stopped. It shows progress.
- **R11.** Loading a film whose title or plot changed removes its embeddings, so R10 makes new ones.

**Measuring**

- **R12.** One command runs every test query through every kind of search and prints, overall and per category:
  recall@10, MRR@10, precision@10, and the median response time. It also prints the queries where an expected film
  was missed.
  From T7 it covers semantic and hybrid with whole plots and with chunks, and from T8 exact search against the
  index. Every variant stays runnable here after a default is chosen.
- **R13.** The README reports those numbers for every kind of search, with and without chunking, and for exact
  search against the vector index.

## Design

**Shape.** One Python 3.13 package, `src/filmseek/`, with a command line (`filmseek migrate | load | embed |
evaluate`) and a FastAPI app over the same code. Search functions take a database connection and, where
needed, an embedder, so tests can pass a fake one.

**Docker Compose.** Two services: `db` (the pgvector image, Postgres 18) and `app` (Python with the CPU-only
build of PyTorch). The API is on host port 8100 and Postgres on 5442, clear of common defaults. Volumes keep
the database, the downloaded data (`data/`, git-ignored) and the model cache.

**Source data.** `MovieSummaries.tar.gz` (48 MB) from `https://www.cs.cmu.edu/~ark/personas/data/`, SHA-256
`6c3bd3d42046c4b87e2267f2e2599ba6f651b8ad23a8998237c3d2bb338ac559`. Measured on 2026-12-28:

| | |
|---|---|
| Films with a plot | 42,306 |
| …that also have metadata | 42,207 |
| Plots under 20 words, before cleaning | 298 |
| Words per plot: median / 90th percentile / longest | 187 / 740 / 4,929 |
| Plots of 400 words or more, roughly the model's limit | about 28% |
| Plots with leftover `{{` / `[[` | 3,702 / 4,293 |
| …where a `{{` / `[[` never closes | 189 / nearly all |
| Films without a release date / without a genre | 2,618 / 411 |

Only `plot_summaries.txt` and `movie.metadata.tsv` are used. The two join on the Wikipedia movie ID, which is
the film's id. Genres are the names from the metadata's JSON column.

**Cleaning**, in this order: decode HTML entities; remove closed templates (innermost first) and closed
`<ref>` tags with their content; for `[[File:` and `[[Image:`, remove the file name and its options up to the
last `|`; turn closed links into their label, or their target when there is none; then remove any marker left
over and keep the text around it. In this corpus the closing `]]` is usually missing, as in `Bhavani ([[Sneha ,
an honest police officer`, so text after an unclosed marker is never deleted. A few plots keep some citation
text as a result; that is accepted.

**Tables.** `films` (id, title, year, genres, plot, and a generated full-text column with the title weighted
above the plot). `film_embeddings` (film id, model, `vector(384)`; unique per film and model).
`film_chunk_embeddings` (the same plus the chunk's position), added with chunking.

**Keyword search.** Postgres full-text search with the English configuration. The query's words are joined
with OR, because requiring every word would return almost nothing for a sentence-long query. Results are ranked
by `ts_rank` with normalisation 1, which mildly corrects for plot length; without it, long plots win by
containing more words. Postgres does not weigh rare words above common ones, and the README says so.

**Semantic search.** The text embedded for a film is its title, a newline and its plot. Vectors are
normalised and compared by cosine distance. The query, and only the query, gets the prefix the model's
authors recommend: `Represent this sentence for searching relevant passages: `. Search is exact, comparing
the query with every film, until the index step.

**Hybrid search.** Take the top 100 of each kind and merge them by reciprocal rank fusion: a film scores the
sum of `1 / (60 + rank)` over the lists it appears in. It uses positions, not scores, because the two kinds
of score are not comparable. Ties are broken by film id, in every mode.

**Test queries.** `evaluation/find-expected-films/queries.yaml`: about 30 queries, each with a category and the ids of one or
more expected films. Three categories of about ten: plot descriptions that avoid the plot's own words, exact
names or terms, and themes or moods. The agent drafts them; the owner corrects and accepts them before any
scores are looked at. The wording of the queries never changes after that. `evaluation/README.md`
describes the test and the reasons behind it.

**Expected films.** The agent finds them by reading and text-searching the raw plots with many different words, not
with the project's own search. The owner accepts the list, and then it is frozen. The first version was made before
any scores were seen; the more thorough second one was made after. Films the agent knows only from search results do
not go in.

**Measures.** Recall@10 is the share of a query's expected films found in the top 10; a query with more than
ten expected films counts as having ten, because no search could find more. MRR@10 averages `1 / position` of
the first expected film, or 0 if there is none in the top 10. Precision@10 is the share of the top 10 that is
expected. It compares kinds of search only: a query that one film fits cannot score above 0.1.
All are averaged over queries.

**Chunking.** Plots that do not fit the model are split into pieces as long as the model can read,
overlapping by 50 tokens, each starting with the title; a film that fits gets one piece. The first piece is what the
model reads of the whole plot, so its embedding is copied. Pieces of 400 tokens were tried first: they lowered semantic
recall@10 from 0.23 to 0.20, partly because the first piece was shorter than what whole-plot search reads. A film ranks by its best piece. `embed` fills
both tables and writes a film's pieces in one transaction.

**Vector index.** An HNSW index on whole plots, which the API searches, and another on the pieces, so that the effect
on both is measured. The second one costs under 20 seconds of building and no new embeddings. With it on, semantic search still returns
`limit` different films and hybrid still gets 100. pgvector's defaults return about 40 rows, and several can be
pieces of one film, so `hnsw.ef_search` and iterative scan are set to suit, and the settings are reported.
`evaluate` compares both ways of searching; if the index is not kept, it creates and removes it itself.

**Choosing defaults.** Fixed before measuring, so that noise does not decide:

- `mode` is keyword in T3 and semantic in T4. From T5 it is keyword, which had the highest recall@10. After T6
  the owner picked hybrid from both search tests, as [spec 0002](0002-judge-found-films.md) describes, and may choose
  again after T7.
- Chunking becomes the default only if it raises semantic recall@10 by at least 0.05.
- The index is kept only if it cuts the median total time by at least 20% and returns at least 95% of exact
  search's top 10. Both are measured on the default search, which is hybrid on whole plots.

Times are taken after a warm-up query. All the searches run one query before the next one starts, so that a busy
computer slows them all. The times are reported with embedding the query and searching the database shown separately.

**Tests and CI.** Tests run against a real Postgres with about 20 invented films and a fake embedder that
returns fixed vectors, so CI downloads neither the corpus nor the model. Quality is measured by `evaluate`,
locally.

## Decisions

- **Postgres with pgvector** — ADR 0001.
- **`bge-small-en-v1.5`, run locally** — ADR 0002.
- **Plain SQL** — ADR 0003.
- **Docker and strict tooling** — ADR 0004.
- **CMU corpus, films up to 2012** — clear licence, one download, enough films. TMDB is more current, but its
  terms restrict use with AI.
- **Measure before improving** — test queries come before hybrid, chunking and the index, so each of those is
  judged by numbers.
- **One list of expected films** — it does not depend on our searches, but misses good films. A second list, with the
  fitting films that the searches found, was tried and removed: of 978 judged films only 3 fitted, and the order of
  the searches stayed the same.
- **About 30 queries** — enough to see large differences and small enough to check by hand. The README says
  that small differences prove nothing at this size.

## Verification

- R1, R2, R4: run `load` twice and compare the counts; tests cover a failed download followed by a good one, a
  bad checksum, skipped films and odd years.
- R3: tests on real examples of each kind of markup, and a query on the loaded data that finds none left.
- R5-R9: API tests, including an empty result, bad input, missing embeddings, a stopped database, and
  `limit=50` with several pieces per film.
- R10, R11: tests that interrupt and resume, and that change a plot.
- R12: tests of each measure, including a query with more than ten expected films.
- R12, R13: run `evaluate`; the README's numbers match its output.

## Tasks

One PR each, ending with the tour described in `AGENTS.md`.

- [x] T1. Skeleton: Compose, `uv` project, `ruff`, `pyright`, `pytest`, GitHub Actions, migrations command,
      `GET /health` (R9). The owner approves creating the public GitHub repo first.
- [x] T2. Download, clean and load the films; `GET /films/{id}` (R1-R4, R7).
- [x] T3. Keyword search (R5, R6).
- [x] T4. Embeddings and semantic search. Time a sample before the full run (R8, R10, R11).
- [x] T5. Test queries, checked by the owner, the expected films, and `evaluate` (R12).
- [x] T6. Hybrid search, measured, the results saved with `evaluate --save`.
- [x] T7. Chunking, measured, the results saved. It raised semantic recall@10 from 0.23 to 0.27, less than the 0.05
      asked for, so it is not the default.
- [x] T8. HNSW index, measured, the results saved. It made hybrid search 10% faster, less than the 20% asked for, so
      it is not kept: `evaluate` creates and removes it.
- [x] T9. README: what it is, how to run it, results, what was learned (R13). Spec → Implemented.
