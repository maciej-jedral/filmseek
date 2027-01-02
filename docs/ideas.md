# Ideas for later

Rough ideas for better search. None is agreed or planned: to build one, talk it through and write a
[spec](specs/README.md) first. Two ideas are
done: chunking (T7 of [spec 0001](specs/0001-film-search.md)) helped only a little, and a second embedding model
([spec 0004](specs/0004-second-embedding-model.md)) helped enough to become the default.

| Idea | Why it might help | Check first |
|---|---|---|
| **Re-rank with Voyage's `rerank-2.5`** inside the search: hybrid search finds 100 films, and this model, made only for re-ranking, puts the best ten first. The owner wants to try this one | Claude models raised recall@10 from 0.45 to 0.79 this way ([spec 0005](specs/0005-claude-rerankers.md)), but would take an estimated 4 to 10 seconds. Published tests give `rerank-2.5` about half a second for 100 texts | How long does it take with whole plots, and what does a search cost? Every query and its 100 plots would go to Voyage, while today queries stay on this machine ([ADR 0005](adr/0005-voyage-films-local-queries.md)). What does the search do when Voyage does not answer? |
| **Re-rank with a small local model** (a cross-encoder): it reads the query together with each of the best films and reorders them | It sees details that are lost when a plot becomes one vector | The top 100 of hybrid search has 0.79 of the expected films, and a re-ranker cannot add others. The two that were tried took 5 and 16 seconds ([spec 0005](specs/0005-claude-rerankers.md)). How many plots can a laptop CPU read in an acceptable time? |
| **Judge semantic against hybrid search with `voyage-4-large`** | Its semantic search finds 0.49 of the expected films for themes, and its hybrid search only 0.29, so keyword search may now do harm there | Hybrid search is still better at exact names (0.85 against 0.60), and slightly better overall. Is a judging of up to 60 packets worth it? |
| **Pieces and a vector index for `voyage-4-large`** | The index may save more time with its longer vectors. Pieces may help even though it reads whole plots | Comparing the query with every film takes about 170 ms of the 525 ms of hybrid search, so an index can save at most that. Does the model miss scenes deep in long plots? |
| **Weighted hybrid search**: one search counts for more than the other | Hybrid search trusts both equally, even where one is weak, such as keyword search at themes | Can the weights be chosen without fitting them to the test queries? |
| **An LLM rewrites the query** before the search | It turns vague words into ones that a plot would use | Is there a free, local model that is good enough? |
| **Better keyword ranking** (BM25) | Rare words count for more than common ones, which Postgres does not do by itself | Which Postgres extension does it need? |

Re-ranking with Claude models was measured ([results](../evaluation/README.md#with-re-ranking)) but is not a plan: it is slow
and usually paid, and the test might favour it, because Claude found the expected films.

**Testing them.** Try one idea at a time. The more ideas are tested on the same 30 queries, the more likely one wins
by luck. The 30 new queries of [spec 0002](specs/0002-judge-found-films.md) will help.
