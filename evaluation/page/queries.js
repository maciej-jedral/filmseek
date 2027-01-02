// The list of all queries of both tests. What a query opens to is built when it is first opened, because all of them
// together are thousands of links.

import { modelLabels, rowName } from "./charts.js";
import { isChunked, resultsOf, resultsWithReranked, shownSearches } from "./data.js";
import { KINDS, SEARCH_NAMES, capitalised, element } from "./elements.js";

// style.css hides this class until "Show chunked searches" is on. So the switch redraws nothing here, and the
// queries that the visitor opened stay open.
const chunkedClass = (...searches) => (searches.some(isChunked) ? { class: "chunked" } : {});

function filmLink({ id, title }) {
  return element("a", { href: `https://en.wikipedia.org/?curid=${id}` }, title);
}

/** The top ten of one search, with the expected films marked, if the test has any, and a re-ranker's reason. */
function topTen(name, search, films, expectedIds = new Set(), reason = null) {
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
    ...(reason ? [element("p", { class: "reason" }, element("strong", {}, "Why the first one: "), reason)] : []),
  );
}

/** A query of the first test: its expected films, and the top ten of every search. */
function expectedFilmsDetails(data, index) {
  const { expected } = data.keyword.queries[index];
  const ids = new Set(expected.map((film) => film.id));
  const lists = shownSearches(true)
    .flatMap((search) => resultsWithReranked(data, search))
    .map((entry) => {
      const { top, reason } = entry.results.queries[index];
      return topTen(rowName(entry, data), entry.search, top, ids, reason);
    });
  return [
    element("h5", {}, "Expected films"),
    element("ul", {}, ...expected.map((film) => element("li", {}, filmLink(film)))),
    element("div", { class: "lists" }, ...lists),
  ];
}

function verdictText({ better, rounds }, names) {
  if (better === null) return "not judged yet";
  if (better !== "tie") return `${names[better]} won`;
  // Identical lists are a tie that no judge had to look at.
  return rounds.length ? "tie" : "tie, because both lists are the same";
}

/** The verdict on one pair, with the judge's reasons. The names are by search. */
function verdict(comparison, title, names, index) {
  const { first, second } = comparison;
  const query = comparison.queries[index];
  const reasons = query.rounds.map(({ answer, reason }) => {
    const picked = answer === "tie" ? "Tie" : names[answer];
    return element("li", {}, element("strong", {}, `${picked}: `), reason);
  });
  return element(
    "div",
    chunkedClass(first, second),
    element("h5", {}, `${title}: ${verdictText(query, names)}`),
    ...(reasons.length ? [element("ol", { class: "reasons" }, ...reasons)] : []),
  );
}

function verdictWithin(comparison, model, data, index) {
  const pair = `${SEARCH_NAMES[comparison.first]} against ${SEARCH_NAMES[comparison.second].toLowerCase()}`;
  const title = data.models.length > 1 ? `${pair}, ${model.label}` : pair;
  return verdict(comparison, title, SEARCH_NAMES, index);
}

function verdictAcross(comparison, index) {
  const names = modelLabels(comparison);
  const title = `${SEARCH_NAMES[comparison.search]}, ${names[comparison.first]} against ${names[comparison.second]}`;
  return verdict(comparison, title, names, index);
}

/** The top ten of a search for a query of the second test, or undefined if no pair has it. */
function judgedTop(data, search, model, index) {
  // Each pair holds the lists of its two searches, so most lists are in the files several times.
  const within = model.comparisons.find(({ first, second }) => [first, second].includes(search));
  if (within) return within.queries[index].top[search];
  // A model without pairs of its own can still be compared with another model.
  const across = data.acrossModels.find((comparison) => comparison.search === search);
  const name = across && Object.keys(across.sides).find((key) => across.sides[key] === model);
  return name && across.queries[index].top[name];
}

/** A query of the second test: the top ten of every search once, and the verdict on every pair. */
function foundFilmsDetails(data, index) {
  const lists = shownSearches(true)
    .flatMap((search) => resultsOf(data, search))
    // Keyword search has no model of its own, and its list is the same in the files of all of them.
    .map((entry) => ({ entry, top: judgedTop(data, entry.search, entry.model ?? data.models[0], index) }))
    .filter(({ top }) => top)
    .map(({ entry, top }) => topTen(rowName(entry, data), entry.search, top));
  const verdicts = data.models.flatMap((model) =>
    model.comparisons.map((comparison) => verdictWithin(comparison, model, data, index)),
  );
  verdicts.push(...data.acrossModels.map((comparison) => verdictAcross(comparison, index)));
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
