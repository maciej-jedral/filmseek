# 0004. A second embedding model

- **Status:** Implemented
- **Date:** 2027-01-01
- **Implemented in:** [#30](https://github.com/maciej-jedral/filmseek/pull/30), [#31](https://github.com/maciej-jedral/filmseek/pull/31), [#32](https://github.com/maciej-jedral/filmseek/pull/32),
  [#33](https://github.com/maciej-jedral/filmseek/pull/33), [#34](https://github.com/maciej-jedral/filmseek/pull/34)

## Problem

No search finds any expected film for the ten plot descriptions of the first test, and hybrid search finds 0.36 of the
expected films overall. Splitting long plots into pieces hardly helped, so the model itself, `bge-small-en-v1.5`, may be
the limit. It is small, and it reads only the start of 28% of the plots.

Better models that fit on the owner's laptop score only about 3 points higher on a public benchmark (57.0 against 53.9) and
need a night to embed the films. Much better ones are too slow there. Voyage AI offers a way around this: its large model
embeds the films through an API, and a small open model that shares its vector space embeds the queries locally.

Without this change, the project shows how kinds of search differ, but not how much the model matters.

## Goals

- Measure a much stronger model against today's on both tests, and show them side by side on the results page.
- Make it the default if it passes a rule that is set before measuring.
- Searching stays local and free. Embedding the films costs nothing within Voyage's free tokens.

The change succeeds if the comparison is fair and published, even if the new model loses.

## Non-goals

- Pieces of plots and a vector index for the new model. It reads every plot whole. Both are in
  [the ideas](../ideas.md).
- Judging the new model's own searches against each other or against keyword search. New semantic against new hybrid
  search is the first to add, if the scores suggest that keyword search now does harm.
- Embedding queries with the large model, a third model, and a GPU.
- Removing today's model.

## Requirements

**Embedding**

- **R1.** With `FILMSEEK_EMBEDDING_MODEL=voyage-4-large`, `filmseek embed` embeds the title and whole plot of every film that
  misses an embedding of this model, through Voyage's API. It makes no pieces. Embeddings of other models stay.
- **R2.** Each batch is saved before the next one is sent, so a run that stops continues where it was.
- **R3.** `embed --limit N` embeds at most N films. It works for both models; for today's, it also makes the pieces of only
  those N films.
- **R4.** A run with Voyage never sends a batch that could take it past 25 million tokens. Then it stops and says so.
  At the end it prints how many tokens Voyage counted.
- **R5.** Without an API key, `embed` stops with a message that names the setting, before it sends anything. The key never
  appears in output or in Git.
- **R6.** When Voyage answers 429 or a 5xx status, or does not answer within 60 seconds, `embed` tries again up to 5 times
  with growing pauses. After that, or on any other error, it stops with Voyage's message. Finished batches stay saved.

**Searching**

- **R7.** With the new model set, the API and the searches embed the query with `voyage-4-nano` on this machine. They need no key
  and send nothing to Voyage.
- **R8.** Changing the setting back to `BAAI/bge-small-en-v1.5` gives exactly today's results.

**Measuring**

- **R9.** `evaluate` measures both models in one run, in which all searches take turns. For the new model these are semantic and
  hybrid search; for today's, all the present ones. A model without any embeddings is left out with a message. One with only
  some of them is an error.
- **R10.** `evaluate --save` refuses, before measuring, unless both models have all their embeddings.
- **R11.** The judges compare old with new semantic search, and old with new hybrid search, on the 30 queries of the second test.
  The rules of [spec 0002](0002-judge-found-films.md) apply unchanged.
- **R12.** Every verdict recorded before this change stays valid, and no verdict about one model can replace one about the other.

**The page**

- **R13.** The page shows both models wherever it shows a search, and handles a model that has no pieces, no index and no
  judged pairs of its own.
- **R14.** It shows the judges' results for old against new in a part of their own. The answer at the top says which model they
  prefer for hybrid search, or that there is no clear winner.

**The default**

- **R15.** The new model becomes the default if all three hold for hybrid search, in the saved files:
  1. Recall@10 is at least 0.05 higher than with today's model, before rounding.
  2. All 30 comparisons of old with new are judged, and the old model is not the clear winner.
  3. The median total time is at most 700 ms.

  Otherwise today's model stays the default. Either way the README gives the result and explains how to use each model.

## Design

**The model.** `voyage-4-large` for films and [`voyage-4-nano`](https://huggingface.co/voyageai/voyage-4-nano) for queries (Apache
2.0, 340M parameters). Both give 1,024 numbers; nano's 2,048 are cut to the first 1,024 and normalised again. The embeddings are
stored under the name `voyage-4-large`, which is also the model's folder and label.

- Films are sent as `title\nplot`, as today, with `input_type: "document"`, `output_dimension: 1024` and `truncation: false`,
  so that a plot is never cut silently. The longest has about 6,200 tokens and the model reads 32,000.
- Queries get nano's own `query` prompt.
- Nano runs in float32. It is stored in bfloat16, which was slower on the owner's laptop (861 ms against 575 ms, both measured
  while it was busy).
- Nano runs code from its repository (`trust_remote_code`). It is therefore pinned to revision
  `587d8d6dcaec029a9779c2098d6af020e4a07c01`, whose code was read: it only defines the model.

**The API.** Plain HTTP to `POST https://api.voyageai.com/v1/embeddings` with `httpx2`, which moves from the development
dependencies to the normal ones. A request holds at most 128 films and 200,000 characters, about 50,000 tokens; Voyage allows 1,000
texts and 120,000 tokens. Before sending, a batch counts as one token per two characters, which is more than English text needs.
Voyage's own count replaces that estimate after each answer. The vectors are matched to the films by the `index` in the answer,
and a wrong number or length of vectors is an error.

**Settings.** `FILMSEEK_EMBEDDING_MODEL` accepts the two models and refuses any other name. `FILMSEEK_VOYAGE_API_KEY` is a
pydantic `SecretStr`. Both can stand in `.env`, which Git ignores; `compose.yaml` passes them to the app.

**Database.** A migration adds `film_embeddings_1024` with `film_id`, `model` and `embedding halfvec(1024)`, stored `PLAIN`. The
function that removes outdated embeddings also covers it. Each model knows its table. `halfvec` keeps each number in two
bytes, which keeps the row in the table itself. Measured on 41,892 random vectors, comparing a query with all of them took:

| Storage | Time |
|---|---|
| today, `vector(384)` | 68 ms |
| `vector(1024)` | 314 ms |
| **`halfvec(1024)`, `PLAIN`** | **122 ms** |

**Expected speed.** Embedding a query took 153 ms with nano and 23 ms with today's model. Hybrid search takes 405 ms today, so
about 590 ms is expected.

**Names of searches.** A name without a model, such as `hybrid`, keeps meaning today's model, as in all recorded verdicts. The new
ones are `semantic@voyage-4-large` and `hybrid@voyage-4-large`. So `judge-answers.yaml` needs no change, and verdicts cannot
collide. A search carries its own embedder, because one run uses two.

**Saved files.** The new model's files are `find-expected-films/results/voyage-4-large/semantic.json` and `hybrid.json`. The
comparisons across models are `judge-found-films/results/across-models/semantic.json` and `hybrid.json`, in the format of the
other pairs but with `embedding_models`, the two names in order, instead of `embedding_model`. In `models.json`, each model also
lists its `searches` and `pairs`, so the page loads only files that should exist. A listed file that is missing is still an
error, as R10 of [spec 0003](0003-results-page.md) asks.

**The page.** Today's model comes first. Charts that need pieces, an index or a model's own pairs skip a model without them.
The sentence that compares the best search with the others of its model is left out if that model has no pairs. The sentence that
says that the judge has not compared the models goes.

## Decisions

- **Voyage 4, not a stronger local model** — `gte-modernbert-base` scores 3 points more than today's model for about 8 hours of
  embedding. `Qwen3-Embedding-0.6B` scores 8 more but needs about 34 hours.
- **Not `Qwen3-Embedding-8B` through an API** — it is open and would cost about $0.17, but needs a $5 prepayment, and every
  search would depend on an outside service.
- **Quality is not proven** — an independent test on business documents puts `voyage-4-large` first. None covers films, and it
  did not use nano for the queries. Our two tests decide.
- **Costs** — the films are about 17 million tokens, and Voyage gives 200 million free. Without those, a run would cost about $2.
  Usage past the free tokens is billed monthly, so the real protection is the limit of R4.
- **A payment method on the Voyage account** — without one, the account gets lower rate limits, probably too low for
  requests of 50,000 tokens. With one, they are 3 million tokens per minute, and the free tokens still apply. The owner buys no
  credits and leaves automatic recharge off.
- **Only public data leaves the machine** — the plots are from Wikipedia. Voyage may train on them unless the owner opts out.
- **700 ms instead of "at most 25% slower"** — 25% would allow 506 ms, which the speed measured above already rules out.
  Under a second still feels quick. The limit was set before any search result of the new model was seen.
- **Both models in one run** — otherwise their times cannot be compared, as spec 0003 points out.
- **A table of its own** — a `vector(384)` column cannot hold 1,024 numbers, and today's table stays untouched.
- **An ADR at the end** — ADR 0002 says that the model runs locally. The last task records what was learned in a new ADR, which
  replaces 0002 only if the new model becomes the default.

## Verification

- R1-R6: tests with a fake Voyage server: a resumed run, `--limit`, the token limit, no key, 429 and then success, a lasting
  error, and a wrong number of vectors. No test calls the real API.
- R1, R4: a real run on 200 films. The owner checks in Voyage's dashboard that the tokens match and that the cost is $0.
- R7: a test that searching works without a key. In T3, once all films are embedded and nano is downloaded, a real search with the
  app on a Docker network that reaches the database but not the internet.
- R8: the saved top tens of keyword search and of today's searches without an index are the same before and after. Those with an
  index can differ by chance, because each run builds the index anew.
- R9-R12: tests with two fake embedders, and a test that all comparisons judged before are still judged.
- R13, R14: in a browser, as in spec 0003: wide and 360 pixels, light and dark, by keyboard.
- R15: the three numbers in the PR that decides.
- Informal: where "a man relives the same day over and over" ranks Groundhog Day (90th today). It decides nothing.

## Tasks

- [x] T1. Searches that carry their own model: names, `evaluate` with several models, verdicts kept apart, `models.json` with
  `searches` and `pairs`, and the page reading it. Tested with fake embedders; nothing visible changes (R8-R10, R12)
- [x] T2. The Voyage embedder, the migration, the settings, `embed --limit` and the token limit (R1-R7)
- [x] T3. The owner makes the account, adds a payment method, and makes the key. Embed 200 films, check tokens and cost, and after the owner's yes the rest. Save the
  first test's results, and show both models on the page (R1, R4, R7, R9, R13)
- [x] T4. Judge old against new, in batches that the owner agrees to: at most 120 packets, about 1.7 million tokens of the
  Claude plan. Show the results on the page (R11, R14)
- [x] T5. Apply the rule, write the ADR, and update the README, `evaluation/README.md`, `AGENTS.md` and `docs/ideas.md` (R15)
