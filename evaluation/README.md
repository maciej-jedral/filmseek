# The search tests

**[The results page](https://maciej-jedral.github.io/filmseek/)** shows the results of both tests, with every query.

These tests show which kind of search finds films best. This page describes them, the reasons behind them, and how
far to trust them. The exact rules are in [spec 0001](../docs/specs/0001-film-search.md) and
[spec 0002](../docs/specs/0002-judge-found-films.md), and those of the re-ranking in
[spec 0005](../docs/specs/0005-claude-rerankers.md).

There are two tests. Each has its own folder and its own 30 queries:

| Test | What happens | What the LLM does |
|---|---|---|
| [`find-expected-films/`](find-expected-films) | Each search runs alone. We count how many films from a fixed list it found. | Made the list, before the test |
| [`judge-found-films/`](judge-found-films) | Two searches run the same query. The better list of results wins. | Picks the winner, during the test |

In both folders, `queries.yaml` is what goes in, and `results/` is what comes out. Inside `results/`, each embedding model
has a folder, named after the last part of the model's name, so the results of several models can stay next to each
other. [`models.json`](models.json) lists the models that have saved results, with the searches and pairs
saved for each.

# Test 1: find expected films

`filmseek evaluate` runs this test. It works like an exam with an answer key: 30 queries, each with the films that a
good search should return.

## The queries

[`queries.yaml`](find-expected-films/queries.yaml) has ten queries of each kind, because each kind is hard in a
different way:

| Kind | Example | What it tests |
|---|---|---|
| plot | a boy hides from his sick mum that the country she believed in no longer exists | a half-remembered plot, told in other words than the plot's own |
| exact | Voight-Kampff test | a rare name or term |
| theme | delicious food softens the hearts of a strict, pious village | an idea or a mood |

**The wording is fixed.** The project's owner accepted the queries before anyone saw a score, and they never
change. Rewording a query that scores badly would fit the test to the result.

## The expected films

Claude, an LLM, found them by text-searching the plots with many different words and reading them, without this
project's searches. So the list does not depend on the searches it measures. Its weakness is that it misses good
films: a film that fits but is not on the list counts as wrong.

**Would adding the films that our searches find help?** We tried it. Claude judged 978 films that keyword, semantic
and hybrid search had found, without being told which search found them. Only 3 clearly fitted, and adding them did not
change the order of the searches. So we removed that second list, to keep the test simple. Git keeps the judgements,
in `evaluation/answer-key/films-found-by-search.yaml`. A new kind of search could still find good films that are not on
the list, and would then score too low.

## The scores

| Score | Question it answers |
|---|---|
| Recall@10 | How many of the expected films are in the top ten? This shows what was missed. |
| MRR@10 | How high is the first expected film? |
| Precision@10 | How many of the ten films are expected ones? |

Precision is low for every search, because most queries have only a few expected films: a query with one cannot score
above 0.1. Use it only to compare searches.

The [README](../README.md#which-search-is-best) shows the scores over all queries. Recall@10 again, for each kind of query:

| Search | Plot descriptions | Exact names | Themes |
|---|---|---|---|
| keyword | 0.00 | 0.82 | 0.05 |
| semantic | 0.00 | 0.47 | 0.22 |
| hybrid | 0.00 | 0.90 | 0.19 |
| semantic, chunked | 0.00 | 0.57 | 0.24 |
| hybrid, chunked | 0.00 | 1.00 | 0.19 |
| semantic, `voyage-4-large` | 0.20 | 0.60 | 0.49 |
| **hybrid, `voyage-4-large`** (the default) | 0.20 | 0.85 | 0.29 |
| the same, re-ranked by Haiku 5.5, Sonnet 5.6 or Opus 5.6 | 0.60 | 1.00 | 0.78 |

A search without a model's name uses `bge-small-en-v1.5`, here and below.

## The saved results

`filmseek evaluate --save` also writes the results to [`results/`](find-expected-films/results), one file for each kind of search.
These are the files of the first model, `BAAI/bge-small-en-v1.5`:

| File | What was measured |
|---|---|
| [`keyword.json`](find-expected-films/results/keyword.json) | keyword search, which uses no model, so all models share this file |
| [`semantic.json`](find-expected-films/results/bge-small-en-v1.5/semantic.json) | semantic search on whole plots |
| [`hybrid.json`](find-expected-films/results/bge-small-en-v1.5/hybrid.json) | hybrid search: keyword and semantic search on whole plots, merged |
| [`semantic-chunked.json`](find-expected-films/results/bge-small-en-v1.5/semantic-chunked.json) | semantic search on long plots split into pieces |
| [`hybrid-chunked.json`](find-expected-films/results/bge-small-en-v1.5/hybrid-chunked.json) | hybrid search: keyword and chunked semantic search, merged |
| `…-indexed.json` | the last four again, each with a vector index |

[Spec 0004](../docs/specs/0004-second-embedding-model.md) added a second model, `voyage-4-large`, now [the
default](#which-model). It reads every plot whole, so it has
only two files:

| File | What was measured |
|---|---|
| [`semantic.json`](find-expected-films/results/voyage-4-large/semantic.json) | semantic search on whole plots |
| [`hybrid.json`](find-expected-films/results/voyage-4-large/hybrid.json) | hybrid search: keyword and semantic search on whole plots, merged |

[Spec 0005](../docs/specs/0005-claude-rerankers.md) added [`reranked/`](find-expected-films/results/reranked), with a file for each Claude model
that [re-ranked](#with-re-ranking) the films of hybrid search, and `index.json`, which lists them. `evaluate --save` leaves this folder alone.

A file holds the scores and median times, overall and per category, and for every query the expected films, the top
ten and the missed films. Saving again replaces all the files, and Git keeps the older ones. One run measures every
model, and all searches take turns in it, so their times can be compared. On the same films, embeddings and code the
scores stay the same, and only the times differ. The searches with an index are the exception: each run builds the
index anew, with some chance in it, so a film can come or go.

## Running the re-rankers

[Spec 0005](../docs/specs/0005-claude-rerankers.md) measures Claude models as re-rankers: each gets the first 100 films of
hybrid search with `voyage-4-large`, and chooses the best ten. It ran on 2027-01-02. The models are subagents in a Claude Code session, so there is no command
that does it all. These are the steps for the agent that runs the session:

1. Run `docker compose run --rm app filmseek rerank prepare`. It writes a folder for each query to `data/rerank/`.
2. Every model answers every query once: 90 runs. For each, start a fresh subagent of the type `reranker`, with `haiku`, `sonnet`
   or `opus` as its model. Give no effort, because the agent's definition sets it. Give it only these
   absolute paths, and nothing else about the experiment:
   - [`rerank-instructions.md`](find-expected-films/rerank-instructions.md),
   - every file in the folder of its query, such as `data/rerank/query-07/films-1.md`,
   - the file for its answer, such as `data/rerank/answers/claude-opus-5-6/query-07.yaml`.
3. Copy the transcript of each finished run to, for example, `data/rerank/transcripts/claude-opus-5-6/query-07.jsonl`. Claude Code
   keeps it in `~/.claude/projects/<project>/<session>/subagents/agent-<id>.jsonl`.
4. Start with one run of each model, and run `docker compose run --rm app filmseek rerank record`. It names everything that is
   missing or wrong, and writes nothing until all 90 runs are good. So far it may complain only about the missing runs.
5. Then do the rest without waiting for the owner, at most six at once, two of each model. If the plan's limit stops you, go on later with the
   missing answers, and repeat a run that waited for the limit.
6. Run `record` again. If only the YAML form of an answer is wrong, let the same agent correct it, without changing its
   films, and copy the transcript again. An agent that changed its films after its first answer, even on its own, also counts as a
   problem, which `record` does not notice. For any other problem than the form, delete the answer and the transcript, and let a fresh subagent repeat the run.
   Count these for each model. Never write or edit an answer yourself.

A subagent can also see what the owner wrote to the session. So keep expected films, scores and opinions about the models out
of the session until all the runs are done.

`prepare` empties the folder first. It refuses while the folder holds answers that are not recorded, unless you add
`--discard`. `record` writes a file for each model to `find-expected-films/results/reranked/`, and `evaluate --save` leaves those alone.

## How far to trust it

- **An LLM made the list.** The project's owner accepted it, but nobody has checked every film against its plot.
- **Compare the scores; do not take them as absolute.** A recall of 0.40 does not mean that a search finds 40%
  of all good films. Good films that nobody found stay unknown.
- **Only large differences mean something.** Thirty queries is a small test.
- **Text-searching the plots may favour keyword search.** Trying many different words for
  each idea makes this smaller.
- **The list was widened after the first scores were seen**, along with some search results for six queries.
  Films known only from those results are not on the list.

## Which model?

The rule was set before measuring: `voyage-4-large` becomes the default only if, for hybrid search, all three hold. They do:

| Condition | Result |
|---|---|
| Recall@10 is at least 0.05 higher than with `bge-small-en-v1.5` | 0.447 against 0.364: 0.083 higher |
| All 30 comparisons are judged, and `bge-small-en-v1.5` is not the clear winner | it won 4, `voyage-4-large` won 11, and 15 were ties: [no clear winner](#the-two-models) |
| The median time is at most 700 ms | 525 ms |

- **Plot descriptions have their first hits**: The Straight Story and Buried, in both semantic and hybrid search.
- **Hybrid search also lost films** for three queries: "Grand Fenwick", "Kobayashi Maru", and the theme of 12 Angry Men.
  It gained films
  for six.
- **At themes, semantic search alone is now better** than hybrid search: 0.49 against 0.29. Keyword search, the other half of
  hybrid search, finds only 0.05 there.
- **The time depends on what else the laptop does.** Two earlier runs took 735 and 763 ms, over the limit, while other programs
  were running. The third was made with them closed, and we agreed before it that it would decide, whatever it showed. Every
  search was faster in it than in the run before.
- **Embedding the query takes 109 ms** instead of 19 ms, because the model for queries is bigger.

[ADR 0005](../docs/adr/0005-voyage-films-local-queries.md) records the decision.

## With re-ranking?

A re-ranker reads the query together with each film that a search found, and puts the films in a new order. Three Claude models
each got the first 100 films of hybrid search with `voyage-4-large`, in random order, and chose the best ten. This was only
measured, on 2027-01-02, and is not built into the search.

| Search | Recall@10 | MRR@10 | Estimated time |
|---|---|---|---|
| hybrid search alone | 0.45 | 0.34 | 0.5 s (measured) |
| + Haiku 5.5 | 0.79 | 0.83 | about 10 s |
| + Sonnet 5.6 | 0.79 | 0.83 | about 5 s |
| + Opus 5.6 | 0.79 | 0.83 | about 4 s |

- **All three reached the limit of this test.** The 100 films have 0.79 of the expected films, and every model put all of those
  in its top ten. So the test cannot say which model is best, only that each helps a lot.
- **The expected film was first** in all 25 queries where the 100 films had one. In the other five, no re-ranker could find it.
- **The test may favour Claude models.** Claude made the list of expected films, so they may agree with it too easily, and they
  may remember famous films. Hybrid search has neither advantage.
- **Each model answered each query once**, so a small difference would mean nothing.
- **The times are estimates for a direct API call**, which we have not made. In Claude Code, a model first opened the files, and then got
  all the films in one request and answered. Only that last request counts here, because an API call would do the same, and
  hybrid search is added. The result files also have the full times, with medians of 7.4 to 11.8 seconds.
- **Haiku is the slowest** because it writes the most before it answers: about 2,100 tokens, against 640 for Sonnet and 340 for Opus.

The steps are in [Running the re-rankers](#running-the-re-rankers).

## Whole plots or pieces?

This section and the next are about `bge-small-en-v1.5`. It reads only the start of a long plot, and 28% of the plots
are too long for it. The chunked searches split those
into overlapping pieces, and a film ranks by its best piece.

The rule was set before measuring: pieces become the default only if they raise the recall@10 of semantic search by at
least 0.05. They raised it by 0.04, from 0.23 to 0.27, so whole plots stay.

- **Semantic search** gained an expected film for two queries (The Usual Suspects, 12 Angry Men) and lost none.
- **Hybrid search** rose from 0.36 to 0.40: it gained Blade Runner for "Voight-Kampff test", in tenth place, and lost
  none.
- **Plot descriptions stayed at 0.** Text that the model never read is therefore not the main reason why they fail.
- **The second test agrees that the difference is small**: [its results](#the-results) show no clear winner between
  pieces and whole plots.

This was the second try. The first one used pieces of 400 tokens, and semantic recall@10 fell to 0.20. The first piece
was then shorter than what whole-plot search reads, so a film could score lower than before. Now a piece is as long as the
model can read. We changed the size after seeing the scores of the same 30 queries, so trust this gain a little less.

## With a vector index?

The rule was set before measuring: the index stays only if it cuts the median time of hybrid search on whole
plots by at least 20%, and returns at least 95% of exact search's top ten. In the run that decided, it returned 98% but cut
the time by only 10%, so the API keeps comparing the query with every film. `evaluate` builds an index on whole plots
and one on pieces,
and removes both at the end. These are the numbers of the latest run, for all four searches:

| Search | Exact | With the index | Change | Same top ten |
|---|---|---|---|---|
| semantic | 153 ms | 133 ms | -13% | 97% |
| hybrid | 383 ms | 356 ms | -7% | 97% |
| semantic, chunked | 191 ms | 149 ms | -22% | 98% |
| hybrid, chunked | 428 ms | 399 ms | -7% | 97% |

- **The saving is 20 to 42 ms per search.** That is a lot for semantic search alone, but little for hybrid search,
  where keyword search takes most of the time.
- **Recall hardly changes**, as it should: an index can only miss films, not judge them better. Hybrid search went from
  0.36 to 0.40, by luck: where semantic search misses a film, another one moves up. It gained Blade Runner for
  "Voight-Kampff test".
- **The index looks at 600 candidates** (`hnsw.ef_search`), with iterative scan on (`strict_order`). pgvector's default of
  40 found only about 69% of exact search's top ten. 400 found about 95%, too close to the limit, so we raised it.
- **The size**: 82 MB for whole plots and 116 MB for pieces. Both are built in about half a minute.
- **The times are rough.** An earlier run measured one search after the other and showed 26% for hybrid search, because
  the laptop was busy during one of them: even embedding the query, which has nothing to do with the index, took twice as
  long. Now all the searches take turns on each query. A separate test that took turns showed 5%.

# Test 2: judge found films

Two searches answer the same query, and an LLM reads both top tens and says which list is better. Eight pairs of
searches are compared this way. Three compare keyword, semantic and hybrid search on whole plots. Three
bring in the chunked searches, which split long plots into pieces. All six use `bge-small-en-v1.5`. The last two compare
[the two models](#the-two-models), each running the same kind of search.

## The results

| Pair | First wins | Second wins | Ties | Result |
|---|---|---|---|---|
| keyword against semantic | 4 | 14 | 12 | semantic is better |
| keyword against hybrid | 4 | 16 | 10 | hybrid is better |
| semantic against hybrid | 8 | 7 | 15 | no clear winner |
| semantic against semantic-chunked | 2 | 2 | 26 | no clear winner |
| hybrid against hybrid-chunked | 1 | 3 | 26 | no clear winner |
| semantic-chunked against hybrid-chunked | 8 | 8 | 14 | no clear winner |

- **Themes decide it.** Keyword search won none of the ten theme queries, against either of the others. On exact names,
  these two pairs came out even.
- **Most plot descriptions are ties.** The first test shows the same weakness: no search found any expected film for its
  plot descriptions.
- **Chunking changes little.** Semantic search returned the same top ten with and without pieces for 14 of the 30
  queries, and hybrid search for 7. Most of the other lists were judged equally good. Pieces won "Tommy Gnosis" for hybrid
  search, because they found Hedwig and the Angry Inch. All the other wins, for either side, are themes.
- **With pieces, semantic and hybrid search are still even**, as they are on whole plots.
- **The judging is steady.** Both rounds gave the same answer in 156 of these 159 comparisons. The other 21 needed no
  judge, because the two lists were identical.

**The default is hybrid search.** The project's owner chose it after seeing both tests with this model: it beats keyword
search in both,
and it finds more expected films than semantic search. The tests disagree about semantic search: it finds fewer
expected films than keyword search, but the judge prefers its results.

### The two models

| Search | `bge-small-en-v1.5` wins | `voyage-4-large` wins | Ties | Result |
|---|---|---|---|---|
| semantic | 4 | 16 | 10 | `voyage-4-large` is better |
| hybrid | 4 | 11 | 15 | no clear winner |

- **The new model wins plot descriptions and never loses one**: 5 to 0 in semantic search and 4 to 0 in hybrid search.
  The others are ties.
- **Hybrid search makes the difference smaller.** In semantic search the new model wins themes 8 to 2, but in hybrid
  search only 4 to 3. Half of each hybrid search is the same keyword search.
- **11 to 4 is not enough for a clear winner**: luck alone gives a difference at least that large about one time in
  eight (p = 0.12).
- **It did not lose, which is what [the rule](#which-model) asks**, so it is now the default.
- **The judges agreed less often here**: in 51 of 60 comparisons. The other nine count as ties.

## The queries

The 30 queries, in [`queries.yaml`](judge-found-films/queries.yaml), are different from those of the first test, and
again there are ten of each kind:

- **Plot and exact queries were written from films drawn at random**, so that they are not all famous. Claude
  read the first 50 films of a random order, most of them only in part, and chose 20 with a distinct story or a
  rare name. Expected films of the first test were not in the draw. Each query names the film it was written from,
  but that film is not the only right answer.
- **Theme queries were not written from any film**, though Claude had just read those 50.
- **No search had run these queries when they were written**, and their wording never changes.

To repeat the draw, sort the films by `md5(id || '-side-by-side')`, without the expected films of the first
test and these three, which were on its list at the time: 1099277, 4667507 and 13413539.

## The judging

- **The judge does not know which search made which list.** It sees only "A" and "B", with the plots of all the films,
  and follows [`judge-instructions.md`](judge-found-films/judge-instructions.md).
- **Every comparison is judged twice, by different judges**, the second time with A and B swapped, because an LLM may
  favour the list it reads first. A search wins only if both rounds prefer it. Anything else is a tie.
- **Two identical lists are a tie** without a judge.
- **A verdict counts only while both searches still return the same ten films in the same order.** After that, the
  comparison is "not judged" until somebody judges it again.

`filmseek evaluate` counts the wins and ties of each pair. It names a better search only when every comparison is judged
and the difference is unlikely to be luck (a sign test with p < 0.05). With 30 queries and no ties, that takes a
score of about 21 to 9. Otherwise it says "no clear winner".

| File in [`judge-found-films/`](judge-found-films) | What it holds |
|---|---|
| [`judge-answers.yaml`](judge-found-films/judge-answers.yaml) | what the judges answered in both rounds, with their reasons |
| [`results/`](judge-found-films/results) | in each model's folder, a file for each pair of searches, such as [`keyword-vs-hybrid.json`](judge-found-films/results/bge-small-en-v1.5/keyword-vs-hybrid.json): the counts, and for every query the verdict, the reasons and both top tens. [`across-models/`](judge-found-films/results/across-models) compares the two models |

Claude Opus 5.6 judged all the comparisons. The first three pairs took 180 packets, 20 judges and about
2.5 million tokens. The three pairs with chunked searches took 138 packets, 16 judges and about 1.8 million tokens. The two pairs
across models took 120 packets, 10 judges and about 1.5 million tokens.

## Running the judging

The judges are subagents in a Claude Code session, so there is no command that does it all. These are the steps for the
agent that runs the session:

1. Run `docker compose run --rm app filmseek judge-found-films prepare --queries 6`. It writes packets to
   `data/judge-found-films/round-1/` and `round-2/`, only for comparisons that have no valid verdict.
2. Start fresh subagents, all with the same model, for about 10 packets each. Give each one only the path of
   `judge-instructions.md`, the paths of its packets, and the path of the YAML file to write its answers to, in the
   folder of its packets, such as `round-1/answers-1.yaml`. Give it packets from one round only: a packet has the same
   number in both rounds, so nobody then judges a comparison twice.
3. Do not mention `pairs.json`, which says which search made which list, or what you expect.
4. Run `docker compose run --rm app filmseek judge-found-films record --judge MODEL`, with the id of the model that
   judged. If an answer is missing, unknown, repeated or malformed, it says where and records nothing. Let a
   subagent correct its own file; never write a verdict yourself.
5. After the first batch, tell the owner how much of the Claude plan it used, and wait for their yes. Then repeat from
   step 1 for the rest, in batches of a size that they agree to.
6. Run `docker compose run --rm app filmseek evaluate --save`.

`prepare` empties the folder first. It refuses while the folder holds answers that are not recorded, unless you add
`--discard`.

## How far to trust it

- **It says only which list is better.** Both lists can be bad, and the judge cannot see a good film that both searches
  missed.
- **The judge is an LLM**, and no person has checked its verdicts. Judging again could give other ones.
- **"No clear winner" does not mean "equally good".** Thirty queries cannot show a small difference.

# Further reading

We read summaries of these papers, not the full texts.

- [How reliable are the results of large-scale information retrieval experiments?](https://www.cs.cornell.edu/courses/cs574/2002fa/assignments.org/zobel-sigir98.pdf)
  (Zobel, 1998): pooling misses good results, but still compares searches fairly well.
- [BEIR](https://arxiv.org/pdf/2104.08663) (2021): a well-known benchmark where every search's score rose once
  unjudged results were judged, without showing which search had found them.
- [Thakur et al.](https://cs.uwaterloo.ca/~jimmylin/publications/Thakur_etal_SIGIR2024.pdf) (2024): newer
  kinds of search can lose many points when their results are unjudged.
