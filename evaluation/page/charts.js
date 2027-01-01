// The charts and tables. Each function returns new elements; main.js puts them on the page.

import { isChunked, resultsOf, shownSearches } from "./data.js";
import { SEARCH_EXPLANATIONS, SEARCH_NAMES, element, milliseconds, percent, table } from "./elements.js";

const hasSeveralModels = (data) => data.models.length > 1;

function swatch(color) {
  return element("span", { class: "swatch", style: `background: ${color}` });
}

/** Which colour is which model. With one model the page needs no such list. */
function legend(data) {
  if (!hasSeveralModels(data)) return [];
  const items = data.models.map((model) => element("li", {}, swatch(model.color), model.name));
  items.push(element("li", {}, swatch("var(--no-model)"), "no model"));
  return [element("ul", { class: "legend", "aria-label": "Colours" }, ...items)];
}

/** "Hybrid", or "Hybrid, bge-small-en-v1.5" if there are several models to tell apart. */
export function rowName({ search, model }, data) {
  const name = SEARCH_NAMES[search];
  return model && hasSeveralModels(data) ? `${name}, ${model.label}` : name;
}

/** One bar with its number. The width is a share of the space, from 0 to 1. */
function bar({ model }, width, number, note, data) {
  const row = element("div", { class: "bar-row" });
  if (model && hasSeveralModels(data)) row.append(element("span", { class: "bar-name" }, model.label));
  const fill = element("span", {
    class: "bar",
    style: `width: ${width * 100}%; background: ${model?.color ?? "var(--no-model)"}`,
  });
  // The number next to the bar says the same, so a screen reader can skip the bar.
  row.append(element("span", { class: "track", "aria-hidden": "true" }, fill), element("strong", {}, number));
  if (note) row.append(element("small", {}, note));
  return row;
}

/** A group of bars for each search, with one bar for each model that has it. */
function barChart(data, showChunked, explain, drawBar) {
  const groups = shownSearches(showChunked).map((search) =>
    element(
      "div",
      { class: "search" },
      element("h3", {}, SEARCH_NAMES[search]),
      ...(explain ? [element("p", {}, SEARCH_EXPLANATIONS[search])] : []),
      ...resultsOf(data, search).map(drawBar),
    ),
  );
  return [...legend(data), ...groups];
}

export function foundChart(data, showChunked, kind) {
  return barChart(data, showChunked, true, (entry) => {
    const { recall } = entry.results.summaries[kind].score;
    return bar(entry, recall, percent(recall), "", data);
  });
}

export function scoresTable(data, showChunked, kind) {
  const entries = shownSearches(showChunked).flatMap((search) => resultsOf(data, search));
  const rows = entries.map((entry) => {
    const { score, precision } = entry.results.summaries[kind];
    const numbers = [score.recall, score.reciprocal_rank, precision].map((number) => number.toFixed(2));
    return [rowName(entry, data), ...numbers];
  });
  return [table(["Search", "Recall@10", "MRR@10", "Precision@10"], rows)];
}

function conclusion({ clear_winner: winner, queries, tallies }, names) {
  const missing = tallies.overall.not_judged;
  // The files have no winner in both cases, but "no clear winner" would be wrong while judging goes on.
  if (missing > 0) return `Not fully judged yet: ${missing} of ${queries.length} missing`;
  // judgeNote explains the asterisk.
  return winner === null ? "No clear winner*" : `${names[winner]} is better`;
}

/** One pair of searches: wins of the first, ties, and wins of the second. The names and colours are by search. */
function comparisonBar(comparison, names, colors) {
  const { first, second, tallies } = comparison;
  const { first_wins: firstWins, ties, second_wins: secondWins, not_judged: notJudged } = tallies.overall;
  const parts = [
    [firstWins, `background: ${colors[first]}`, "won-first"],
    [ties, "", "ties"],
    [notJudged, "", "not-judged"],
    [secondWins, `background: ${colors[second]}`, "won-second"],
  ];
  const spoken = `${names[first]} won ${firstWins}, ${names[second]} won ${secondWins}, ${ties} ties, ${notJudged} not judged.`;
  return element(
    "div",
    { class: "comparison" },
    element("span", { class: "first" }, names[first]),
    element(
      "div",
      { class: "split-bar", role: "img", "aria-label": spoken },
      ...parts
        .filter(([count]) => count > 0)
        .map(([count, style, kind]) => element("span", { class: kind, style: `flex-grow: ${count}; ${style}` }, String(count))),
    ),
    element("span", { class: "second" }, names[second]),
    element("strong", { class: "conclusion" }, conclusion(comparison, names)),
  );
}

/** The searches of one model against each other. */
function comparisonWithin(comparison, model) {
  const color = (search) => (search === "keyword" ? "var(--no-model)" : model.color);
  const { first, second } = comparison;
  return comparisonBar(comparison, SEARCH_NAMES, { [first]: color(first), [second]: color(second) });
}

export function judgeChart(data, showChunked) {
  const judged = data.models.filter((model) => model.comparisons.length > 0);
  const parts = judged.flatMap((model) => [
    ...(hasSeveralModels(data) ? [element("h3", {}, swatch(model.color), model.label)] : []),
    ...model.comparisons
      .filter(({ first, second }) => showChunked || !(isChunked(first) || isChunked(second)))
      .map((comparison) => comparisonWithin(comparison, model)),
  ]);
  const all = [...judged.flatMap((model) => model.comparisons), ...data.acrossModels];
  if (all.some(({ tallies }) => tallies.overall.not_judged > 0)) {
    parts.unshift(element("p", {}, element("small", {}, "A part with a dashed border is queries that are not judged yet.")));
  }
  return parts;
}

/** The labels of the two models in a comparison, by the names that its file uses for the searches. */
export function modelLabels({ sides }) {
  return Object.fromEntries(Object.entries(sides).map(([search, model]) => [search, model.label]));
}

/** Two models that run the same kind of search, against each other. Empty with one model. */
export function modelsChart(data) {
  if (data.acrossModels.length === 0) return [];
  return [
    element("h3", {}, "One model against the other"),
    element("p", {}, "Here both sides run the same kind of search, and only the model differs."),
    ...data.acrossModels.flatMap((comparison) => {
      const colors = Object.entries(comparison.sides).map(([search, model]) => [search, model.color]);
      return [
        element("h4", {}, SEARCH_NAMES[comparison.search]),
        comparisonBar(comparison, modelLabels(comparison), Object.fromEntries(colors)),
      ];
    }),
  ];
}

/** How often luck alone gives a split at least this uneven: the sign test, as in clear_winner in Python. */
function chanceOfLuck({ first_wins: first, second_wins: second }) {
  const wins = first + second;
  // ways is how many of the 2^wins equally likely outcomes give one side exactly this number of wins.
  let ways = 1;
  let sum = 0;
  for (let count = 0; count <= Math.min(first, second); count += 1) {
    sum += ways;
    ways = (ways * (wins - count)) / (count + 1);
  }
  // Twice, because luck could favour either side.
  return Math.min(1, (2 * sum) / 2 ** wins);
}

/** What the asterisk after "No clear winner" means, with the comparison of the models as the example. */
export function judgeNote(data) {
  const examples = data.acrossModels
    .filter(({ clear_winner: winner, tallies }) => winner === null && tallies.overall.not_judged === 0)
    .map(({ search, tallies }) => {
      const { first_wins: first, second_wins: second } = tallies.overall;
      const chance = percent(chanceOfLuck(tallies.overall));
      return ` For the two models in ${SEARCH_NAMES[search].toLowerCase()} search (${first} against ${second}), it is ${chance}.`;
    });
  const rule =
    "* Without counting ties, luck alone would give a difference at least this large 5% of the time or more. " +
    "We name a winner only below 5%, a common limit in research (p < 0.05).";
  return [element("p", {}, element("small", {}, rule, ...examples))];
}

export function speedChart(data, showChunked) {
  const overall = (entry) => entry.results.summaries.overall;
  const shown = shownSearches(showChunked).flatMap((search) => resultsOf(data, search));
  const slowest = Math.max(...shown.map((entry) => overall(entry).total_ms));
  return barChart(data, showChunked, false, (entry) => {
    const { total_ms: total, embedding_ms: embedding, database_ms: database } = overall(entry);
    const note = entry.model
      ? `embedding ${milliseconds(embedding)}, database ${milliseconds(database)}`
      : `database ${milliseconds(database)}`;
    return bar(entry, total / slowest, milliseconds(total), note, data);
  });
}

/** The share of exact search's top tens that the search with an index found as well. */
function sameFilms(exact, indexed) {
  let same = 0;
  let all = 0;
  exact.queries.forEach(({ top }, index) => {
    const found = new Set(indexed.queries[index].top.map((film) => film.id));
    same += top.filter((film) => found.has(film.id)).length;
    all += top.length;
  });
  return same / all;
}

export function indexTable(data, showChunked) {
  const entries = shownSearches(showChunked)
    .filter((search) => search !== "keyword")
    .flatMap((search) => resultsOf(data, search))
    // Not every model is measured with an index.
    .filter((entry) => entry.model.results[`${entry.search}-indexed`]);
  const rows = entries.map((entry) => {
    const indexed = entry.model.results[`${entry.search}-indexed`];
    const before = entry.results.summaries.overall.total_ms;
    const after = indexed.summaries.overall.total_ms;
    const change = Math.round((after / before - 1) * 100);
    return [
      rowName(entry, data),
      milliseconds(before),
      milliseconds(after),
      `${change > 0 ? "+" : ""}${change}%`,
      percent(sameFilms(entry.results, indexed)),
    ];
  });
  return [table(["Search", "Exact", "Index", "Change", "Same films"], rows)];
}

/** When each part was measured, and a warning if that makes the times unfair to compare. */
export function runs(data) {
  const measured = [
    ["Keyword search", [data.keyword]],
    ...data.models.map((model) => [model.name, Object.values(model.results)]),
  ];
  const format = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeStyle: "short", timeZone: "UTC" });
  const items = measured.map(([name, [results]]) =>
    element("li", {}, `${name}: ${format.format(new Date(results.saved_at))} UTC, ${results.films.toLocaleString("en")} films`),
  );

  const files = measured.flatMap(([, results]) => results);
  const differs = (field) => new Set(files.map((results) => results[field])).size > 1;
  const reasons = [
    ...(differs("saved_at") ? ["in different runs"] : []),
    ...(differs("films") ? ["on different numbers of films"] : []),
  ];
  const warning = reasons.length
    ? `These times cannot be compared fairly: they were measured ${reasons.join(" and ")}.`
    : "";
  return { items, warning };
}
