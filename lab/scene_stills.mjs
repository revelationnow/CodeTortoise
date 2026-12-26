/** Draws the sheets that the second look at animated scenes is shown: for each scene one PNG with a still of every step at its
 * end, labelled "Before 1", "Now 3". lab/scene_trial.py keeps one of these running, so that a whole run needs one browser.
 *
 * node lab/scene_stills.mjs <scenes.js>: reads the data of a page, one JSON a line, and answers each with a line
 * {"sheets": [PNG in base64]}, one for each scene of its first item, or {"error"}. The same scene gives the same bytes. */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createInterface } from "node:readline";

const { chromium } = createRequire(new URL("../frontend/package.json", import.meta.url))("@playwright/test");
const player = readFileSync(process.argv[2], "utf8");
/** A model sees at most 2576 pixels along an edge, and 4784 squares of 28 pixels. More would be shrunk. */
const EDGE = 2576, AREA = 4784 * 28 * 28 * 0.96;
let browser;

async function open(data) {
  browser ??= await chromium.launch();
  const page = await browser.newPage({ viewport: { width: EDGE, height: EDGE }, deviceScaleFactor: 1, colorScheme: "light", reducedMotion: "reduce" });
  page.setDefaultTimeout(30_000);
  const held = JSON.stringify(data).replaceAll("<", "\\u003c");
  await page.setContent(`<!doctype html><html lang="en"><meta charset="utf-8"><body><script type="application/json" id="data">${held}</script></body></html>`);
  await page.addScriptTag({ content: player });
  return page;
}

/** Runs in the page: puts all stills of one scene on it, as large as the limits allow. */
function layOut([n, scene, edge, area]) {
  const acts = [["before", "Before"], ["now", "Now"]].filter(([side]) => scene[side]);
  const stills = acts.map(([side, title]) => scene[side].steps.map((_, step) => {
    window.sceneStill(0, n, side, step);
    return [`${title} ${step + 1}`, document.querySelector(".sc-still").innerHTML];
  }));
  const [, , w, h] = document.querySelector(".sc-still svg").getAttribute("viewBox").split(" ").map(Number);
  const GAP = 20, WORDS = 44, high = h / w;
  let best = { wide: 0, columns: 1 };
  for (let columns = 1; columns <= Math.max(...stills.map((s) => s.length)); columns++) {
    const rows = stills.reduce((sum, s) => sum + Math.ceil(s.length / columns), 0);
    const size = (wide) => [columns * (wide + GAP) + GAP, rows * (wide * high + WORDS + GAP) + GAP];
    let wide = 800;
    while (wide > 100 && (Math.max(...size(wide)) > edge || size(wide)[0] * size(wide)[1] > area)) wide -= 2;
    if (wide > best.wide) best = { wide, columns };
  }
  const sheet = document.createElement("div");
  sheet.id = "sheet";
  sheet.style.cssText = `position:absolute;left:0;top:0;display:grid;gap:${GAP}px;padding:${GAP}px;box-sizing:border-box;background:#fff;color:#000`;
  for (const act of stills) {
    const row = document.createElement("div");
    row.style.cssText = `display:grid;gap:${GAP}px;grid-template-columns:repeat(${best.columns},${best.wide}px)`;
    for (const [label, svg] of act) {
      const figure = document.createElement("div"), name = document.createElement("div"), box = document.createElement("div");
      name.textContent = label;
      name.style.cssText = `height:${WORDS}px;font:650 28px/${WORDS}px sans-serif`;
      box.className = "sc-scene";
      box.innerHTML = svg;                                 // the player's own drawing, in which all words are text already
      figure.append(name, box);
      row.append(figure);
    }
    sheet.append(row);
  }
  document.getElementById("sheet")?.remove();
  document.body.append(sheet);
}

async function sheets(data) {
  const page = await open(data);
  try {
    const out = [];
    for (const [n, { scene }] of data.items[0].scenes.entries()) {
      await page.evaluate(layOut, [n, scene, EDGE, AREA]);
      out.push((await page.locator("#sheet").screenshot({ animations: "disabled" })).toString("base64"));
    }
    return out;
  } finally {
    await page.close();
  }
}

for await (const line of createInterface({ input: process.stdin })) {
  let answer;
  try { answer = { sheets: await sheets(JSON.parse(line)) }; }
  catch (e) {
    answer = { error: String(e?.message ?? e).split("\n")[0] };
    if (browser && !browser.isConnected()) browser = undefined;
  }
  process.stdout.write(JSON.stringify(answer) + "\n");
}
await browser?.close();
