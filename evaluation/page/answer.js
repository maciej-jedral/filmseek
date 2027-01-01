// The sentences at the top of the page. They are all worked out from the saved files.

import { isChunked, resultsOf, shownSearches } from "./data.js";
import { KINDS, SEARCH_NAMES, element, percent } from "./elements.js";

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

const capitalised = (text) => text[0].toUpperCase() + text.slice(1);

function nameOf({ search, model }, data) {
  const name = `${SEARCH_NAMES[search].toLowerCase()} search`;
  return model && data.models.length > 1 ? `${name} with ${model.label}` : name;
}

/** How the judge sees a search in one comparison with another. */
function judgeOpinion(comparison, search) {
  if (comparison.tallies.overall.not_judged > 0) return "not fully judged yet";
  if (comparison.clear_winner === null) return "no clear winner";
  return comparison.clear_winner === search ? "preferred" : "not preferred";
}

function judgeSentences({ search, model }) {
  const comparisons = model.comparisons.filter(
    ({ first, second }) => [first, second].includes(search) && !isChunked(first) && !isChunked(second),
  );
  return [
    element("p", {}, "An LLM judge compared its results with those of the other searches:"),
    element(
      "ul",
      {},
      ...comparisons.map((comparison) => {
        const other = comparison.first === search ? comparison.second : comparison.first;
        return element(
          "li",
          {},
          `against ${SEARCH_NAMES[other].toLowerCase()} search: `,
          element("strong", {}, judgeOpinion(comparison, search)),
        );
      }),
    ),
  ];
}

export function answer(data) {
  const all = shownSearches(true).flatMap((search) => resultsOf(data, search));
  const whole = all.filter((entry) => !isChunked(entry.search));
  const winners = best(whole);
  const [winner] = winners;
  const names = capitalised(joined(winners.map((entry) => nameOf(entry, data))));

  const parts = [
    element("h2", {}, winners.length === 1 ? `${names} finds the most expected films.` : `${names} share first place.`),
    element(
      "p",
      {},
      "On average, ",
      element("strong", {}, percent(overallRecall(winner))),
      " of the films that a query should find are in the top ten. This compares the searches on whole plots.",
    ),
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

  if (winners.length === 1 && winner.model) parts.push(...judgeSentences(winner));

  for (const [kind, name] of Object.entries(KINDS)) {
    if (whole.every((entry) => entry.results.summaries[kind].score.recall === 0)) {
      parts.push(element("p", {}, `No search on whole plots found any expected film for ${name}.`));
    }
  }
  return parts;
}
