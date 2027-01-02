// Loads the files, fills the page, and draws the charts again when a switch changes.

import { answer } from "./answer.js";
import {
  foundChart,
  indexTable,
  judgeChart,
  judgeNote,
  modelsChart,
  rerankingNotes,
  rerankingSpeed,
  runs,
  scoresTable,
  speedChart,
} from "./charts.js";
import { loadAll } from "./data.js";
import { allQueries } from "./queries.js";

const byId = (id) => document.getElementById(id);

/** The parts that no switch changes. */
function drawOnce(data) {
  const { films, queries } = data.keyword;
  byId("intro").textContent =
    `filmseek finds films from a description. These tests compare its searches on ${films.toLocaleString("en")} films: ` +
    "by the words of the plot, by its meaning, and by both together.";
  byId("query-count").textContent = `The first test has ${queries.length} queries, and the second has ${data.models[0].comparisons[0].queries.length}.`;
  byId("answer").replaceChildren(...answer(data));

  byId("reranking-notes").replaceChildren(...rerankingNotes(data));
  byId("reranking-speed").replaceChildren(...rerankingSpeed(data));
  byId("models-chart").replaceChildren(...modelsChart(data));
  byId("judge-note").replaceChildren(...judgeNote(data));
  byId("queries").replaceChildren(...allQueries(data));

  const { items, warning } = runs(data);
  byId("runs").replaceChildren(...items);
  byId("speed-warning").textContent = warning;
  byId("speed-warning").hidden = !warning;
}

/** The parts that depend on the switches. The switches themselves stay, so they keep the keyboard focus. */
function draw(data) {
  const showChunked = byId("show-chunked").checked;
  const kind = document.querySelector("input[name=kind]:checked").value;
  byId("found-chart").replaceChildren(...foundChart(data, showChunked, kind));
  byId("scores-table").replaceChildren(...scoresTable(data, showChunked, kind));
  byId("judge-chart").replaceChildren(...judgeChart(data, showChunked));
  byId("speed-chart").replaceChildren(...speedChart(data, showChunked));
  byId("index-table").replaceChildren(...indexTable(data, showChunked));
}

try {
  const data = await loadAll();
  drawOnce(data);
  draw(data);
  byId("show-chunked").addEventListener("change", () => draw(data));
  byId("kinds").addEventListener("change", () => draw(data));
  // Only now, so that the page never shows a part of the results.
  byId("results").hidden = false;
} catch (error) {
  byId("message").textContent = error.message;
  byId("message").hidden = false;
}
