# 0003. Results page

- **Status:** Implemented
- **Date:** 2027-01-01
- **Implemented in:** [#24](https://github.com/maciej-jedral/filmseek/pull/24), [#25](https://github.com/maciej-jedral/filmseek/pull/25), [#26](https://github.com/maciej-jedral/filmseek/pull/26), [#27](https://github.com/maciej-jedral/filmseek/pull/27)

## Problem

The results of both search tests are in README tables. They show the totals, but not single queries, which explain best
why one search beats another. The owner will soon try a second embedding model. Its numbers would crowd the tables, and
`evaluate --save` would overwrite today's files, because their names do not include the model.

## Goals

- A public page where a portfolio visitor understands in 30 seconds which search works best, and can open the details.
- Results of several embedding models kept next to each other, and compared on the same charts.
- New results appear on the page without copying numbers by hand.

## Non-goals

- The second model itself: choosing it, a schema for longer vectors, embedding, judging. It gets its own spec.
  That spec must also keep each model's verdicts apart before any are recorded for the second one. `judge-answers.yaml` has
  one entry per query and pair of searches, so new verdicts would replace today's, and saving today's model again would
  then mark its comparisons as not judged.
- The judge comparing two models with each other. That may come with the second model; here each model has its own pairs.
- Trying a search on the page, and publishing the search app.
- A history of older runs. Git keeps them.
- Frameworks, chart libraries and build tools.

## Requirements

**Saved results**

- **R1.** `evaluate --save` writes the files of searches that use the model to a folder named after it, such as
  `find-expected-films/results/bge-small-en-v1.5/hybrid.json` and
  `judge-found-films/results/bge-small-en-v1.5/keyword-vs-hybrid.json`. Files of other models stay untouched.
- **R2.** Keyword search uses no model, so it has one file, `find-expected-films/results/keyword.json`, which every
  `--save` replaces. Its `embedding_model` is `null`.
- **R3.** `evaluate --save` adds the model to `evaluation/models.json` if it is not there yet.
- **R4.** Each query in a `find-expected-films` file also lists its expected films. Today's files are moved and get
  this list without measuring again: no score, time or top ten changes.

**The page**

- **R5.** The page shows, in this order: the answer, films found, the judge's results, speed, all queries, and how far to
  trust it. The Design describes each part.
- **R6.** Every number, and every sentence that names a winner, comes from the saved files when the page loads.
- **R7.** With several models, each chart shows them together, one colour per model. Keyword search appears once.
- **R8.** Chunked searches are hidden until the visitor turns on "Show chunked searches", which applies to the whole page.
  Searches with an index appear only in the speed part.
- **R9.** If the models were measured in different runs, or on different numbers of films, the speed part says that the times
  cannot be compared fairly. It always shows the date of each run.
- **R10.** If a file cannot be loaded, the page says which one and shows no partial results. Without JavaScript, it
  links to `evaluation/README.md` on GitHub.
- **R11.** The page works on a phone 360 pixels wide, with a keyboard, and in light and dark mode, which follows the visitor's
  system. No information is given by colour alone.

**Publishing**

- **R12.** When a change under `evaluation/` reaches `main`, GitHub Actions publishes the page at
  `https://maciej-jedral.github.io/filmseek/`.
- **R13.** The README links to the page and keeps only the first test's table and what was learned. Its other result
  tables move to `evaluation/README.md`. This replaces R13 of [spec 0001](0001-film-search.md).

## Design

**Files.** `evaluation/index.html`, with `evaluation/page/` for its CSS and JavaScript (plain modules). The folder
`evaluation/` is the site, so the page reads the saved files by the same relative paths locally and when published. To
see it locally: `docker compose run --rm --no-deps -p 127.0.0.1:8200:8200 app python -m http.server 8200 -d evaluation`.

**Models.** A model's folder is the part of its name after the last `/`. `evaluation/models.json` is a list of
`{"name": "BAAI/bge-small-en-v1.5", "folder": "bge-small-en-v1.5"}`, because a static page cannot list folders. Its order is
the order on the page. Colours follow that order; keyword search is grey. The page must stay readable with three models.

**The answer.** Sentences built from the data. They are about searches on whole plots, say so, and do not change with the
switch for chunked searches:
- which search has the highest overall recall@10, with which model if there are several, and the number. Equal ones are
  all named. If a chunked search scores higher, a further sentence always says so, with its number.
- how the judge sees that search against each of the others of the same model: preferred, not preferred, no clear winner, or not fully judged yet.
  This is left out when keyword search or several searches come first.
- each kind of query for which no search found any expected film.

**Films found.** A bar for each search, and for each model within it, with recall@10 as a percentage of the expected films
and a one-line explanation. A switch picks all queries, plot descriptions, exact names or themes. A closed "More scores"
table has recall@10, MRR@10 and precision@10 for the same choice.

**The judge's results.** For each model, a bar for each pair, split into wins of the first, ties, and wins of the second, with
the numbers written on it and the conclusion beside it. If some comparisons are not judged, the conclusion is "not fully judged
yet", with how many are missing, and not "no clear winner"; the files have `null` as the winner in both cases. With several
models, the page says that the judge has not compared them with each other.

**Speed.** A bar for each search shows its median total time. The median times of embedding the query and of searching the
database stand beside it as numbers, not as parts of the bar, with a note that separate medians need not add up to the
total. Below it, the index part, also with total times:
for each search the exact time, the time with the index, the change, and the share of exact search's top ten that the index
also found, computed from the two files.

**All queries.** A closed list for each test, grouped by kind. Opening a query of the first test shows the expected films, and the top
ten of each search side by side with the expected films marked. Opening one of the second shows each search's top ten once,
and for each pair the verdict and the judges' reasons. Lists that do not fit next to each other scroll sideways inside their
own box. Film titles link to `https://en.wikipedia.org/?curid=<id>`, because the ids are Wikipedia page ids from 2012; the page says
that some links may be dead.

**How far to trust it.** Four short points, written by hand: an LLM made the list and judged, 30 queries show only large
differences, scores are for comparing and not absolute, and times come from one laptop. It links to `evaluation/README.md`.

**Publishing.** A workflow uploads `evaluation/` as a Pages artifact and deploys it, on a push to `main` that changes that
folder or the workflow, and by hand. The owner approves turning on GitHub Pages, which must happen before that PR is merged.

## Decisions

- **GitHub Pages** — a link for a portfolio, free, and the results are public already. Spec 0001 ruled out deploying the search
  app, which this does not do.
- **All models on one chart, not a model switch** — people compare what they see together.
- **Keyword search saved once** — its results never depend on the model. Its time does depend on the run, so models that are to be
  compared on speed should be measured in one run, which is for the second model's spec to arrange.
- **Plain JavaScript** — the charts are bars, and the owner can read all of it.
- **Chunked searches hidden at first** — they made little difference, and with two models they would make nine bars.

## Verification

- R1-R4: tests with the fake embedder: two models saved one after the other, and a test that the files in the repo match
  `models.json`. For R4, a comparison of the moved files with the old ones.
- R5-R9, R11: in a browser, at 360 pixels and on a wide screen, light and dark, by keyboard. Once with the real files, and
  once with one and two invented extra models from another date, one of them not fully judged, which are not committed.
  The numbers are compared with the files.
- R10: in a browser, with one file renamed and with JavaScript off.
- R12: the public page after the merge.
- R13: read the README.

## Tasks

One PR each, ending with the tour described in `AGENTS.md`.

- [x] T1. Save results per model, move today's files, add the expected films (R1-R4). Update `evaluation/README.md` and
      `AGENTS.md`.
- [x] T2. The page: the answer, films found, the judge's results, speed, and how far to trust it (R5-R11).
- [x] T3. The page: all queries with their details (R5, R8, R11).
- [x] T4. Publish it, and shorten the README (R12, R13). Spec → Implemented.
