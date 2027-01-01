# Ideas for later

Rough ideas for better search. None is agreed or planned: to build one, talk it through and write a
[spec](specs/README.md) first. Chunking (T7 of
[spec 0001](specs/0001-film-search.md)) is measured and helped only a little, so look at this list again.

| Idea | Why it might help | Check first |
|---|---|---|
| **Re-rank with a small local model** (a cross-encoder): it reads the query together with each of the best films and reorders them | It sees details that are lost when a plot becomes one vector | How often is the right film in the top 100 at all? A re-ranker cannot add films. How many plots can a laptop CPU read in an acceptable time? |
| **Another embedding model** | It may understand plots better, or read longer ones | Accepted in [spec 0004](specs/0004-second-embedding-model.md) |
| **Pieces and a vector index for the second model** | The index may save more time with its longer vectors. Pieces may help even though it reads whole plots | Build [spec 0004](specs/0004-second-embedding-model.md) first. Is its search too slow, or does it miss scenes deep in long plots? |
| **Weighted hybrid search**: one search counts for more than the other | Hybrid search trusts both equally, even where one is weak | Can the weights be chosen without fitting them to the test queries? |
| **An LLM rewrites the query** before the search | It turns vague words into ones that a plot would use | Is there a free, local model that is good enough? |
| **Better keyword ranking** (BM25) | Rare words count for more than common ones, which Postgres does not do by itself | Which Postgres extension does it need? |
| **Make chunked hybrid search the default** | It scored slightly higher than hybrid search on whole plots in [both tests](../evaluation/README.md), and is as fast | Is the gain worth about 48 more minutes of embedding on a laptop and a second table? It is small enough to be luck, and below the 0.05 that spec 0001 asks for. |

An LLM could also do the re-ranking. It is slower and usually paid, and the test might favour it, because an LLM
found the expected films.

**Testing them.** Try one idea at a time. The more ideas are tested on the same 30 queries, the more likely one wins
by luck. The 30 new queries of [spec 0002](specs/0002-judge-found-films.md) will help.
