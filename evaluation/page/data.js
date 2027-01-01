// Loads the saved results. The paths are the same on a local server and on GitHub Pages.

// A static page cannot list files, so the names are written here. They are those of VARIANTS and PAIRS in
// src/filmseek/evaluation/. Keyword search is separate, because it uses no model.
const MODEL_SEARCHES = ["semantic", "hybrid", "semantic-chunked", "hybrid-chunked"];
const PAIRS = [
  ["keyword", "semantic"],
  ["keyword", "hybrid"],
  ["semantic", "hybrid"],
  ["semantic", "semantic-chunked"],
  ["hybrid", "hybrid-chunked"],
  ["semantic-chunked", "hybrid-chunked"],
];

async function loadJson(path) {
  try {
    // no-cache: ask the server whether the file changed, so that old and new files are never mixed.
    const response = await fetch(path, { cache: "no-cache" });
    if (!response.ok) throw new Error(`status ${response.status}`);
    return await response.json();
  } catch (error) {
    throw new Error(`The results cannot be shown, because ${path} could not be loaded (${error.message}).`);
  }
}

async function loadModel({ name, folder }, index) {
  const load = async (test, file) => [file, await loadJson(`${test}/results/${folder}/${file}.json`)];
  const searches = MODEL_SEARCHES.flatMap((search) => [search, `${search}-indexed`]);
  const [results, comparisons] = await Promise.all([
    Promise.all(searches.map((search) => load("find-expected-films", search))),
    Promise.all(PAIRS.map(([first, second]) => load("judge-found-films", `${first}-vs-${second}`))),
  ]);
  return {
    name,
    label: folder,
    // Its place in the list decides its colour, which is set in style.css.
    color: `var(--model-${index + 1}, var(--no-model))`,
    // By search name, such as results["hybrid-indexed"].
    results: Object.fromEntries(results),
    comparisons: comparisons.map(([, comparison]) => comparison),
  };
}

/** Everything the page shows, or an error that names the file that is missing. */
export async function loadAll() {
  const [list, keyword] = await Promise.all([
    loadJson("models.json"),
    loadJson("find-expected-films/results/keyword.json"),
  ]);
  return { keyword, models: await Promise.all(list.map(loadModel)) };
}

export const isChunked = (search) => search.endsWith("-chunked");

/** The searches to show, in the order of the page. */
export function shownSearches(showChunked) {
  return ["keyword", ...MODEL_SEARCHES].filter((search) => showChunked || !isChunked(search));
}

/** The results of one search: one entry for each model, or a single one without a model for keyword search. */
export function resultsOf(data, search) {
  if (search === "keyword") return [{ search, model: null, results: data.keyword }];
  return data.models.map((model) => ({ search, model, results: model.results[search] }));
}
