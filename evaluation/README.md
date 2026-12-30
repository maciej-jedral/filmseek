# The search test

`filmseek evaluate` measures which kind of search finds films best. It works like an exam with an answer key:
30 queries, each with the films that a good search should return. This page describes the test, the reasons
behind it, and how far to trust it. The exact rules are in [spec 0001](../docs/specs/0001-film-search.md).

## The files

There are two tests, and each asks a different question. An LLM helps with both.

| Test | Question | File | What is in it |
|---|---|---|---|
| Answer key | Did the search find the films that fit? | [`films-found-by-llm.yaml`](answer-key/films-found-by-llm.yaml) | the 30 queries, each with the films Claude found without this project's searches |
| Compare searches | Which of two searches gave the better list? | [`queries.yaml`](compare-searches/queries.yaml) | 30 other queries, without expected films. The rest of this test is not built yet |

[`results/`](results) holds the scores that `filmseek evaluate` calculates. Except for the section on the
compare-searches queries, the rest of this page is about the answer key.

## The queries

[`answer-key/films-found-by-llm.yaml`](answer-key/films-found-by-llm.yaml) has ten queries of each kind, because each kind is hard in a different way:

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

Keyword search is the default for now. It was chosen before hybrid search existed, because it then had the highest
recall@10; hybrid search now scores higher. The project's owner will choose again once a
second test, described in [spec 0002](../docs/specs/0002-compare-searches.md), has compared the searches side by side.

## The saved results

`filmseek evaluate --save` also writes the results to [`results/`](results), one file for each kind of search:

| File | What was measured |
|---|---|
| [`keyword.json`](results/keyword.json) | keyword search |
| [`semantic.json`](results/semantic.json) | semantic search on whole plots |
| [`hybrid.json`](results/hybrid.json) | hybrid search: keyword and semantic search on whole plots, merged |

A file holds the scores and median times, overall and per category, and for every query the top ten and the missed
films. Saving again replaces all the files, so their times always come from the
same run; Git keeps the older ones. On the same films, embeddings and code the scores stay the same, and only the
times differ.

## The queries for the compare-searches test

The second test, which is not built yet, will show an LLM the results of two searches and ask which are better. It has its
own 30 queries in [`compare-searches/queries.yaml`](compare-searches/queries.yaml), again ten of each kind:

- **Plot and exact queries were written from films drawn at random**, so that they are not all famous. Claude
  read the first 50 films of a random order, most of them only in part, and chose 20 with a distinct story or a
  rare name. Expected films of the first test were not in the draw. Each query names the film it was written from,
  but that film is not the only right answer.
- **Theme queries were not written from any film**, though Claude had just read those 50.
- **No search had run these queries when they were written**, and their wording never changes.

To repeat the draw, sort the films by `md5(id || '-side-by-side')`, without the expected films of the first
test and these three, which were on its list at the time: 1099277, 4667507 and 13413539.

## How far to trust it

- **An LLM made the list.** The project's owner accepted it, but nobody has checked every film against its plot.
- **Compare the scores; do not take them as absolute.** A recall of 0.40 does not mean that a search finds 40%
  of all good films. Good films that nobody found stay unknown.
- **Only large differences mean something.** Thirty queries is a small test.
- **Text-searching the plots may favour keyword search.** Trying many different words for
  each idea makes this smaller.
- **The list was widened after the first scores were seen**, along with some search results for six queries.
  Films known only from those results are not on the list.

## Further reading

We read summaries of these papers, not the full texts.

- [How reliable are the results of large-scale information retrieval experiments?](https://www.cs.cornell.edu/courses/cs574/2002fa/assignments.org/zobel-sigir98.pdf)
  (Zobel, 1998): pooling misses good results, but still compares searches fairly well.
- [BEIR](https://arxiv.org/pdf/2104.08663) (2021): a well-known benchmark where every search's score rose once
  unjudged results were judged, without showing which search had found them.
- [Thakur et al.](https://cs.uwaterloo.ca/~jimmylin/publications/Thakur_etal_SIGIR2024.pdf) (2024): newer
  kinds of search can lose many points when their results are unjudged.
