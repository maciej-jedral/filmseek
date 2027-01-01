// The list of all queries of both tests. What a query opens to is built when it is first opened, because all of them
// together are thousands of links.

import { rowName } from "./charts.js";
import { isChunked, resultsOf, shownSearches } from "./data.js";
import { KINDS, SEARCH_NAMES, capitalised, element } from "./elements.js";

// style.css hides this class until "Show chunked searches" is on. So the switch redraws nothing here, and the
// queries that the visitor opened stay open.
const chunkedClass = (...searches) => (searches.some(isChunked) ? { class: "chunked" } : {});

function filmLink({ id, title }) {
  return element("a", { href: `https://en.wikipedia.org/?curid=${id}` }, title);
}

/** The top ten of one search, with the expected films marked, if the test has any. */
function topTen(name, search, films, expectedIds = new Set()) {
  const items = films.map((film) =>
    expectedIds.has(film.id)
      ? element("li", { class: "expected" }, filmLink(film), " ", element("span", { class: "mark" }, "✓ expected"))
      : element("li", {}, filmLink(film)),
  );
  return element(
    "div",
    chunkedClass(search),
    element("h5", {}, name),
    films.length ? element("ol", {}, ...items) : element("p", {}, "No films found."),
  );
}

/** A query of the first test: its expected films, and the top ten of every search. */
function expectedFilmsDetails(data, index) {
  const { expected } = data.keyword.queries[index];
  const ids = new Set(expected.map((film) => film.id));
  const lists = shownSearches(true)
    .flatMap((search) => resultsOf(data, search))
    .map((entry) => topTen(rowName(entry, data), entry.search, entry.results.queries[index].top, ids));
  return [
    element("h5", {}, "Expected films"),
    element("ul", {}, ...expected.map((film) => element("li", {}, filmLink(film)))),
    element("div", { class: "lists" }, ...lists),
  ];
}

function verdictText({ better, rounds }) {
  if (better === null) return "not judged yet";
  if (better !== "tie") return `${SEARCH_NAMES[better]} won`;
  // Identical lists are a tie that no judge had to look at.
  return rounds.length ? "tie" : "tie, because both lists are the same";
}

function verdict(comparison, model, data, index) {
  const { first, second } = comparison;
  const query = comparison.queries[index];
  const pair = `${SEARCH_NAMES[first]} against ${SEARCH_NAMES[second].toLowerCase()}`;
  const reasons = query.rounds.map(({ answer, reason }) => {
    const picked = answer === "tie" ? "Tie" : SEARCH_NAMES[answer];
    return element("li", {}, element("strong", {}, `${picked}: `), reason);
  });
  return element(
    "div",
    chunkedClass(first, second),
    element("h5", {}, data.models.length > 1 ? `${pair}, ${model.label}` : pair, `: ${verdictText(query)}`),
    ...(reasons.length ? [element("ol", { class: "reasons" }, ...reasons)] : []),
  );
}

/** A query of the second test: the top ten of every search once, and the verdict on every pair. */
function foundFilmsDetails(data, index) {
  // Each pair holds the lists of its two searches, so most lists are in the files several times.
  const topOf = (model, search) =>
    model.comparisons.find(({ first, second }) => [first, second].includes(search)).queries[index].top[search];
  const lists = shownSearches(true)
    .flatMap((search) => resultsOf(data, search))
    // A model without judged pairs has no lists for these queries.
    .filter(({ model }) => model === null || model.comparisons.length > 0)
    // Keyword search has no model of its own, and its list is the same in the files of all of them.
    .map((entry) => topTen(rowName(entry, data), entry.search, topOf(entry.model ?? data.models[0], entry.search)));
  const verdicts = data.models.flatMap((model) =>
    model.comparisons.map((comparison) => verdict(comparison, model, data, index)),
  );
  return [element("div", { class: "lists" }, ...lists), ...verdicts];
}

/** One test: a closed list of its queries, grouped by kind. */
function testList(name, queries, makeDetails) {
  const groups = Object.entries(KINDS).map(([kind, kindName]) => {
    const items = queries.flatMap(({ category, query }, index) => {
      if (category !== kind) return [];
      const item = element("details", { class: "query" }, element("summary", {}, query));
      item.addEventListener("toggle", () => item.append(...makeDetails(index)), { once: true });
      return [item];
    });
    return element("div", {}, element("h4", {}, capitalised(kindName)), ...items);
  });
  return element("details", {}, element("summary", {}, `${name}: ${queries.length} queries`), ...groups);
}

export function allQueries(data) {
  return [
    testList("Films found", data.keyword.queries, (index) => expectedFilmsDetails(data, index)),
    testList("The judge’s results", data.models[0].comparisons[0].queries, (index) => foundFilmsDetails(data, index)),
  ];
}
