// Names, number formats and small HTML builders that the other modules share.

// Every search that the page shows, in its order.
export const SEARCH_NAMES = {
  keyword: "Keyword",
  semantic: "Semantic",
  hybrid: "Hybrid",
  "semantic-chunked": "Chunked semantic",
  "hybrid-chunked": "Chunked hybrid",
};

export const SEARCH_EXPLANATIONS = {
  keyword: "Finds plots that share words with the query.",
  semantic: "Finds plots with a similar meaning.",
  hybrid: "Merges the results of keyword and semantic search.",
  "semantic-chunked": "Semantic search on pieces of plots; the best piece counts.",
  "hybrid-chunked": "Merges the results of keyword and chunked semantic search.",
};

// The Claude models that re-rank the films of a search, by their ids in the files. \u00a0 is a space that never
// breaks a line, so that a name and its number stay together.
export const RERANKER_NAMES = {
  "claude-haiku-5-5": "Haiku\u00a05.5",
  "claude-sonnet-5-6": "Sonnet\u00a05.6",
  "claude-opus-5-6": "Opus\u00a05.6",
};

// The kinds of query, by their names in the files.
export const KINDS = { plot: "plot descriptions", exact: "exact names", theme: "themes" };

export const capitalised = (text) => text[0].toUpperCase() + text.slice(1);
export const percent = (share) => `${Math.round(share * 100)}%`;
export const milliseconds = (time) => `${Math.round(time).toLocaleString("en")} ms`;
export const seconds = (time) => `${time.toFixed(1)}\u00a0s`;
export const wholeSeconds = (time) => `${Math.round(time)}\u00a0s`;
/** A day as the files write it, such as "2027-01-02", in words. */
export const day = (date) => new Date(date).toLocaleDateString("en-GB", { dateStyle: "long", timeZone: "UTC" });

/** Make an HTML element. Text is added as text and never read as HTML, so a film title cannot break the page. */
export function element(tag, attributes = {}, ...children) {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, value);
  made.append(...children);
  return made;
}

/** A table. The first cell of each row is its heading. */
export function table(headings, rows) {
  const head = headings.map((heading) => element("th", { scope: "col" }, heading));
  const body = rows.map(([first, ...cells]) =>
    element("tr", {}, element("th", { scope: "row" }, first), ...cells.map((cell) => element("td", {}, cell))),
  );
  return element(
    "table",
    {},
    element("thead", {}, element("tr", {}, ...head)),
    element("tbody", {}, ...body),
  );
}
