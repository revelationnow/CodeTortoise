// @ts-expect-error: nothing here has types for node
import { execFileSync } from "node:child_process";
// @ts-expect-error: nothing here has types for node
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { expect, type Locator, type Page, type TestInfo } from "@playwright/test";
import { rowsOf, type Sample, SAMPLES } from "../src/scenes/samples";
import { length, type Row, running, type Scene, type Thing } from "../src/scenes/scene";
import { sideways, test } from "./helpers";

/** The page of animated scenes by itself (spec 2026-12-25-animated-scenes §6): no server, only a file with its data. */

const WIDTHS = [390, 1280];
const read = (name: string): Sample => JSON.parse(readFileSync(new URL(`../src/scenes/samples/${name}.json`, import.meta.url), "utf8"));
const drawing = (sample: Sample, marked = true) => ({ scene: sample.scene, rows: rowsOf(sample), notes: [] as string[], marked });
type Drawing = { scene: Scene; rows: Row[]; notes: string[]; marked: boolean };
declare global { interface Window { sceneStill(item: number, scene: number, act: string, step: number): void } }
const errors = new WeakMap<Page, string[]>();

test.beforeAll(() => { execFileSync("npx", ["vite", "build", "--config", "vite.scenes.config.ts"], { stdio: "pipe" }); });
test.beforeEach(({ page }) => {
  const said: string[] = [];
  errors.set(page, said);
  page.on("pageerror", (e) => said.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") said.push(m.text()); });
});
test.afterEach(({ page }) => expect(errors.get(page)).toEqual([]));

/** Opens a page of one item for each drawing, or of one with all of them. */
async function show(page: Page, info: TestInfo, drawings: Drawing[], { title = "Six samples", together = false } = {}) {
  const items = together ? [drawings] : drawings.map((d) => [d]);
  await open(page, info, { title, items: items.map((scenes) => ({ heading: scenes[0].scene.name, paragraphs: ["What it does."], scenes })) });
}
async function open(page: Page, info: TestInfo, held: object) {
  const data = JSON.stringify(held);
  const script = new URL("../dist-scenes/scenes.js", import.meta.url).href, file = info.outputPath("page.html");
  writeFileSync(file, `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><body>
    <script type="application/json" id="data">${data.replaceAll("<", "\\u003c")}</script><script src="${script}"></script></body></html>`);
  await page.goto(`file://${file}`);
}
const samples = () => SAMPLES.map((n) => drawing(read(n)));
const player = (page: Page, sample: string) => page.locator("article").nth(SAMPLES.indexOf(sample));
const press = (p: Locator, name: string) => p.getByRole("button", { name, exact: true }).click();
/** Goes to a moment as a finger on the slider does. */
const seek = (p: Locator, t: number) => p.getByRole("slider").fill(String(t));
const lit = (p: Locator) => p.locator(".sc-line.sc-on code").allTextContents();
const hot = (p: Locator) => p.locator(".sc-stage .sc-hot").evaluateAll((all) => all.map((e) => (e as HTMLElement).dataset.id).sort());
const value = async (p: Locator, name: string) => (await p.getByRole("row", { name }).getByRole("cell").first().textContent())!;

/** Words that stick out of their box, their area or the stage, as this browser draws them. A line's box is a little higher
 * than its letters, so up and down two units of the stage are let through. */
const sticking = (page: Page) => page.locator(".sc-stage").evaluateAll((stages) => stages.flatMap((stage) => {
  const out: string[] = [], all = stage.getBoundingClientRect(), high = (2 * all.width) / 400;
  for (const text of stage.querySelectorAll("text")) {
    const box = text.parentElement!.querySelector("rect"), a = text.getBoundingClientRect(), b = box && +box.getAttribute("width")! ? box.getBoundingClientRect() : all;
    if (a.width && (a.left < b.left - 1 || a.right > b.right + 1 || a.top < b.top - high || a.bottom > b.bottom + high)) out.push(text.textContent!);
  }
  return out;
}));

/** Every svg must be as high for its width as its viewBox says: no rule of the app's own may reach it. */
const outOfShape = (page: Page) => page.locator(".sc-stage").evaluateAll((all) => all.flatMap((svg) => {
  const { width, height } = svg.getBoundingClientRect(), view = (svg as SVGSVGElement).viewBox.baseVal;
  return Math.abs(height / width - view.height / view.width) < 0.02 ? [] : [`${width} x ${height}, not ${view.width} x ${view.height}`];
}));

for (const width of WIDTHS) test.describe(`${width} px wide`, () => {
  test.use({ viewport: { width, height: 900 } });

  test("the six samples are there, still, and nothing is too wide", async ({ page }, info) => {
    await show(page, info, samples());
    await expect(page).toHaveTitle("Six samples");
    await expect(page.locator(".sc-player .sc-stage")).toHaveCount(6);
    await page.waitForTimeout(300);
    for (const slider of await page.getByRole("slider").all()) await expect(slider).toHaveValue("0");
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    expect(await outOfShape(page)).toEqual([]);
    for (const p of await page.locator("article").all()) { await press(p, "Side by side"); await press(p, "Both"); await press(p, "Pause"); }
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    expect(await outOfShape(page)).toEqual([]);
    for (let i = 0; i < SAMPLES.length; i++) {
      await page.evaluate((n) => window.sceneStill(n, 0, "now", 0), i);
      expect(await outOfShape(page), SAMPLES[i]).toEqual([]);
    }
  });

  test("play, pause, steps, seek, speed and version", async ({ page }, info) => {
    await show(page, info, samples());
    const p = player(page, "rebase-graph"), slider = p.getByRole("slider"), at = async () => Number(await slider.inputValue());
    await press(p, "Play");
    await expect.poll(at).toBeGreaterThan(0.2);
    await press(p, "Pause");
    const stopped = await at();
    await page.waitForTimeout(200);
    expect(await at()).toBe(stopped);
    await press(p, "Next step");
    expect(await at()).toBeCloseTo(2.8);
    await expect(p.locator(".sc-told")).toContainText("Step 2 of 5. From the code");
    await press(p, "Next step");
    await press(p, "Back a step");
    expect(await at()).toBeCloseTo(2.8);
    await press(p, "Speed: normal");
    await expect(p.getByRole("button", { name: "Speed: half" })).toBeVisible();
    // Before plays on into Now
    await seek(p, 12.9);
    await press(p, "Play");
    await expect(p.getByRole("button", { name: "Now", exact: true })).toHaveAttribute("aria-pressed", "true", { timeout: 15_000 });
    await press(p, "Pause");
    expect(await at()).toBeLessThan(5);
    // Now stops at its end
    await seek(p, 16.9);
    await press(p, "Play");
    await press(p, "Play again");
    await expect.poll(at).toBeLessThan(5);
    await press(p, "Both");
    await expect(p.locator(".sc-stage")).toHaveCount(2);
  });

  // [act, moment, lit lines, yellow things, a value and what it says with its source]
  const MOMENTS: Record<string, [string, number, string[], string[], string, string][]> = {
    "rebase-graph": [["Before", 3, ["    id = copy_commit(c[i], tip);"], ["X2"], "tip", "CIllustration"], ["Before", 4.3, ["    branch_set(b, id);"], ["topic"], "topic, on disk", "ZFrom the field"],
      ["Now", 14.5, ["branch_set(b, tip);"], ["topic"], "tip", "Z′From the code"]],
    "rebase-disk": [["Before", 4.2, ["    branch_set(b, id);"], ["write"], "id", "X′From the code"], ["Before", 9, [], [], "tip", "lostFrom the field"], ["Now", 3, ["    id = copy_commit(c[i], tip);"], ["X2"], "i", "0From the code"]],
    "rebase-fetch": [["Before", 2, ["    id = copy_commit(c[i], tip);"], ["copy-x"], "i", "0From the code"], ["Before", 12, ["    branch_set(b, id);"], [], "id", "Z′From the code"], ["Now", 5, ["    id = copy_commit(c[i], tip);"], ["copy-y"], "tip", "X′From the code"]],
    "radio-lanes": [["Before", 1.5, ["tx_start(p);"], ["a-data-1", "b-data-1"], "channel", "A and B at onceFrom the field"], ["Before", 2.9, ["wait_slots(FIXED_GAP);"], [], "A: tries", "1From the code"],
      ["Now", 4.5, ["wait_slots(random_below(win));", "tx_start(p);"], ["a-data-2", "b-wait-1"], "channel", "A sendsFrom the field"]],
    "radio-packet": [["Before", 1.8, ["tx_start(p);"], ["packet"], "packet", "on the airFrom the field"], ["Before", 4, ["wait_slots(FIXED_GAP);"], ["packet"], "tries", "1From the code"], ["Now", 4, ["win = min(win * 2, WIN_MAX);"], [], "win", "8 slotsFrom the code"]],
    "radio-busy": [["Before", 5, ["wait_slots(FIXED_GAP);"], [], "stations", "20Illustration"], ["Now", 4, ["win = min(win * 2, WIN_MAX);"], [], "win, after 1 loss", "8 slotsFrom the code"], ["Now", 12, ["wait_slots(random_below(win));"], [], "win, after 2 losses", "16 slotsFrom the code"]],
  };

  test("the lit line, its thing and the values at three moments of each sample", async ({ page }, info) => {
    await show(page, info, samples());
    const said: Record<string, unknown> = {}, wanted: Record<string, unknown> = {};
    for (const [name, moments] of Object.entries(MOMENTS)) for (const [act, t, lines, things, of, says] of moments) {
      const p = player(page, name), key = `${name}, ${act}, ${t}`;
      await press(p, act);
      await seek(p, t);
      said[key] = [await lit(p), await hot(p), await value(p, of)];
      wanted[key] = [lines, things, says];
    }
    expect(said).toEqual(wanted);
    await expect(player(page, "rebase-graph")).toContainText("Worked out from the code, not recorded from a run");
  });

  test("a lit line carries its actors, and a new value stands out for a moment", async ({ page }, info) => {
    await show(page, info, samples());
    const p = player(page, "radio-lanes");
    await seek(p, 1.5);
    await expect(p.locator(".sc-line.sc-on b")).toHaveText("A, B");
    await expect(p.locator("td.sc-fresh")).toHaveText("A and B at onceFrom the field");
    await seek(p, 2.55);
    await expect(p.locator("td.sc-fresh")).toHaveCount(0);
  });

  test("a line goes to its moment, in the other act too", async ({ page }, info) => {
    await show(page, info, samples());
    const p = player(page, "rebase-graph"), line = (code: string) => p.locator(".sc-line", { hasText: code });
    await line("branch_set(b, id);").click();
    expect(await lit(p)).toEqual(["    branch_set(b, id);"]);
    expect(await hot(p)).toEqual(["topic"]);
    const first = await p.getByRole("slider").inputValue();
    await line("branch_set(b, id);").click();                          // the next time it runs
    expect(Number(await p.getByRole("slider").inputValue())).toBeGreaterThan(Number(first));
    await line("branch_set(b, tip);").click();                         // only Now has it
    await expect(p.getByRole("button", { name: "Now", exact: true })).toHaveAttribute("aria-pressed", "true");
    expect(await lit(p)).toEqual(["branch_set(b, tip);"]);
    await press(p, "Side by side");
    await p.locator(".sc-split > .sc-line:nth-child(odd)", { hasText: "id = copy_commit" }).click();
    await expect(p.getByRole("button", { name: "Before", exact: true })).toHaveAttribute("aria-pressed", "true");
    expect(await lit(p)).toEqual(["    id = copy_commit(c[i], tip);"]);
  });

  test("words stay inside their boxes at the end of every step", async ({ page }, info) => {
    const things = (n: number, one: (i: number) => Omit<Thing, "id">): Thing[] => Array.from({ length: n }, (_, i) => ({ id: `t${i}`, ...one(i) }));
    const made = (layout: Scene["layout"], all: Thing[]): Drawing => ({ rows: [], notes: [], marked: true, scene: { name: "Made", pitch: "At the limits.", layout, code: [], before: null,
      now: { things: all, steps: [{ text: "It stands.", takes: 1, source: "field" }] }, confirm: ["Yes."] } });
    const slots = Array.from({ length: 8 }, (_, i) => ({ id: `s${i}`, name: "configuration_of_the_receiver", col: i }));
    const drawings = [...samples(),
      made({ kind: "graph" }, things(40, (i) => ({ kind: i % 3 ? "box" : "dot", label: i % 3 ? "WWWWWWWWWWWWWW" : "WWWW", at: `${i % 8},${Math.floor(i / 8)}` }))),
      made({ kind: "places", slots }, things(32, (i) => ({ kind: i < 16 ? "box" : "label", label: i < 16 ? "configuration_" : "a label that says forty characters, yes!", at: `s${i % 8}` }))),
      made({ kind: "lanes", slots }, things(8, (i) => ({ kind: "label", label: "WWWWWWWWWW WWWWWWWWWW WWWWWWWWWW WWWWWWWW", at: `s${i}` }))),
      made({ kind: "grid", cells: 60 }, things(60, (i) => ({ kind: "box", label: "configuration_", at: `${i}` })))];
    await show(page, info, drawings);
    expect(await sticking(page)).toEqual([]);
    for (const [item, d] of drawings.entries()) for (const act of ["before", "now"] as const) for (let step = 0; step < (d.scene[act]?.steps.length ?? 0); step++) {
      await page.evaluate(([i, a, s]) => window.sceneStill(i, 0, a, s), [item, act, step] as const);
      expect(await sticking(page), `${d.scene.name}, ${act}, step ${step}`).toEqual([]);
    }
  });
});

test("Side by side is kept after a reload", async ({ page }, info) => {
  await show(page, info, [drawing(read("rebase-graph"))]);
  await press(page.locator("article"), "Side by side");
  await page.reload();
  await expect(page.getByRole("button", { name: "Side by side" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".sc-lines.sc-split")).toBeVisible();
});

test("a scene without Before shows no Before or Both", async ({ page }, info) => {
  const d = drawing(read("rebase-graph"));
  await show(page, info, [{ ...d, scene: { ...d.scene, before: null }, rows: d.rows.filter((r) => r.new).map((r) => ({ ...r, old: null })) }]);
  await expect(page.locator(".sc-side-name").first()).toHaveText("Now");
  for (const name of ["Before", "Both"]) await expect(page.getByRole("button", { name, exact: true })).toHaveCount(0);
  await press(page.locator("article"), "Play");
  await expect.poll(async () => Number(await page.getByRole("slider").inputValue())).toBeGreaterThan(0.1);
});

test("markup in code, labels and sentences is shown as text", async ({ page }, info) => {
  const bad = "</script><script>window.hacked=1</script><img src=x onerror=window.hacked=1>", d = drawing(read("rebase-graph"));
  d.scene.now.things[0].label = "";
  d.scene.before!.things.find((t) => t.id === "main")!.label = "<script>";
  d.scene.before!.steps[0].text = d.scene.name = d.scene.confirm[0] = bad;
  d.scene.before!.steps[0].values![0].value = bad;
  d.rows[0].text = bad;
  d.notes.push(bad);
  await show(page, info, [d], { title: bad });
  await expect(page.locator("h1")).toHaveText(bad);
  await expect(page.locator(".sc-told")).toContainText(bad);
  await expect(page.locator(".sc-line code").first()).toHaveText(bad);
  await expect(page.locator('.sc-stage [data-id="main"]')).toHaveText("<script>");
  await expect(page.locator("img")).toHaveCount(0);
  expect(await page.evaluate(() => "hacked" in window)).toBe(false);
});

test("small previews play by themselves, and opening one shows it in full", async ({ page }, info) => {
  const scenes = SAMPLES.slice(0, 3).map((n, i) => drawing(read(n), i === 1));
  await show(page, info, scenes, { together: true });
  await expect(page.locator(".sc-open > h3").first()).toHaveText(scenes[1].scene.name);          // the marked one
  const preview = page.locator(".sc-scene.sc-small").first();
  await preview.scrollIntoViewIfNeeded();
  const was = await preview.locator("svg").innerHTML();
  await expect.poll(() => preview.locator("svg").innerHTML(), { timeout: 10_000 }).not.toBe(was);
  await page.getByRole("button", { name: `Open ${scenes[0].scene.name}` }).click();
  await expect(page.locator(".sc-open > h3").first()).toHaveText(scenes[0].scene.name);
});

test("opening a scene brings it into sight and gives it the focus", async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await show(page, info, SAMPLES.slice(0, 3).map((n, i) => drawing(read(n), i === 0)), { together: true });
  const name = read(SAMPLES[2]).scene.name, open = page.getByRole("button", { name: `Open ${name}` });
  await open.scrollIntoViewIfNeeded();
  await open.click();
  const heading = page.locator(".sc-open > h3").first();
  await expect(heading).toHaveText(name);
  await expect(heading).toBeFocused();
  await expect(heading).toBeInViewport();
  await expect.poll(async () => Math.round((await heading.boundingBox())!.y)).toBeLessThan(60);
});

test("a preview that isn't playing shows how an act ends", async ({ page }, info) => {
  await show(page, info, SAMPLES.map((n, i) => drawing(read(n), i === 0)), { together: true });
  await page.setViewportSize({ width: 390, height: 300 });            // the previews are out of sight
  const busy = page.locator(".sc-others > *").last();
  expect((await busy.boundingBox())!.y).toBeGreaterThan(300);
  const shown = await busy.locator("svg [data-id]").evaluateAll((all) => all.filter((e) => e.getAttribute("opacity") !== "0").length);
  expect(shown).toBeGreaterThan(20);
});

test("Next step and Back a step stop where the thing of the lit line can be seen", async ({ page }, info) => {
  await show(page, info, samples());
  for (const name of SAMPLES) {
    const p = player(page, name), slider = p.getByRole("slider");
    const { before, now } = read(name).scene;
    const seen = async () => {
      const t = Number(await slider.inputValue()), act = t < length(before!) ? before! : now;
      const things = [...running(act, act === before ? t : t - length(before!))].flatMap((r) => (r.line !== null && r.thing ? [r.thing] : []));
      for (const id of things) expect(await hot(p), `${name}, ${t}`).toContain(id);
    };
    const stops: string[] = [];
    for (let i = 0; i < 9; i++) { await press(p, "Next step"); await seen(); stops.push(await slider.inputValue()); }
    for (const stop of [...new Set(stops)].slice(0, -1).reverse())        // the last is the end
      { await press(p, "Back a step"); await seen(); expect(await slider.inputValue(), name).toBe(stop); }
  }
});

test("it can be used by keyboard, with the focus in sight", async ({ page }, info) => {
  await show(page, info, [drawing(read("rebase-graph"))]);
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Play" })).toBeFocused();
  expect(await page.evaluate(() => getComputedStyle(document.activeElement!).outlineStyle)).toBe("solid");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.locator(".sc-told")).toContainText("Step 2 of 5");
  await page.keyboard.press("Tab");
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("slider")).toHaveValue("3.05");
  await page.locator(".sc-line", { hasText: "tip = id;" }).focus();
  await page.keyboard.press("Enter");
  expect(await lit(page.locator("article"))).toEqual(["    tip = id;"]);
  await page.getByText("All steps as a list").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".sc-as-list li")).toHaveCount(10);
  await expect(page.locator(".sc-as-list li").nth(1)).toHaveText("Rebase copies X onto main, then moves the label straight away. From the code");
});

test("a still shows the end of a step, before the next one's first moves", async ({ page }, info) => {
  await show(page, info, [drawing(read("rebase-disk"))]);
  await page.evaluate(() => window.sceneStill(0, 0, "before", 3));
  await expect(page.locator("svg")).toHaveCount(1);
  await expect(page.locator('[data-id="names"]')).toHaveText("points to Y′");
  await expect(page.locator('[data-id="cut"]')).toHaveAttribute("opacity", "1");
  expect((await page.locator(".sc-still").boundingBox())!.width).toBe(800);
  expect(await page.evaluate(() => { try { window.sceneStill(0, 0, "now", 9); return ""; } catch (e) { return String(e); } })).toContain("no step 9");
});

test.describe("with reduced motion", () => {
  test.use({ contextOptions: { reducedMotion: "reduce" } });

  test("opening a scene does not scroll smoothly", async ({ page }, info) => {
    await page.addInitScript(() => {
      const scroll = Element.prototype.scrollIntoView;
      Element.prototype.scrollIntoView = function (o) { (window as unknown as { how: unknown }).how = o; scroll.call(this, o); };
    });
    await show(page, info, SAMPLES.slice(0, 2).map((n, i) => drawing(read(n), i === 0)), { together: true });
    await page.getByRole("button", { name: /^Open / }).click();
    await expect(page.locator(".sc-open > h3").first()).toBeFocused();
    expect(await page.evaluate(() => (window as unknown as { how: ScrollIntoViewOptions }).how.behavior)).toBe("auto");
  });

  test("it goes from the end of one step to that of the next, and previews stand still", async ({ page }, info) => {
    await show(page, info, SAMPLES.slice(0, 3).map((n, i) => drawing(read(n), i === 0)), { together: true });
    const previews = () => page.locator(".sc-scene.sc-small svg").evaluateAll((all) => all.map((e) => e.innerHTML)), still = await previews();
    const p = page.locator(".sc-open"), moved = () => p.locator('[data-id="topic"] rect').getAttribute("x");
    const first = await moved();
    await press(p, "Next step");
    await expect(p.locator(".sc-told")).toContainText("Step 2 of 5");
    const second = await moved();
    expect(second).not.toBe(first);                                    // it is there already
    expect(await lit(p)).toEqual(["for (i = 0; i < n; i++) {"]);          // what runs as the step ends
    await press(p, "Back a step");
    expect(await moved()).toBe(first);
    await press(p, "Next step");
    // playing is a jump from still to still: only two places, never one between
    const seen = new Set<string | null>();
    await press(p, "Play");
    for (let i = 0; i < 40; i++) { seen.add(await moved()); await page.waitForTimeout(100); }
    expect(seen.size).toBe(2);
    expect(await previews()).toEqual(still);
    await press(p, "Now");
    await expect(p.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  });
});

/** What lab/scene_trial.py makes: two changes to be judged. */
const trial = () => ({
  title: "Fixes", key: "k1", about: ["Made by AI."], items: [
    { id: "a-1", shown: "s1", project: "x/lift", link: "https://example.com/1", heading: "lift: </script><b>go on</b>", paragraphs: [], message: ["It <i>stopped</i>.", "L".repeat(800), "The end."],
      told: [{ name: "Before", text: "It called `stop()`." }], scenes: [drawing(read("radio-lanes"), false), drawing(read("rebase-graph"))],
      left: ['"Other" is left out: it is wrong'], more: ["A note."],
      wishes: [{ wish: "Slower", changed: "The speed.", notes: [], first: drawing(read("rebase-graph")), again: drawing(read("rebase-disk")) }] },
    { id: "a-2", shown: "s2", project: "x/lift", link: "https://example.com/2", heading: "lift: a word", paragraphs: [], message: [], told: [], scenes: [], none: "Only a word changed." }],
});

for (const width of WIDTHS) test(`a change to be judged shows its text, scenes, what was left out and a wish at ${width}`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 900 });
  await open(page, info, trial());
  const [first, second] = [page.locator("article").first(), page.locator("article").nth(1)];
  await expect(first.getByRole("heading", { level: 2 })).toHaveText("lift: </script><b>go on</b>");
  await expect(first.getByRole("link", { name: "the change itself" })).toHaveAttribute("href", "https://example.com/1");
  await expect(first.locator("blockquote")).toContainText("It <i>stopped</i>.");
  await expect(first.getByText("The end.")).toBeHidden();
  await first.getByText("The rest of the message").click();
  await expect(first.getByText("The end.")).toBeVisible();
  await expect(first.getByLabel("The text").locator("code")).toHaveText("stop()");
  await expect(first.locator(".sc-open")).toHaveAttribute("aria-label", read("rebase-graph").scene.name);           // the one suggested
  await expect(first.getByText("it is wrong")).toBeHidden();
  await first.getByText("Left out: 1 scene").click();
  await expect(first.getByText("it is wrong")).toBeVisible();
  const [a, b] = await Promise.all(["The first drawing", "The new drawing"].map(async (name) => (await first.getByRole("region", { name }).boundingBox())!));
  expect(width > 800 ? a.y === b.y && a.x < b.x : a.x === b.x && a.y < b.y).toBe(true);
  await expect(second.getByLabel("No scene")).toContainText("Only a word changed.");
  expect(await sideways(page)).toBeLessThanOrEqual(0);
});

test("answers are kept and copied as text, also where the clipboard can't be used", async ({ page, context }, info) => {
  await open(page, info, trial());
  const first = page.locator("article").first(), text = "Clearer than the text? Same\nNote: Too <fast>.";
  await first.getByRole("radio", { name: "Same" }).check();
  await first.getByRole("textbox", { name: "A note" }).fill("Too <fast>.");
  await page.reload();
  await expect(first.getByRole("radio", { name: "Same" })).toBeChecked();
  await expect(page.locator("article").nth(1).getByRole("radio", { checked: true })).toHaveCount(0);
  await expect(page.getByText("1 of 1 answered. They are kept in this browser.")).toBeVisible();
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const copy = page.getByRole("button", { name: "Copy all answers" });
  await copy.click();
  await expect(page.getByRole("status").last()).toHaveText("Copied.");
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  expect(copied).toContain(text);
  expect(copied).toContain("a-2: lift: a word\nClearer than the text? no scene");
  await page.evaluate(() => { navigator.clipboard.writeText = () => Promise.reject(new Error("no")); });
  await copy.click();
  const box = page.getByLabel("All answers as text");
  await expect(box).toHaveValue(copied);
  await expect(box).toBeFocused();
});

for (const width of WIDTHS) test(`a list of the changes leads to each and back, with its answer, at ${width}`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 900 });
  const data = trial(), [one, none] = data.items;
  data.items = [one, none, { ...one, id: "a-3", shown: "s3", heading: `lift: ${"doors_that_close_".repeat(8)}` }];
  await open(page, info, data);
  const list = page.getByRole("navigation", { name: "The changes" }), links = list.getByRole("link");
  await expect(list).toContainText("0 of 2 answered");
  await expect(links).toHaveText(["lift: </script><b>go on</b>", "lift: a word no scene", /^lift: doors_that_close_.*_$/]);
  expect(await sideways(page)).toBeLessThanOrEqual(0);
  // by keyboard alone: to the last change, on to what stands in it, and back
  const third = page.locator("article").nth(2), title = third.getByRole("heading", { level: 2 });
  await links.nth(2).focus();
  await page.keyboard.press("Enter");
  await expect(title).toBeFocused();
  await expect(title).toBeInViewport();
  await page.keyboard.press("Tab");
  await expect(third.getByRole("link", { name: "the change itself" })).toBeFocused();
  await third.getByRole("radio", { name: "No" }).check();
  await third.getByRole("link", { name: "Back to the list" }).focus();
  await page.keyboard.press("Enter");
  await expect(list.getByRole("heading", { name: "The changes" })).toBeFocused();
  await expect(links.first()).toBeInViewport();
  await expect(links.nth(2)).toHaveText(/_ No$/);
  await expect(list).toContainText("1 of 2 answered");
  await page.keyboard.press("Tab");
  await expect(links.first()).toBeFocused();
  await expect(page.getByRole("link", { name: "Back to the list" })).toHaveCount(3);
});

test("a page that asks for no answers has no list", async ({ page }, info) => {
  await show(page, info, samples());
  await expect(page.getByRole("navigation")).toHaveCount(0);
  await expect(page.getByText("Back to the list")).toHaveCount(0);
});

test("code stands at the edge, its tabs four wide, stacked and side by side", async ({ page }, info) => {
  const d = drawing(read("rebase-graph"));
  await show(page, info, [{ ...d, rows: d.rows.map((r) => ({ ...r, text: r.text.trim() && `\t\t${r.text}` })) }]);
  const code = page.locator(".sc-line code");
  for (const how of ["Stacked", "Side by side"]) {
    await press(page.locator("article"), how);
    const shown = (await code.allTextContents()).filter((t) => t.trim());
    expect(shown.some((t) => /^\S/.test(t)) && shown.every((t) => !t.startsWith("\t")), how).toBe(true);
    expect(await code.first().evaluate((e) => getComputedStyle(e).tabSize)).toBe("4");
  }
});

for (const width of WIDTHS) test(`code that wraps keeps how deep it stands at ${width}`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 900 });
  const d = drawing(read("rebase-graph")), texts = ["if (a)", "\tb();", "\t\t\t\t\ta_name_too_long_for_the_room_that_is_left_beside_it();", "\t\t\t\t\tc();"];
  d.scene.code = texts.map((_, n) => ({ path: "a.c", old: [9 * n + 1, 9 * n + 1], new: [9 * n + 1, 9 * n + 1] }));
  await show(page, info, [{ ...d, rows: texts.map((text, n) => ({ excerpt: n, old: 9 * n + 1, new: 9 * n + 1, text })) }]);
  for (const how of ["Stacked", "Side by side"]) {
    await press(page.locator("article"), how);
    // where the first letter of each line stands, from the left of its row and from the top
    const first = await page.locator(".sc-lines").evaluateAll((boxes) => boxes.map((box) => {
      const row = box.querySelector(".sc-line")!, all = document.createTreeWalker(row.querySelector("code")!, NodeFilter.SHOW_TEXT), range = document.createRange();
      while (all.nextNode() && !all.currentNode.textContent!.trim());
      const at = all.currentNode.textContent!.search(/\S/);
      range.setStart(all.currentNode, at); range.setEnd(all.currentNode, at + 1);
      const a = range.getBoundingClientRect(), b = row.getBoundingClientRect();
      return { x: a.left - b.left, y: a.top - b.top };
    }));
    expect(first[1].x, how).toBeGreaterThan(first[0].x + 4);
    expect(first[2].x, how).toBeGreaterThan(first[1].x + 16);
    expect(first[3].x, how).toBeCloseTo(first[2].x, 0);
    for (const f of first) expect(f.y, how).toBeLessThan(8);                // on the row's first line
  }
  expect(await sideways(page)).toBeLessThanOrEqual(0);
});

for (const width of WIDTHS) test(`two excerpts of one file don't read as adjoining lines at ${width}`, async ({ page }, info) => {
  await page.setViewportSize({ width, height: 900 });
  const d = drawing(read("rebase-graph")), row = (excerpt: number, old: number | null, now: number, text: string): Row => ({ excerpt, old, new: now, text });
  d.scene.code = [{ path: "a.c", old: [5, 5], new: [5, 5] }, { path: "a.c", old: null, new: [9, 10] }, { path: "a.c", old: [9, 9], new: [11, 11] }, { path: "b.c", old: [1, 1], new: [2, 2] }];
  await show(page, info, [{ ...d, rows: [row(0, 5, 5, "\tif (a)"), row(1, null, 9, "\t\tb();"), row(1, null, 10, "\t\tc();"), row(2, 9, 11, "\t}"), row(3, 1, 2, "\t\t\td();")] }]);
  for (const how of ["Stacked", "Side by side"]) {
    await press(page.locator("article"), how);
    expect((await page.locator(".sc-line code").allTextContents()).filter((t, n, all) => t !== all[n - 1]), how).toEqual(["if (a)", "    b();", "    c();", "}", "d();"]);
    await expect(page.locator(".sc-where")).toHaveText(["Line 5", "Lines 9 to 10 now", "Line 9 before, line 11 now", "Line 1 before, line 2 now"]);
    await expect(page.locator(".sc-code h3")).toHaveText(["a.c", "b.c"]);
    await expect(page.locator(".sc-between")).toHaveCount(1);            // none where the lines do adjoin, nor between files
  }
  expect(await sideways(page)).toBeLessThanOrEqual(0);
});

test("the first real paragraph of a message is in sight, and code in it is code", async ({ page }, info) => {
  const data = trial();
  Object.assign(data.items[0], { message: ["Summary: Pull Request resolved: https://example.com/1", `The lift ${"went on and on ".repeat(60)}`, { code: "int a;\n\nint b;" }, "The end."] });
  await open(page, info, data);
  const words = page.locator("blockquote");
  await expect(words.getByText("The lift went on")).toBeVisible();
  await expect(words.getByText("The end.")).toBeHidden();
  await words.getByText("The rest of the message").click();
  await expect(words.locator("pre")).toHaveText("int a;\n\nint b;");
});

test("an answer to older drawings isn't taken for one to the new", async ({ page }, info) => {
  const data = trial(), first = page.locator("article").first(), second = page.locator("article").nth(1);
  await open(page, info, data);
  for (const a of [first, second]) await a.getByRole("radio", { name: "Yes" }).check();
  data.items[0].shown = "new";
  await open(page, info, data);
  await expect(first.getByRole("radio", { checked: true })).toHaveCount(0);
  await expect(second.getByRole("radio", { name: "Yes" })).toBeChecked();
});

test("a wish that failed and a spare that took a place are marked", async ({ page }, info) => {
  const data = trial();
  Object.assign(data.items[0], { mark: "This was a spare. It took the place of a-0." });
  Object.assign(data.items[0].wishes![0], { again: null, status: "It could not be drawn again." });
  await open(page, info, data);
  await expect(page.getByText("It took the place of a-0.")).toBeVisible();
  await expect(page.getByLabel("Drawn again")).toContainText("It could not be drawn again.");
  await expect(page.getByLabel("Drawn again")).not.toContainText("No new drawing came of it.");
});

test("answers that can't be kept are said to be lost with the page", async ({ page }, info) => {
  await page.addInitScript(() => { Storage.prototype.setItem = () => { throw new Error("full"); }; });
  await open(page, info, trial());
  await page.getByRole("radio", { name: "Yes" }).first().check();
  await expect(page.getByText("This browser doesn’t keep them")).toBeVisible();
});

test("the lab draws a sheet of each scene for the second look, the same one each time", async ({}, info) => {
  test.setTimeout(60_000);
  const line = JSON.stringify({ title: "", items: [{ heading: "", paragraphs: [], scenes: samples() }] });
  const [one, two] = [1, 2].map(() => JSON.parse(execFileSync("node", ["../lab/scene_stills.mjs", "dist-scenes/scenes.js"],
    { input: `${line}\n{"items":[]}\n${line}\n`, maxBuffer: 1e9, encoding: "utf8" }).trim().split("\n").reduce((all: string, l: string) => `${all}${all ? "," : "["}${l}`, "") + "]"));
  expect(one[0].sheets).toHaveLength(6);
  expect(one[1].error).toBeTruthy();                                    // one that can't be drawn costs no other
  expect(one[2]).toEqual(one[0]);
  expect(two[0]).toEqual(one[0]);
  for (const [n, sheet] of one[0].sheets.entries()) {
    const png = atob(sheet), at = (i: number) => (png.charCodeAt(i) << 24) | (png.charCodeAt(i + 1) << 16) | (png.charCodeAt(i + 2) << 8) | png.charCodeAt(i + 3);
    expect(Math.max(at(16), at(20)), `${info.title} ${n}`).toBeLessThanOrEqual(2576);
    expect(Math.ceil(at(16) / 28) * Math.ceil(at(20) / 28)).toBeLessThanOrEqual(4784);
    expect(sheet.length).toBeLessThan(10e6);
  }
});

test("the ordinary build has no scenes page", ({}, info) => {
  const out = info.outputPath("ordinary");
  execFileSync("npx", ["vite", "build", "--outDir", out], { stdio: "pipe" });
  const files = (readdirSync(out, { recursive: true }) as string[]).filter((f) => /\.(js|css|html)$/.test(f));
  expect(files.length).toBeGreaterThan(2);
  // names that the page of scenes keeps when it is built, as its own build shows (the picture itself, `sc-stage`, is in the slides too)
  const own = readFileSync(new URL("../dist-scenes/scenes.js", import.meta.url), "utf8");
  for (const word of ["sceneStill", "ct.scenes.answers"]) {
    expect(own).toContain(word);
    expect(files.filter((f) => readFileSync(`${out}/${f}`, "utf8").includes(word)), word).toEqual([]);
  }
});
