# 0002. Judge-found-films test and saved results

- **Status:** Implemented
- **Date:** 2026-12-30
- **Implemented in:** [#8](https://github.com/maciej-jedral/filmseek/pull/8), [#11](https://github.com/maciej-jedral/filmseek/pull/11), [#12](https://github.com/maciej-jedral/filmseek/pull/12), [#13](https://github.com/maciej-jedral/filmseek/pull/13),
  [#14](https://github.com/maciej-jedral/filmseek/pull/14), [#15](https://github.com/maciej-jedral/filmseek/pull/15), [#16](https://github.com/maciej-jedral/filmseek/pull/16), [#19](https://github.com/maciej-jedral/filmseek/pull/19)

## Problem

[Spec 0001](0001-film-search.md) measures the searches on 30 queries with lists of expected films. Thirty
queries show only large differences, so they may not separate semantic from hybrid search. That test also looks
only for films on a list, not at which results a person would prefer.

The results are also lost: `evaluate` only prints them. A visitor to the repo cannot see how each step changed
the search.

## Goals

- A second test: on 30 new queries, an LLM says which of two result lists is better.
- Both results shown together: find expected films and judge found films. The owner picks the default.
- The latest results of every kind of search kept in the repo, and the earlier ones in its Git history.
- A visitor understands from the README how the searches are tested and how far to trust it.

## Non-goals

- A results page. That is spec 0003, which reads the files saved here.
- One combined score for the two tests.
- A command or CI job that calls an LLM, and paid APIs. The judging happens in a Claude Code session.
- A person checking the verdicts.
- Comparing the results of the vector index from T8 of spec 0001. It is meant to make search faster, not better.

## Requirements

**Saved results**

- **R1.** `filmseek evaluate --save` prints the usual report and, once every search has run, writes one file for each
  kind of search, `evaluation/find-expected-films/results/<search>.json`, such as `keyword.json`. It replaces older files.
- **R2.** The files hold what the Design lists, with film ids and titles but never plots.

**Judge-found-films test**

- **R3.** `evaluation/judge-found-films/queries.yaml` holds 30 queries: 10 plot, 10 exact, 10 theme. It is merged
  before any search runs them, and their wording never changes. None repeats a query of
  `find-expected-films/queries.yaml`, or was written from one of its expected films.
- **R4.** `filmseek judge-found-films prepare` writes a packet for every comparison that has no valid verdict, twice,
  with the sides swapped the second time. A packet does not say which search made which list. `--queries N` limits
  this to the first N queries that still need a verdict, taken evenly from the three categories.
- **R5.** `filmseek judge-found-films record` adds the judges' answers to `evaluation/judge-found-films/judge-answers.yaml`. If an answer
  to a prepared packet is missing, unknown, repeated or malformed, it names the problem and writes nothing.
- **R6.** A search wins a comparison only when both rounds prefer it. Anything else is a tie. Two identical lists
  are a tie without being judged.
- **R7.** A verdict is valid only while both searches still return the same top ten in the same order. Otherwise
  the comparison counts as not judged.
- **R8.** `evaluate` prints, for each pair of searches, overall and per category: wins for each, ties, and how many
  comparisons are not judged. It says "no clear winner" unless every comparison is judged and a two-sided sign
  test on the wins, without the ties, gives p < 0.05. That verdict is given for the overall row only.

**Explaining it**

- **R9.** The README has a table with the latest results of the two tests and says in a few sentences how each
  works. `evaluation/README.md` has the details, the limits and how to run the judge-found-films test.

## Design

**Saved files.** Each is JSON with: the kind of search, date and time, number of films, embedding model; the scores and
times overall and per category; and for each of the 30 queries the top ten and the missed films. The Git commit
that changes a file shows which code made it. A comparison result belongs to two searches, so once that test exists,
`--save` also writes one file for each pair, such as `evaluation/judge-found-films/results/keyword-vs-hybrid.json`: the
counts, and for each of its 30 queries the verdict, the reasons and both top tens.

**Queries.** The agent writes them. For plot and exact queries it starts from films drawn at random from the
database, so that they are not all famous; it skips a film whose plot is too thin for a query. Theme queries are
written without looking at films. The agent runs none of them through a search first.
Each plot and exact query also stores the id and title of the film it was written from. That is used only to check
for overlap: it is not an expected film, and `prepare` never marks it in a packet.

**Comparisons.** Searches are compared under fixed names, not as "what the API uses now", so a new default does not
make a verdict outdated. Each list is a search's top ten; a shorter or empty list is shown as it is.

- After T6 of spec 0001: keyword, semantic and hybrid, each against each other. That is 3 pairs, 90 comparisons and
  180 packets.
- After T7: chunked semantic against semantic, chunked hybrid against hybrid, and the two chunked ones against each
  other. That is another 180 packets. The first verdicts stay valid, because whole-plot search does not change.

**Packets.** Markdown files under `data/judge-found-films/` (git-ignored, because they contain plots), in one folder per
round. A packet has a number, the query, lists A and B as titles in order, and then each different film once, with
its year, genres and whole plot. The sides are random in round 1 and swapped in round 2. A separate file,
`pairs.json`, holds which search is on which side and the top tens; the judges are not told about it. `prepare`
empties the folder first, and refuses while it holds answers that are not recorded, unless given `--discard`.

**Judging.** `evaluation/judge-found-films/judge-instructions.md` holds the judge's instructions, and
`evaluation/README.md` the steps for the agent that runs the test. Fresh subagents judge about 10 packets each, given only those instructions and their packets. No subagent
gets both rounds of a comparison. The question is: which list would help more the person who typed this query?
Films that fit count, and count more near the top. The answer is `A`, `B` or `tie`, with a one-sentence reason that
names films, not "A" or "B", so that it still makes sense after the sides are resolved. Answers are YAML files
beside the packets.

The first run was expected to read roughly 1.5 million tokens of the owner's Claude plan, and took about 2.5 million. It
therefore starts with `prepare
--queries 6`, which is judged and recorded, and the agent reports the usage before continuing. Later batches work
the same way, so an interrupted run loses at most one batch.

**Judge answers file.** `judge-answers.yaml` has one entry per comparison: the query, the two searches, their top tens as
ids, both rounds' answers and reasons, the judge model and the date. A new verdict replaces the outdated one.

**Repeatability.** Exact search returns the same films while the films, embeddings and code stay the same, so a
saved result need not be measured again; only the times differ. The vector index from T8 of spec 0001 is
approximate, and rebuilding it can change a few results, so the judge-found-films test always uses exact search. Judging
again could give other verdicts, which is why they are saved. The README reports how often the two rounds agree.

**Choosing the default `mode`.** This replaces the `mode` rule in spec 0001: the owner decides after seeing
both results, and the README gives the reason in one or two sentences. When the tests disagree, it says so. Until
the owner decides, the default stays as it is. The owner may decide again after T7. The rules for chunking and the
index do not change.

## Decisions

- **Compare lists, do not grade films** — grading films repeats precision@10. A comparison judges the list as a
  person sees it.
- **Only a relative result** — the judge cannot see a good film that both searches missed. The expected
  films cover that.
- **Judge in a Claude Code session** — no script or API key to maintain. The cost is that a visitor cannot repeat
  the judging with one command, so the instructions and every verdict are in the repo.
- **Two rounds with swapped sides** — LLM judges can favour a position. A preference that changes with the order is
  not one.
- **The owner decides, not a formula** — two tests can disagree. Writing the reason down keeps the choice honest.
- **One file per kind of search, not per milestone** — each result is stored once, and a new search is a new file. All
  files are rewritten together, so that the times come from one run. Pairs of searches have a file each as well, which is
  easier to read, although it stores each top ten twice.
- **Results in Git** — free, versioned with the code, and readable by the page of spec 0003.
- **30 new queries, not 100** — cheaper and quicker. Without ties, a clear winner needs about 21 to 9, so a small
  difference ends as "no clear winner". New ones rather than those of the first test, so that the tests cover 60 queries
  together.
- **Whole plots** — a match can come late in a plot, and a cut would make a correct film look wrong.

## Verification

- R1, R2: tests with the invented films: one file per search, its content, no plot in it, an older file replaced.
- R3: a test reads the file and checks the counts, duplicates and overlap with `find-expected-films/queries.yaml`.
- R4-R8: tests with the fake embedder: swapped sides, no search name in a packet, each kind of bad answer, two
  rounds that disagree, identical lists, an outdated verdict, a recorded batch that the next `prepare --queries`
  does not repeat, and the sign test at its limit.
- R8, R9: the README's numbers match the saved files.

## Tasks

One PR each, ending with the tour described in `AGENTS.md`.

- [x] T1. `evaluate --save`, and the saved results of keyword and semantic search. Change the `mode` rule in spec
      0001, `evaluation/README.md` and the comment in `api.py`, and add saving the results to T6-T8 of spec 0001
      (R1, R2). **Before T6 of spec 0001.**
- [x] T2. The 30 queries (R3). **After T6 of spec 0001, as is everything below.**
- [x] T3. `judge-found-films prepare` and `record`, the verdicts in `evaluate` and in `evaluation/judge-found-films/results/`, and the judge's
      instructions (R4-R8).
- [x] T4. Run the judging, save the results, update both READMEs; the owner picks the default (R9).
- [x] T5. After T7 of spec 0001: judge the chunked searches, save the results, update the READMEs (R4-R9).
