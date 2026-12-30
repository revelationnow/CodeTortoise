/** What the page shows answers for the line that is read, and stays where it is: the code of a point, who calls the function in sight, the names in the
 * headers, the list of files, and the places that a batch reaches. */
import { expect, type Page } from "@playwright/test";
import type { SceneView, SlidesView } from "../src/slides/types";
import { GUIDED } from "./helpers";
import { change, code, file, fits, inView, lit, marked, moment, resized, review, slides, stack, test } from "./slides.helpers";
import { LONG_WRITE } from "./slides.scenes";

const TWO = [{ width: 1440, height: 900 }, { width: 390, height: 844 }], UART = "driver/uart.c", LOGGER = "service/logger.c";
test.use({ baseURL: GUIDED, viewport: TWO[0] });
const items = (page: Page) => page.getByRole("list", { name: "To settle in this batch" }).getByRole("button"), card = (page: Page) => page.locator(".sl-card");
/** One of the three parts of a slide, which a phone shows one at a time. */
const part = async (page: Page, name: "Explanation" | "Animation" | "Code") => { if ((page.viewportSize()!).width < 820) await page.locator(".sl-parts").getByRole("button", { name }).click(); };

/** A scene that runs through a file that no other one shows. */
const BUS = "hal/bus.c";
const own = (): SceneView => {
  const s = structuredClone(LONG_WRITE);
  s.key = "scene-of-a-point";
  s.scene.code[1] = { path: BUS, old: [40, 43], new: [40, 43] };
  s.rows = s.rows.map((r) => (r.excerpt === 1 ? { ...r, old: 40 + r.new! - 13, new: 40 + r.new! - 13, text: `    bus_step(${r.new});` } : r));
  s.scene.now.steps.at(-1)!.runs = [{ line: 41, excerpt: 1 }];
  return s;
};
/** Three points in the first batch: of the first line that is changed, of code with an animation of its own, and of a line far down. */
const three = (v: SlidesView) => {
  if (v.role !== "creator") return;
  const b = v.batches[0], p = b.points![0], at = (line: number, path = UART) => [{ path, side: "after" as const, line, says: "" }];
  b.scene = LONG_WRITE;
  b.points = [{ ...p, lines: at(17) }, { ...p, key: `point-${"a".repeat(20)}`, title: "It has its own", lines: at(18), scene: own() }, { ...p, key: `point-${"b".repeat(20)}`, title: "It is far down", lines: at(13, "app/main.c") }];
  b.more = null;
  v.files[BUS] = { depot: "//fixture/hal/bus.c", cls: [], maps: {}, functions: [] };                          // as the server tells of a file that the review leaves alone: its functions come with the callers alone
};
/** What an open answer covers of the line that runs, with what is said under it, and of the header of its file; and whether all of it is in the panel. */
const covers = (page: Page) => page.evaluate(() => {
  const a = document.querySelector(".sl-told-who")!.getBoundingClientRect(), box = document.querySelector(".sl-change")!.getBoundingClientRect(), bad: string[] = [];
  const lit = [...document.querySelectorAll(".gd-line.lit, .gd-tip > .lit")], head = lit[0]?.closest("[data-path]")?.querySelector(".sl-head");
  for (const e of [...lit, ...(head ? [head] : [])]) { const b = e.getBoundingClientRect(), over = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top); if (over > 0.5) bad.push(`${Math.round(over)} px of ${e.className}`); }
  if (a.top < box.top || a.bottom > box.bottom || a.height < 40) bad.push(`it is at ${Math.round(a.top)} to ${Math.round(a.bottom)}`);
  return bad;
});
/** What the server knows of the function in that file, whose lines a slide shows. */
const busCallers = (page: Page) => page.route("**/api/reviews/*/callers", async (r) => {
  const res = await r.fetch(), j = await res.json();
  j.functions.push({ name: "bus_wait", path: BUS, side: "after", first: 38, last: 50, entry: "", callers: [{ name: "bus_open", path: BUS, line: 70, lines: 1 }], more: 0, others: false, pointer: true, way: [], goes_on: false, cut: false });
  await r.fulfill({ response: res, json: j });
});

for (const size of TWO) test(`a point opens with the code at its line, wherever the animation stood, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await slides(page, three);
  await page.goto(`${await review(page)}/b/1?side=points`);
  await part(page, "Animation");
  await moment(page, 4).click();
  await part(page, "Code");
  await expect(lit(page)).toHaveAttribute("data-key", `${LOGGER}|new|14`);
  await expect.poll(() => inView(page)).toBe(true);
  for (const [n, key] of [[2, "app/main.c|new|13"], [0, `${UART}|new|17`]] as const) {
    await part(page, "Explanation");
    await items(page).nth(n).click();
    await expect(card(page)).toBeVisible();                                                                    // a phone stays with the words
    await part(page, "Code");
    await expect(marked(page).first()).toHaveAttribute("data-key", key);
    await expect.poll(() => inView(page, "marked")).toBe(true);
  }
  await part(page, "Animation");
  await moment(page, 2).click();                                                                              // and the animation leads on
  await part(page, "Code");
  await expect.poll(() => inView(page)).toBe(true);
  await expect(marked(page)).toHaveCount(0);
});

for (const size of TWO) test(`beside a point's own animation stands the code that it runs, and no other animation's, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await slides(page, three);
  await page.goto(`${await review(page)}/b/1?side=points`);
  await part(page, "Code");
  await expect(file(page, LOGGER)).toHaveCount(1);
  await expect(file(page, BUS)).toHaveCount(0);
  await part(page, "Explanation");
  await items(page).nth(1).click();
  for (const [n, key] of [[2, `${UART}|new|17`], [3, `${UART}|new|18`], [4, `${BUS}|new|41`]] as const) {
    await part(page, "Animation");
    await moment(page, n).click();
    await part(page, "Code");
    await expect(lit(page)).toHaveAttribute("data-key", key);
    await expect.poll(() => inView(page)).toBe(true);
  }
  await expect(file(page, LOGGER)).toHaveCount(0);
  // a comment there is found again, at the point whose animation shows the line
  await lit(page).click();
  await change(page).getByRole("textbox").fill("Is the bus free here?");
  await page.goto(`${(await review(page))}?side=points#comments`);
  await page.locator(".sl-comments a", { hasText: "Is the bus free here?" }).click();
  await expect(file(page, BUS).getByRole("textbox")).toHaveValue("Is the bus free here?");
  expect(await fits(page)).toEqual([]);
});

test("on a phone the code opens at the line that ran last, when the animation has ended on a step that runs none", async ({ page }) => {
  await page.setViewportSize(TWO[1]);
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE);
    s.scene.now.steps.push({ text: "Nothing else happens.", takes: 1, source: "code", runs: [{ line: null }] });
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Animation");
  await moment(page, 5).click();
  await part(page, "Code");
  await expect(stack(page)).toContainText("last ran");
  await expect(marked(page)).toHaveAttribute("data-key", `${LOGGER}|new|14`);
  await expect.poll(() => inView(page, "marked")).toBe(true);
  expect(await code(page).evaluate((e) => e.scrollTop)).toBeGreaterThan(0);
});

for (const size of TWO) test(`the header of a file outside the change names the function that runs, and who calls it, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await slides(page, three);
  await busCallers(page);
  await page.goto(`${await review(page)}/b/1?side=points`);
  await items(page).nth(1).click();
  await part(page, "Animation");
  await moment(page, 4).click();
  await part(page, "Code");
  const head = file(page, BUS).locator(".sl-head");
  await expect(head.locator(".sl-fn")).toHaveText("in bus_wait()");
  await head.locator(".sl-whob").click();
  await expect(who(page)).toContainText("known to call bus_wait()");
  await expect(who(page).locator(".sl-frame")).toHaveText(/bus_open/);
  expect(await fits(page)).toEqual([]);
});

test("the line of the last point isn't marked beside one that is about no line, and the code stays where it is", async ({ page }) => {
  await slides(page, (v) => {
    three(v);
    const b = v.batches[0], at = b.points?.at(-1);
    if (at) { b.scene = null; b.points!.push({ ...at, key: `point-${"c".repeat(20)}`, title: "It is about no line", lines: [] }, { ...at, key: `point-${"d".repeat(20)}`, title: "Nor is this", lines: [] }); }
  });
  await page.goto(`${await review(page)}/b/1?side=points`);
  await items(page).nth(2).click();
  await expect(marked(page).first()).toHaveAttribute("data-key", "app/main.c|new|13");
  await expect.poll(() => inView(page, "marked")).toBe(true);
  await page.waitForTimeout(600);
  const was = await same(page);
  expect(was).toBeGreaterThan(0);
  for (const n of [3, 4]) {
    await items(page).nth(n).click();
    await expect(items(page).nth(n)).toHaveAttribute("aria-current", "true");
    await expect(marked(page)).toHaveCount(0);
    expect(await same(page)).toBe(was);
  }
  await items(page).nth(0).click();                                                                           // and the next one with a line leads there
  await expect(marked(page).first()).toHaveAttribute("data-key", `${UART}|new|17`);
  await expect.poll(() => inView(page, "marked")).toBe(true);
});

// ------------------------------------------------------------------ the function that is read, and who calls it
/** What the header that stays in sight names, and the function that the first line of code under it is in. */
const top = (page: Page) => page.evaluate(() => {
  const box = document.querySelector(".sl-scroll")!.getBoundingClientRect(), all = [...document.querySelectorAll<HTMLElement>(".sl-file .sl-head")].filter((h) => h.getBoundingClientRect().top <= box.top + 1), head = all.at(-1)!;
  const under = head.getBoundingClientRect().bottom + 4, row = [...document.querySelectorAll<HTMLElement>(".gd-line[data-key]")].find((l) => l.getBoundingClientRect().bottom > under);
  return { name: head.querySelector(".sl-fn")!.textContent, key: row?.dataset.key ?? null };
});
const MANY = Array.from({ length: 24 }, (_, i) => ({ name: `a_caller_with_a_long_name_${i}`, path: LOGGER, line: 10 + i, lines: 1 }));
for (const size of TWO) for (const list of ["few", "many"]) test(`the line that runs and the header stay readable beside the answer to "Who calls it?", with ${list} callers, at ${size.width}`, async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize(size);
  await slides(page, (v) => { v.batches[0].scene = own(); v.files[BUS] = { depot: "//fixture/hal/bus.c", cls: [], maps: {}, functions: [] }; });
  await busCallers(page);
  if (list === "many") await page.route("**/api/reviews/*/callers", async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.functions.push({ name: "bus_wait", path: BUS, side: "after", first: 38, last: 50, entry: "", more: 0, others: false, pointer: true, way: [], goes_on: false, cut: false });
    for (const f of j.functions) f.callers = MANY;
    await r.fulfill({ response: res, json: j });
  });
  const base = await review(page), seen = new Set<string>();
  for (const topic of ["issue", "solution"]) {
    await page.goto("about:blank");
    await page.goto(`${base}/b/1#${topic}`);
    await part(page, "Animation");
    await expect(page.locator(".sl-bar").first()).toBeVisible();
    for (let i = 0; i < await page.locator(".sl-bar").count(); i++) {
      await part(page, "Animation");
      await page.locator(".sl-bar").nth(i).click();
      await part(page, "Code");
      await page.waitForTimeout(700);
      const ask = page.locator("[data-path]:has(.gd-line.lit) .sl-head .sl-whob:not(.none)").first();
      if (!await ask.count()) continue;
      const was = await same(page), at = `${topic} ${i}`;
      await ask.click();
      await expect(who(page).locator("li").first(), at).toBeVisible();
      await page.waitForTimeout(100);
      expect(await covers(page), at).toEqual([]);
      if (list === "many") expect(await page.locator(".sl-told-who").evaluate((e) => e.scrollHeight > e.clientHeight), at).toBe(true);
      await expect(who(page).getByRole("button", { name: "Close" })).toBeInViewport();
      expect(await same(page), "asking doesn't move the code").toBe(was);
      seen.add((await lit(page).first().getAttribute("data-key"))!.split("|")[0]);
      await page.keyboard.press("Escape");
      await expect(ask).toBeFocused();
      expect(await same(page)).toBe(was);
    }
  }
  expect([...seen]).toEqual(expect.arrayContaining([UART, BUS]));                                              // in a file outside the change too
});

const LONG_NAME = "uart_send_every_byte_of_the_buffer_to_the_line_with_retry_and_backoff_until_done";
/** A file of this review with other text: 40 lines on top, and then four functions, two of one name, with lines between them. */
const FNS: [string, number, number][] = [["alpha", 41, 60], ["twice", 63, 80], [LONG_NAME, 83, 110], ["twice", 113, 130]];
const fourFns = (page: Page, name = "driver/uart.c", side: "after" | "before" = "after", second = "") => Promise.all([
  slides(page, (v) => {
    const b = v.batches[0], text = (n: number) => { const f = FNS.find(([, a, z]) => a <= n && n <= z); return !f ? `/* ${n} */` : n === f[1] ? `int ${f[0]}(int n)` : n === 100 ? "    twice(n) + alpha(1);" : `    step(${n});`; };
    b.files = [{ path: name, also: [], hunks: [{ cl: b.changelists[0].cl, rows: Array.from({ length: 150 }, (_, i) => ({ old: side === "before" ? i + 1 : null, new: side === "after" ? i + 1 : null, text: text(i + 1), mark: side === "after" ? "add" as const : "del" as const, cl: b.changelists[0].cl, marks: [] })) }] }];
    if (second) b.files.push({ ...b.files[0], path: second });
    b.reached = [];
    b.scene = null;
    for (const t of [b.issue!, b.solution!]) t.lines = [];
    if (second) v.files[second] = { ...v.files[second], functions: FNS.map(([name, first, last]) => ({ side, name, first, last })) };
    v.files[name] = { ...(v.files[name] ?? v.files["driver/uart.c"]), functions: FNS.map(([name, first, last]) => ({ side, name, first, last })) };
  }),
  page.route("**/api/reviews/*/file?*", (r) => r.fulfill({ status: 404, json: { detail: "gone" } })),
  page.route("**/api/reviews/*/callers", (r) => r.fulfill({ json: { included: {}, functions: [name, ...(second ? [second] : [])].flatMap((name) => FNS.map(([fn, first, last], i) => ({ name: fn, path: name, side, first, last, entry: "", more: 0, others: false, pointer: i !== 0, way: [], goes_on: false,
    callers: second ? MANY : fn === "alpha" ? [] : [{ name: `caller_of_${i}`, path: name, line: 100 + i, lines: 1 }] }))) } })),
]);
const scrollTo = async (page: Page, line: number, side = "new") => { await expect(page.locator(`.gd-line[data-key$="|${side}|${line}"]`)).toBeAttached(); await page.evaluate(([line, side]) => {
  const box = document.querySelector(".sl-scroll")!, l = document.querySelector(`.gd-line[data-key$="|${side}|${line}"]`)!, head = document.querySelector(".sl-head")!;
  box.dispatchEvent(new WheelEvent("wheel"));
  box.scrollTop += l.getBoundingClientRect().top - box.getBoundingClientRect().top - head.getBoundingClientRect().height - 2;
}, [line, side] as const); };
const asks = (page: Page) => page.locator(".sl-head .sl-whob").first(), onStack = (page: Page) => stack(page).locator("button.sl-unknown"), who = (page: Page) => page.locator(".sl-who");
const same = async (page: Page) => code(page).evaluate((e) => e.scrollTop);

for (const size of TWO) test(`the header names the function of the first line under it, and "Who calls it?" answers for that one, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await fourFns(page);
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  await expect(file(page, UART)).toBeVisible();
  for (const [line, name] of [[41, "alpha"], [60, "alpha"], [61, ""], [62, ""], [63, "twice"], [80, "twice"], [81, ""], [83, LONG_NAME], [110, LONG_NAME], [111, ""], [113, "twice"]] as const) {
    await scrollTo(page, line);
    await expect.poll(() => top(page), `at line ${line}`).toEqual({ name: name && `in ${name}()`, key: `${UART}|new|${line}` });
    if (name) await expect(asks(page)).toBeVisible(); else await expect(asks(page)).toBeHidden();
  }
  for (const [line, name, caller] of [[70, "twice", "caller_of_1"], [90, LONG_NAME, "caller_of_2"], [120, "twice", "caller_of_3"]] as const) {
    await scrollTo(page, line);
    await expect.poll(async () => (await top(page)).name).toBe(`in ${name}()`);
    const was = await same(page), button = (await asks(page).boundingBox())!;
    await asks(page).click();
    await expect(who(page)).toContainText(`known to call ${name}()`);
    await expect(who(page).locator(".sl-frame")).toHaveText(new RegExp(caller));
    expect(await same(page)).toBe(was);                                                                         // the code doesn't jump away
    expect(await asks(page).boundingBox()).toEqual(button);
    expect(await fits(page)).toEqual([]);
    await asks(page).click();
    await expect(who(page)).toHaveCount(0);
  }
});

for (const size of TWO) test(`the answer stays while the code is scrolled and says whose it is, and a caller's line is named by its own function, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await fourFns(page);
  await page.route("**/api/reviews/*/callers", async (r) => r.fulfill({ json: { included: {}, functions: FNS.map(([name, first, last]) => ({ name, path: UART, side: "after", first, last, entry: "", more: 0, others: false, pointer: true, way: [], goes_on: false, callers: [{ name: "the_second_twice", path: UART, line: 113, lines: 1 }] })) } }));
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  await scrollTo(page, 50);
  await expect.poll(async () => (await top(page)).name).toBe("in alpha()");
  await asks(page).click();
  await expect(who(page).locator("> p").first()).toHaveText(/^1 function outside tests is known to call alpha\(\)\. /);
  await scrollTo(page, 90);
  await expect.poll(async () => (await top(page)).name).toBe(`in ${LONG_NAME}()`);
  await expect(who(page).locator("> p").first()).toHaveText(/^1 function outside tests is known to call alpha\(\)\. /);
  await expect(asks(page)).toHaveAttribute("aria-expanded", "false");
  await who(page).getByRole("button", { name: /the_second_twice/ }).click();
  await expect(marked(page)).toHaveAttribute("data-key", `${UART}|new|113`);
  await expect.poll(() => inView(page, "marked")).toBe(true);
  await page.waitForTimeout(600);                                                                             // it has arrived, and code of the function before is on top
  await expect.poll(async () => (await top(page))).toEqual({ name: "in twice()", key: expect.stringMatching(/\|(9\d|10\d|11[0-2])$/) });
  await expect(asks(page)).toBeVisible();
  await scrollTo(page, 100);                                                                                  // the reader goes on by themselves
  await expect.poll(async () => (await top(page)).name).toBe(`in ${LONG_NAME}()`);
  expect(await fits(page)).toEqual([]);
});

test("the callers that come late don't take the reader back to the line that they have scrolled away from", async ({ page }) => {
  await slides(page, (v) => { v.batches[0].scene = LONG_WRITE; });
  let let_go = () => { /* set below */ };
  const held = new Promise<void>((done) => { let_go = done; });
  await page.route("**/api/reviews/*/callers", async (r) => { const res = await r.fetch(); await held; await r.fulfill({ response: res }); });
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`${await review(page)}/b/1#solution`);
  await moment(page, 2).click();
  await expect.poll(() => inView(page)).toBe(true);
  await page.waitForTimeout(600);
  const before = await same(page);
  await code(page).hover();
  await page.mouse.wheel(0, 4000);
  await expect.poll(() => same(page)).toBeGreaterThan(before + 20);
  await page.waitForTimeout(300);
  const was = await same(page), name = (await top(page)).name;
  let_go();
  await expect(stack(page)).not.toContainText("looking for callers");
  await page.waitForTimeout(800);
  expect(await same(page)).toBe(was);
  expect((await top(page)).name).toBe(name);
});

test("so it is in a file that is gone, and in one that isn't C nobody is asked for", async ({ page }) => {
  for (const [name, side] of [["driver/uart.c", "before"], ["tools/flash.py", "after"]] as const) {
    await fourFns(page, name, side);
    await page.goto("about:blank");
    await page.goto(`${await review(page)}/b/1#solution`);
    await scrollTo(page, 70, side === "after" ? "new" : "old");
    await expect.poll(async () => (await top(page)).name).toBe("in twice()");
    if (side === "after") { await expect(page.locator(".sl-head .sl-whob")).toHaveCount(0); continue; }
    await asks(page).click();
    await expect(who(page)).toContainText("known to call twice()");
    await expect(who(page).locator(".sl-frame")).toHaveText(/caller_of_1/);
    await expect(who(page).locator("> p").first()).toHaveText(/^1 function outside tests is known to call twice\(\) in the old code\. /);
    await scrollTo(page, 45, "old");
    await expect.poll(async () => (await top(page)).name).toBe("in alpha()");
    await asks(page).click();
    await expect(who(page).locator("> p").first()).toHaveText(/^No function outside tests is known to call alpha\(\) in the old code\./);         // which nobody is known to call
    await page.keyboard.press("Escape");
    await page.locator(`.gd-line[data-key="${name}|old|100"]`).click();
    await change(page).locator(".gd-box .sl-whob").nth(1).click();                                               // asked under a line, where the button above says of whom
    await expect(who(page).locator("> p").first()).toHaveText(/^1 function outside tests is known to call twice\(\) in the old code\./);
    await change(page).locator(".gd-box .sl-whob").nth(2).click();
    await expect(who(page).locator("> p").first()).toHaveText(/^No function outside tests is known to call alpha\(\) in the old code\./);
  }
});

test("of a function that is in the old code and in the new, each is asked for by itself, and the answer says which", async ({ page }) => {
  const own = [41, 90] as const;
  await slides(page, (v) => {
    const b = v.batches[0], gone = (n: number) => n >= 55 && n < 85;
    b.files = [{ path: UART, also: [], hunks: [{ cl: b.changelists[0].cl, rows: Array.from({ length: 150 }, (_, i) => i + 1).map((n) => ({ old: n, new: gone(n) ? null : n < 55 ? n : n - 30, text: `    step(${n});`, mark: gone(n) ? "del" as const : "" as const, cl: b.changelists[0].cl, marks: [] })) }] }];
    b.reached = [];
    b.scene = null;
    for (const t of [b.issue!, b.solution!]) t.lines = [];
    v.files[UART] = { ...v.files[UART], functions: [{ side: "before", name: "alpha", first: own[0], last: own[1] }, { side: "after", name: "alpha", first: own[0], last: own[1] - 30 }] };
  });
  await page.route("**/api/reviews/*/file?*", (r) => r.fulfill({ status: 404, json: { detail: "gone" } }));
  await page.route("**/api/reviews/*/callers", (r) => r.fulfill({ json: { included: {}, functions: (["before", "after"] as const).map((side) => ({ name: "alpha", path: UART, side, first: own[0], last: side === "after" ? own[1] - 30 : own[1], entry: "", more: 0,
    others: false, pointer: false, way: [], goes_on: false, callers: [{ name: `caller_${side}`, path: UART, line: 120, lines: 1 }] })) } }));
  await page.goto(`${await review(page)}/b/1#solution`);
  const first = who(page).locator("> p").first();
  await scrollTo(page, 45);
  await expect.poll(async () => (await top(page)).name).toBe("in alpha()");
  await asks(page).click();
  await expect(first).toHaveText(/known to call alpha\(\)\. /);
  await expect(who(page).locator(".sl-frame")).toHaveText(/caller_after/);
  await scrollTo(page, 60, "old");
  await expect(asks(page)).toHaveAttribute("aria-expanded", "false");                                           // that answer isn't of this one
  await expect(first).toHaveText(/known to call alpha\(\)\. /);
  await asks(page).click();
  await expect(asks(page)).toHaveAttribute("aria-expanded", "true");
  await expect(first).toHaveText(/known to call alpha\(\) in the old code\. /);
  await expect(who(page).locator(".sl-frame")).toHaveText(/caller_before/);
});

/** An animation that ends in a file of its own, all of whose functions have many callers. `rows`: how long the file before that is. */
const busMany = (page: Page, rows = 0) => Promise.all([
  slides(page, (v) => {
    const b = v.batches[0], cl = b.changelists[0].cl;
    b.scene = own();
    if (rows) {                                            // nothing is said under a line, for the code jumps when its height changes; and of its second step nobody knows the way
      for (const step of b.scene.scene.now.steps) delete step.values;
      for (const t of [b.issue!, b.solution!]) t.lines = [];
      for (const run of b.scene.scene.now.steps[1].runs!) delete run.stack;
      b.files = [{ path: UART, also: [], hunks: [{ cl, rows: Array.from({ length: rows }, (_, i) => ({ old: null, new: i + 1, text: `    step(${i + 1});`, mark: "add" as const, cl, marks: [] })) }] }];
    }
    v.files[BUS] = { depot: "//fixture/hal/bus.c", cls: [], maps: {}, functions: [] };
  }),
  page.route("**/api/reviews/*/callers", async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.functions.push({ name: "bus_wait", path: BUS, side: "after", first: 38, last: 50, entry: "", more: 0, others: false, pointer: true, way: [], goes_on: false, cut: false });
    for (const f of j.functions) Object.assign(f, { callers: MANY }, rows ? { way: [], goes_on: false } : {});
    await r.fulfill({ response: res, json: j });
  }),
]);
/** To where a line of a file stands so far below the top of the code. */
const bring = async (page: Page, key: string, below: number) => { await expect(page.locator(`.gd-line[data-key="${key}"]`)).toBeAttached(); await page.evaluate(([key, below]) => {
  const box = document.querySelector(".sl-scroll")!, l = document.querySelector(`.gd-line[data-key="${key}"]`)!;
  box.dispatchEvent(new WheelEvent("wheel"));
  box.scrollTop += l.getBoundingClientRect().top - box.getBoundingClientRect().top - below;
}, [key, below] as const); };
/** The answer, the code in sight, and the headers there, the first of which stands on top. */
const stands = (page: Page) => page.evaluate(() => {
  const rect = (e: Element | null) => { const b = e?.getBoundingClientRect(); return b ? { top: b.top, bottom: b.bottom } : null; }, box = rect(document.querySelector(".sl-scroll"))!;
  const heads = [...document.querySelectorAll(".sl-file .sl-head")].map((h) => ({ path: h.closest("[data-path]")!.getAttribute("data-path"), ...rect(h)! })).filter((h) => h.bottom > box.top + 2 && h.top < box.bottom - 2);
  return { answer: rect(document.querySelector(".sl-told-who")), box, heads };
});
const over = (a: { top: number; bottom: number }, b: { top: number; bottom: number }) => Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5;

for (const size of TWO) test(`the answer goes away with the header it was asked from, and its button brings it back, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await fourFns(page, UART, "after", LOGGER);
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  await bring(page, `${UART}|new|60`, 80);
  const ask = file(page, UART).locator(".sl-whob");
  await ask.click();
  await expect(who(page)).toBeVisible();
  await who(page).getByRole("button", { name: "Close" }).focus();
  await bring(page, `${UART}|new|100`, 80);                                                                    // its header stays on top
  await page.waitForTimeout(200);
  await expect(who(page)).toBeVisible();
  await bring(page, `${LOGGER}|new|60`, 80);
  await expect(who(page)).toHaveCount(0);
  await expect(code(page)).toBeFocused();                                                                      // Close had it
  await bring(page, `${UART}|new|60`, 80);
  await page.waitForTimeout(200);
  await expect(who(page)).toHaveCount(0);
  await expect(ask).toHaveAttribute("aria-expanded", "false");
  await ask.click();
  await expect(who(page).locator("> p").first()).toContainText("alpha()");
});

for (const size of TWO) test(`the header on top stays free of the answer, whichever file it is, however small the window gets, at ${size.width}`, async ({ page }) => {
  await busMany(page);
  const base = await review(page);
  for (const from of ["header", "stack"]) {
    await page.setViewportSize(size);
    await page.goto("about:blank");
    await page.goto(`${base}/b/1#solution`);
    await part(page, "Animation");
    await moment(page, 4).click();
    await part(page, "Code");
    await page.waitForTimeout(700);
    await (from === "header" ? file(page, BUS).locator(".sl-whob") : onStack(page)).click();                      // it stands below, and the header of another file on top
    expect((await stands(page)).heads.length, "headers in sight").toBeGreaterThan(1);
    await expect(who(page)).toBeVisible();
    for (const to of [size, { width: size.width, height: 700 }, { width: size.width, height: 560 }, { width: 844, height: 390 }, size]) {
      await resized(page, to);
      await page.waitForTimeout(150);
      const { answer, box, heads } = await stands(page), at = `${from}, ${to.width}x${to.height}`;
      if (from === "header") expect(!!answer, at).toBe(!!answer && heads.some((h) => h.path === BUS)); else expect(answer, at).not.toBeNull();
      if (!answer) continue;
      expect(heads.filter((h, i) => ((i === 0 && h.top <= box.top + 1) || (from === "header" && h.path === BUS)) && over(answer, h)), at).toEqual([]);
      expect(answer.top >= box.top - 1 && answer.bottom <= box.bottom + 1, at).toBe(true);
    }
  }
});

test("the answer stands on the call stack however high that is made", async ({ page }) => {
  await busMany(page, 45);
  await page.goto(`${await review(page)}/b/1#solution`);
  await moment(page, 2).click();
  await page.waitForTimeout(700);
  await onStack(page).click();
  const split = page.getByRole("separator", { name: "Height of the call stack" });
  for (const key of ["ArrowUp", "ArrowUp", "ArrowDown"]) {
    const was = (await stands(page)).box.bottom;
    await split.press(key);
    await expect.poll(async () => (await stands(page)).box.bottom, key).not.toBe(was);
    await page.waitForTimeout(150);
    const { answer, box } = await stands(page);
    expect(Math.abs(answer!.bottom - box.bottom), key).toBeLessThan(2);
    expect(await covers(page), key).toEqual([]);
  }
});

/** A phone shows the code or the animation, so there it doesn't glide. */
test("an answer that is asked for while the code glides to its line covers neither once it is there", async ({ page }) => {
  await busMany(page, 45);
  await page.goto(`${await review(page)}/b/1#solution`);
  await moment(page, 2).click();
  await page.waitForTimeout(700);
  // the next moment runs in another file; its header is asked as soon as it comes into sight, on the way there
  const glided = await page.evaluate(async (path) => {
    const box = document.querySelector(".sl-scroll")!, frame = () => new Promise(requestAnimationFrame);
    document.querySelectorAll<HTMLElement>(".sl-bar")[3].click();
    for (let i = 0; i < 200; i++) {
      await frame();
      const head = document.querySelector(`[data-path="${path}"] .sl-head`), ask = head?.querySelector<HTMLElement>(".sl-whob"), at = head?.getBoundingClientRect(), b = box.getBoundingClientRect();
      if (!at || at.top > b.bottom - 4 || at.bottom < b.top || !document.querySelector(`[data-path="${path}"] .gd-line.lit`)) continue;
      const y = box.scrollTop;
      ask!.click();
      await new Promise((done) => setTimeout(done, 900));
      return Math.abs(box.scrollTop - y);
    }
    return -1;
  }, BUS);
  expect(glided, "it was on its way").toBeGreaterThan(60);
  await expect(who(page)).toBeVisible();
  expect(await covers(page)).toEqual([]);
});

for (const size of TWO) test(`Close stays in place while a long list of callers scrolls, and its lower edge says that there is more, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await fourFns(page, UART, "after", LOGGER);
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  await bring(page, `${UART}|new|66`, 80);
  await asks(page).click();
  const list = page.locator(".sl-told-who"), close = who(page).getByRole("button", { name: "Close" });
  await expect(list).toHaveAttribute("data-more", "down");
  expect(await list.evaluate((e) => getComputedStyle(e, "::after").backgroundImage)).toContain("gradient");
  const was = await close.boundingBox();
  await list.evaluate((e) => { e.scrollTop = 40; });
  await expect(list).toHaveAttribute("data-more", "up down");
  expect(await close.boundingBox()).toEqual(was);
  await list.evaluate((e) => { e.scrollTop = e.scrollHeight; });
  await expect(list).toHaveAttribute("data-more", "up");
  expect(await list.evaluate((e) => getComputedStyle(e, "::after").content)).toBe("none");
  expect(await close.boundingBox()).toEqual(was);
  const covered = await who(page).evaluate((w) => { const c = w.querySelector(".link")!.getBoundingClientRect(); return [...w.querySelectorAll(".sl-frame, p")].filter((e) => { const r = document.createRange(); r.selectNodeContents(e); const b = r.getBoundingClientRect(); return b.right > c.left + 1 && b.bottom > c.top + 1 && b.top < c.bottom - 1; }).length; });
  expect(covered, "nothing runs under it").toBe(0);
  await close.click();
  await expect(who(page)).toHaveCount(0);
  await expect(asks(page)).toBeFocused();
});

for (const size of TWO) test(`a caller is gone to, and one press leads back to the line that was read, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await fourFns(page);
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  await scrollTo(page, 66);
  await expect.poll(async () => (await top(page)).key).toBe(`${UART}|new|66`);
  const was = await same(page), back = page.getByRole("button", { name: "Back to uart.c:66" });
  await asks(page).click();
  await who(page).getByRole("button", { name: /caller_of_1/ }).click();
  await expect(marked(page)).toHaveAttribute("data-key", `${UART}|new|101`);
  await expect.poll(() => inView(page, "marked")).toBe(true);
  await back.click();
  await expect.poll(() => same(page)).toBe(was);
  await expect(back).toHaveCount(0);
  await expect(who(page)).toHaveCount(0);
  expect(await fits(page)).toEqual([]);
});

for (const size of TWO) test(`a function's name in a line can be asked too, and the comment on the line stays, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await fourFns(page);
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  await scrollTo(page, 96);
  await page.locator(`.gd-line[data-key="${UART}|new|100"]`).click();
  const box = change(page).getByRole("textbox"), named = change(page).locator(".gd-box .sl-whob");
  await box.fill("Why twice?");
  await expect(named).toHaveText(["Who calls twice()? uart.c:63", "Who calls twice()? uart.c:113", "Who calls alpha()?"]);         // two are called so
  await named.nth(1).click();
  await expect(who(page)).toContainText("caller_of_3");
  await expect(box).toHaveValue("Why twice?");
  await named.nth(2).click();
  await expect(who(page)).toHaveCount(1);
  await expect(who(page)).toContainText("No function outside tests is known to call alpha()");
  await expect(who(page)).not.toContainText("pointer");                                                         // nothing uses its address
  await expect(box).toHaveValue("Why twice?");
  await box.fill("");
});

test("where no caller is known, a call through a pointer is said not to be seen, unless nothing uses the function's address", async ({ page }) => {
  await fourFns(page);
  for (const [pointer, line] of [[true, false], [false, true]] as const) {
    await page.route("**/api/reviews/*/callers", (r) => r.fulfill({ json: { included: {}, functions: FNS.map(([fn, first, last]) => ({ name: fn, path: UART, side: "after", first, last, entry: "", more: 0, others: false, pointer, way: [], goes_on: false, callers: [] })) } }));
    await page.goto(`${await review(page)}/b/1#solution`);
    await scrollTo(page, 66);
    await expect(stack(page)).toContainText("no known caller outside tests");
    if (line) await expect(stack(page)).not.toContainText("pointer"); else await expect(stack(page)).toContainText("a call through a pointer isn’t seen");
  }
});

for (const plays of [true, false]) test(`on a phone nothing in the call stack lies over anything else, ${plays ? "beside an animation" : "of the function that is read"}`, async ({ page }) => {
  await page.setViewportSize(TWO[1]);
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE);
    for (const step of s.scene.now.steps) for (const r of step.runs ?? []) delete r.stack;
    v.batches[0].scene = plays ? s : null;
  });
  await page.route("**/api/reviews/*/callers", async (r) => {
    const res = await r.fetch(), j = await res.json();
    for (const f of j.functions) if (f.name === "uart_send") Object.assign(f, { goes_on: true, way: ["main", "service_layer_starts", "logger_write_every_line"].map((name, i) => ({ name, path: `service/of_the_logger_${i}.c`, line: 100 + i, lines: 1 })) });
    await r.fulfill({ response: res, json: j });
  });
  await page.goto(`${await review(page)}/b/1#solution`);
  if (plays) {
    await part(page, "Animation");
    await moment(page, 2).click();
  }
  await part(page, "Code");
  await expect(stack(page).locator(".sl-up")).toBeVisible();
  await expect(stack(page)).toContainText("found in the code");
  const over = await stack(page).evaluate((s) => {
    const all = [...s.querySelectorAll(":scope > div > *")].map((e) => { const r = document.createRange(); r.selectNodeContents(e); return { says: e.textContent, b: r.getBoundingClientRect() }; });
    return all.flatMap((a, i) => all.slice(i + 1).filter(({ b }) => a.b.left < b.right - 1 && b.left < a.b.right - 1 && a.b.top < b.bottom - 4 && b.top < a.b.bottom - 4).map((b) => `${a.says} / ${b.says}`));
  });
  expect(over).toEqual([]);
});
