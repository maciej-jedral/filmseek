# The search test

`filmseek evaluate` measures which kind of search finds films best. It works like an exam with an answer key:
30 queries, each with the films that a good search should return. This page describes the test, the reasons
behind it, and how far to trust it. The exact rules are in [spec 0001](../docs/specs/0001-film-search.md).

## The files

There are two tests, and each asks a different question. An LLM helps with both.

| Test | Question | File | What is in it |
|---|---|---|---|
| Answer key | Did the search find the films that fit? | [`films-found-by-llm.yaml`](answer-key/films-found-by-llm.yaml) | the 30 queries, each with the films Claude found without this project's searches |
| | | [`films-found-by-search.yaml`](answer-key/films-found-by-search.yaml) | for the same queries: the films our searches found, and whether Claude decided that they fit |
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

Each query has two lists of expected films, and both are scored:

| List | What is in it | Strength | Weakness |
|---|---|---|---|
| Independent | films found by text-searching and reading the plots, without this project's searches | does not depend on the searches it measures | misses good films |
| Extended | the independent list, plus films that the searches found and that fit | gives credit for good films we did not think of | scores look too high, because every added film was found by some search |

**Why two?** With only the independent list, a good film that we did not think of counts as wrong. For example,
*If I Had Known I Was a Genius* clearly fits "the burden of being an extraordinarily gifted child", but was not
on the list. With only films that the searches found, the test would depend entirely on what it measures. When
both lists prefer the same kind of search, the result is easier to trust. When they do not, there is no clear winner.

## How the extended list is made

1. Take the best films of each kind of search: 30 for a theme query, 10 for the others.
2. Mix them and hide which search found which film.
3. Claude, an LLM, decides for each film: fits, partly fits, or does not fit. It reads the opening of every plot,
   and more of the plot when the film might fit. For exact queries it searches the whole plot for the name. For
   themes it also searches the rest of the rejected plots for telling words, such as "juror" or "dementia".
4. Films that fit are added. Films are never removed.

- **Why this way?** It is called *pooling*, and it is the usual way to build such tests. Reading all 41,892
  plots for every query would be better, but is far too much work.
- **Why 30 for themes?** Scores look only at the top ten, but a good film at place 25 should be known, so that
  it counts as missed. Most plot and exact queries have one or two right answers, so 10 is enough there.
- **Why hide the search?** So that the judge cannot favour one.
- **Why does "partly fits" not count?** It keeps the rule simple: a film is on the list only when it clearly fits.
- **What about a new kind of search?** Its films are judged in the same way before it is scored. Otherwise it
  would lose points for good films that nobody has judged yet.

Every judgement is kept in [`answer-key/films-found-by-search.yaml`](answer-key/films-found-by-search.yaml). Of the 978 films judged so far,
3 fit and 26 partly fit. Hybrid search brought 53 of them: none fits and 4 partly fit. `filmseek unjudged` lists the
films that still need a judgement.

## The scores

| Score | Question it answers |
|---|---|
| Recall@10 | How many of the expected films are in the top ten? This shows what was missed. |
| MRR@10 | How high is the first expected film? |
| Precision@10 | How many of the ten films fit? This shows how good the results are. |

Recall and precision are both needed: grading only the returned films would say nothing about the ones that were missed.

Keyword search is the default for now. It was chosen before hybrid search existed, because it then had the highest
recall@10 on the extended list; hybrid search now scores higher. The project's owner will choose again once a
second test, described in [spec 0002](../docs/specs/0002-compare-searches.md), has compared the searches side by side.

## The saved results

`filmseek evaluate --save` also writes the results to [`results/`](results), one file for each kind of search:

| File | What was measured |
|---|---|
| [`keyword.json`](results/keyword.json) | keyword search |
| [`semantic.json`](results/semantic.json) | semantic search on whole plots |
| [`hybrid.json`](results/hybrid.json) | hybrid search: keyword and semantic search on whole plots, merged |

A file holds the scores and median times, overall and per category, and for every query the top ten, the missed
films and the films that nobody has judged. Saving again replaces all the files, so their times always come from the
same run; Git keeps the older ones. On the same films, embeddings and code the scores stay the same, and only the
times differ.

## The queries for the compare-searches test

The second test, which is not built yet, will show an LLM the results of two searches and ask which are better. It has its
own 30 queries in [`compare-searches/queries.yaml`](compare-searches/queries.yaml), again ten of each kind:

- **Plot and exact queries were written from films drawn at random**, so that they are not all famous. Claude
  read the first 50 films of a random order, most of them only in part, and chose 20 with a distinct story or a
  rare name. Films on an extended list were not in the draw. Each query names the film it was written from,
  but that film is not the only right answer.
- **Theme queries were not written from any film**, though Claude had just read those 50.
- **No search had run these queries when they were written**, and their wording never changes.

To repeat the draw, sort the films by `md5(id || '-side-by-side')`, without those on an extended list.

## How far to trust it

- **No person has checked the judgements.** An LLM made them, and researchers disagree on whether that can
  replace human judges ([for](https://arxiv.org/html/2411.08275v1),
  [against](https://arxiv.org/html/2409.15133v2)). We chose it because it is quick and needs no paid API.
- **The judge is consistent on clear cases, less so on close ones.** A second Claude judged some films again without
  seeing the first answers. It agreed on 39 of 40 random films, but nearly all of those clearly do not fit. Of the 25 films
  first judged "fits" or "partly fits", it agreed on 18: all 3 that fit, and 15 of the 22 that partly fit. It would
  add four more films, such as *Ladybug Ladybug* for the nuclear war query. The first answers stay, because
  adding those four would not change which search scores higher. This shows consistency, not that the answers are right.
- **Most rejected plots were not read to the end.** A film that fits only because of a late turn may be missed.
- **Compare the scores; do not take them as absolute.** A recall of 0.40 does not mean that a search finds 40%
  of all good films. Good films that nobody found stay unknown.
- **Only large differences mean something.** Thirty queries is a small test.
- **Text-searching the plots may favour keyword search** in the independent list. Trying many different words for
  each idea makes this smaller.
- **The wider independent lists were made after the first scores were seen**, along with some search results for six queries.
  Films known only from those results are not on the independent list.
- **Hiding the search is not perfect.** Results that repeat the query's words look like keyword search. The 53 films
  judged for hybrid search could only come from it, because those of the other two were judged before. The second
  judge has not checked these 53.

## Further reading

We read summaries of these papers, not the full texts.

- [How reliable are the results of large-scale information retrieval experiments?](https://www.cs.cornell.edu/courses/cs574/2002fa/assignments.org/zobel-sigir98.pdf)
  (Zobel, 1998): pooling misses good results, but still compares searches fairly well.
- [BEIR](https://arxiv.org/pdf/2104.08663) (2021): a well-known benchmark where every search's score rose once
  unjudged results were judged, without showing which search had found them.
- [Thakur et al.](https://cs.uwaterloo.ca/~jimmylin/publications/Thakur_etal_SIGIR2024.pdf) (2024): newer
  kinds of search can lose many points when their results are unjudged.
