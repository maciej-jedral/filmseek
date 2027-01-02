// The sentences at the top of the page. They are all worked out from the saved files.

import { ONLY_MEASURED, totalSeconds } from "./charts.js";
import { isChunked, resultsWithReranked, shownSearches } from "./data.js";
import { KINDS, RERANKER_NAMES, SEARCH_NAMES, capitalised, element, percent, seconds } from "./elements.js";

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

/** What re-ranking is, and the best search without it. Empty if no re-ranked search is named at the top. */
function withoutReranking(winners, whole, data) {
  const reranked = winners.find((entry) => entry.reranker);
  if (!reranked) return [];
  const others = best(whole.filter((entry) => !entry.reranker));
  const names = joined(others.map((entry) => nameOf(entry, data)));
  const base = nameOf({ ...reranked, reranker: null }, data);
  return [
    element(
      "p",
      {},
      `Here a Claude model re-ranks: it picks the best ten of the first ${reranked.results.queries[0].search_top.length} ` +
        `films of ${base}. Without re-ranking, ${names} ${others.length === 1 ? "finds" : "find"} the most: `,
      element("strong", {}, percent(overallRecall(others[0]))),
      ".",
    ),
    element("p", {}, element("small", {}, ONLY_MEASURED)),
  ];
}

export function answer(data) {
  const all = shownSearches(true).flatMap((search) => resultsWithReranked(data, search));
  const whole = all.filter((entry) => !isChunked(entry.search));
  const winners = best(whole);
  const [winner] = winners;
  const names = capitalised(joined(winners.map((entry) => nameOf(entry, data))));

  const facts = [
    fact(percent(overallRecall(winner)), "of the films that a query should find are in the top ten, on average"),
  ];
  // The judge has seen no re-ranked search.
  if (winners.length === 1 && winner.model && !winner.reranker) facts.push(...judgeFacts(winner));
  for (const entry of winners.filter(({ reranker }) => reranker)) {
    facts.push(fact(seconds(totalSeconds(entry)), `for a search with ${RERANKER_NAMES[entry.reranker]}`));
  }

  const parts = [
    element("h2", {}, winners.length === 1 ? `${names} finds the most expected films.` : `${names} share first place.`),
    element("ul", { class: "facts" }, ...facts),
    ...withoutReranking(winners, whole, data),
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
