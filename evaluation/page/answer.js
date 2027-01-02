// The sentences at the top of the page. They are all worked out from the saved files.

import { ONLY_MEASURED, estimatedSeconds } from "./charts.js";
import { isChunked, resultsWithReranked, shownSearches } from "./data.js";
import { KINDS, RERANKER_NAMES, SEARCH_NAMES, capitalised, element, percent, wholeSeconds } from "./elements.js";

const overallRecall = (entry) => entry.results.summaries.overall.score.recall;

/** The entries with the highest recall. There can be several, because equal ones are all named. */
function best(entries) {
  const highest = Math.max(...entries.map(overallRecall));
  // Averages of the same scores can differ in their last digits.
  return entries.filter((entry) => highest - overallRecall(entry) < 1e-9);
}

function joined(names) {
  return new Intl.ListFormat("en", { type: "conjunction" }).format(names);
}

function nameOf({ search, model, reranker }, data) {
  const name = `${SEARCH_NAMES[search].toLowerCase()} search`;
  if (reranker) return `${name} + ${RERANKER_NAMES[reranker]}`;
  return model && data.models.length > 1 ? `${name} with ${model.label}` : name;
}

/** How the judge sees a search in one comparison with another. */
function judgeOpinion(comparison, search) {
  if (comparison.tallies.overall.not_judged > 0) return "Not fully judged yet";
  if (comparison.clear_winner === null) return "No clear winner";
  return comparison.clear_winner === search ? "Preferred" : "Not preferred";
}

/** A short fact in large letters, with its explanation below. */
function fact(value, explanation) {
  return element("li", {}, element("strong", {}, value), " ", element("span", {}, explanation));
}

function judgeFacts({ search, model }) {
  return model.comparisons
    .filter(({ first, second }) => [first, second].includes(search) && !isChunked(first) && !isChunked(second))
    .map((comparison) => {
      const other = comparison.first === search ? comparison.second : comparison.first;
      const explanation = `against ${SEARCH_NAMES[other].toLowerCase()} search, says an LLM judge`;
      return fact(judgeOpinion(comparison, search), explanation);
    });
}

/** Which model the judge prefers for hybrid search, the default kind. Empty with one model. */
function modelOpinion(data) {
  return data.acrossModels
    .filter(({ search }) => search === "hybrid")
    .map(({ first, second, sides, tallies, clear_winner: winner }) => {
      const both = `${sides[first].label} and ${sides[second].label}`;
      if (tallies.overall.not_judged > 0) return `The judge has not finished comparing ${both} for hybrid search.`;
      if (winner === null) return `For hybrid search, the judge sees no clear winner between ${both}.`;
      const loser = winner === first ? second : first;
      return `For hybrid search, the judge prefers ${sides[winner].label} to ${sides[loser].label}.`;
    })
    .map((text) => element("p", {}, text));
}

/** The headline. Several re-ranked searches are named together, because their full names are long. */
function headline(winners, data) {
  const [first] = winners;
  if (winners.every(({ reranker }) => reranker)) {
    const who = winners.length === 1 ? RERANKER_NAMES[first.reranker] : "Claude";
    return `${SEARCH_NAMES[first.search]} search, re-ranked by ${who}, finds the most expected films.`;
  }
  const names = capitalised(joined(winners.map((entry) => nameOf(entry, data))));
  return winners.length === 1 ? `${names} finds the most expected films.` : `${names} share first place.`;
}

/** The time of the winners that are re-ranked, and the best search without re-ranking. */
function rerankingFacts(reranked, whole, data) {
  const times = reranked.map((entry) => Math.round(estimatedSeconds(entry)));
  const [fastest, slowest] = [Math.min(...times), Math.max(...times)];
  const time = `~${fastest === slowest ? "" : `${fastest} to `}${wholeSeconds(slowest)}`;
  const others = best(whole.filter((entry) => !entry.reranker));
  return [
    fact(time, `for a search${reranked.length > 1 ? ", depending on the model" : ""}. This is an estimate`),
    fact(percent(overallRecall(others[0])), `without re-ranking, by ${joined(others.map((entry) => nameOf(entry, data)))}`),
  ];
}

/** What re-ranking is, and which models share first place. */
function rerankingText(reranked) {
  const films = reranked[0].results.queries[0].search_top.length;
  const names = joined(reranked.map(({ reranker }) => RERANKER_NAMES[reranker]));
  const text = `Re-ranking: a Claude model reads the first ${films} films that the search found, and picks the best ten.`;
  return [
    element("p", {}, text, reranked.length > 1 ? ` ${names} do equally well.` : ""),
    element("p", {}, element("small", {}, ONLY_MEASURED)),
  ];
}

export function answer(data) {
  const all = shownSearches(true).flatMap((search) => resultsWithReranked(data, search));
  const whole = all.filter((entry) => !isChunked(entry.search));
  const winners = best(whole);
  const [winner] = winners;
  const reranked = winners.filter(({ reranker }) => reranker);

  const facts = [
    fact(percent(overallRecall(winner)), "of the films that a query should find are in the top ten, on average"),
  ];
  // The judge has seen no re-ranked search.
  if (winners.length === 1 && winner.model && !winner.reranker) facts.push(...judgeFacts(winner));
  if (reranked.length > 0) facts.push(...rerankingFacts(reranked, whole, data));

  const parts = [
    element("h2", {}, headline(winners, data)),
    element("ul", { class: "facts" }, ...facts),
    ...(reranked.length > 0 ? rerankingText(reranked) : []),
    element("p", {}, "This compares the searches on whole plots."),
    ...modelOpinion(data),
  ];

  const bestChunked = best(all.filter((entry) => isChunked(entry.search)));
  if (overallRecall(bestChunked[0]) - overallRecall(winner) > 1e-9) {
    const chunkedNames = joined(bestChunked.map((entry) => nameOf(entry, data)));
    const verb = bestChunked.length === 1 ? "scores" : "score";
    parts.push(
      element(
        "p",
        {},
        `With long plots split into pieces, ${chunkedNames} ${verb} higher: `,
        element("strong", {}, percent(overallRecall(bestChunked[0]))),
        ".",
      ),
    );
  }

  for (const [kind, name] of Object.entries(KINDS)) {
    if (whole.every((entry) => entry.results.summaries[kind].score.recall === 0)) {
      parts.push(element("p", {}, `No search on whole plots found any expected film for ${name}.`));
    }
  }
  return parts;
}
