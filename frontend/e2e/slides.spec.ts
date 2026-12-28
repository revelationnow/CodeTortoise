import { readdirSync, readFileSync } from "node:fs";
import { expect, type Locator, type Page } from "@playwright/test";
import type { Scene } from "../src/scenes/scene";
import type { SceneView, SlidesView } from "../src/slides/types";
import { expectNamed, GUIDED, login, test } from "./helpers";
import { densest, longest, LONG_WRITE } from "./slides.scenes";

/** A review with AI opens on one screen: each batch tells its issue, then its solution, beside its animation, its code and its call stack
 * (spec 2026-12-27-issue-then-solution §3). The words are the fake model's (backend/tests/scripted_llm.py), the scenes slides.scenes.ts's. */

const SIZES = [{ width: 1280, height: 720 }, { width: 1440, height: 900 }, { width: 390, height: 760 }];
const DESKTOP = SIZES.slice(0, 2), SAMPLES = new URL("../src/scenes/samples/", import.meta.url).pathname;
test.use({ baseURL: GUIDED, viewport: SIZES[0] });

const SHORTS = ["Long writes refused", "Logger level", "UART struct grows", "Engine steps by 3"];
/** Every stop between two looks at the overview, and what Next says there. */
const STOPS = [
  ["Every write looked like a success", "Next: the solution Long writes are refused and counted"], ["Long writes are refused and counted", "Next batch Logger level"],
  ["No log level", "Next: the solution The logger gets a level"], ["The logger gets a level", "Next batch UART struct grows"],
  ["Registers were signed", "Next: the solution The UART struct grows, and registers become unsigned"],
  ["The UART struct grows, and registers become unsigned", "Next batch Engine steps by 3"],
  ["Steps were too short", "Next: the solution The engine steps by 3, not 2"], ["The engine steps by 3, not 2", "Back to the overview 0 of 4 reviewed"],
];

let made: Promise<string> | null = null;
/** The demo's changelists reviewed, with the read made; one review for all the tests of a worker. */
async function review(page: Page, user = "demo"): Promise<string> {
  await login(page, "demo");
  made ??= (async () => {
    const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "" } });
    expect(res.ok()).toBe(true);
    const { id } = await res.json();
    await expect.poll(async () => (await (await page.request.get(`/api/reviews/${id}`)).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true });
    return `/r/${id}`;
  })();
  const base = await made;
  if (user !== "demo") await login(page, user);
  return base;
}

/** Serves the review's slides with `edit` applied, whole each time. */
async function slides(page: Page, edit: (v: SlidesView) => void) {
  await page.route("**/api/reviews/*/slides", async (route) => {
    const { "if-none-match": _, ...headers } = route.request().headers();
    const res = await route.fetch({ headers }), j = await res.json();
    edit(j);
    await route.fulfill({ response: res, json: j });
  });
}
const animated = (v: SlidesView) => { v.batches[0].scene = LONG_WRITE; };

/** `n` lines more at the top of uart.c, in the slides and in the file. */
async function longer(page: Page, n: number) {
  const top = Array.from({ length: n }, (_, i) => `/* line ${i + 1} */`), up = (x: number | null) => (x === null ? null : x + n);
  await slides(page, (v) => {
    const b = v.batches[0];
    for (const f of b.files) for (const h of f.hunks) for (const r of h.rows) { r.old = up(r.old); r.new = up(r.new); }
    for (const t of [b.issue!, b.solution!]) for (const l of t.lines) l.line += n;
    for (const r of b.reached) if (r.path === "driver/uart.c") { r.line = up(r.line); for (const x of r.rows) { x.old = up(x.old); x.new = up(x.new); } }
  });
  await page.route("**/api/reviews/*/file?*uart.c*", async (route) => {
    const res = await route.fetch(), j = await res.json(), add = (t: string) => `${top.join("\n")}\n${t}`;
    await route.fulfill({ response: res, json: { ...j, before: add(j.before), after: add(j.after), functions: j.functions?.map((f: any) => ({ ...f, first: f.first + n, last: f.last + n })) } });
  });
}

const tabs = (page: Page) => page.getByRole("navigation", { name: "Batches" });
const next = (page: Page) => page.locator(".sl-next"), back = (page: Page) => page.getByRole("button", { name: "Back", exact: true });
const topic = (page: Page) => page.locator('.sl-topic > button[aria-expanded="true"] b');
const change = (page: Page) => page.getByRole("region", { name: "The change" });
const file = (page: Page, path: string) => change(page).getByRole("region", { name: path, exact: true });
const code = (page: Page) => page.locator(".sl-scroll");
const lit = (page: Page) => page.locator(".gd-line.lit:not([aria-hidden])"), marked = (page: Page) => page.locator(".gd-line.marked:not([aria-hidden])");
const play = (page: Page) => page.locator(".sl-play"), moment = (page: Page, n: number) => page.getByRole("button", { name: new RegExp(`^Moment ${n} of `) });
const stack = (page: Page) => page.getByRole("region", { name: /^Call stack/ });
const said = (page: Page) => page.locator(".sl-said");
const theme = (page: Page, name: "light" | "dark") => page.evaluate((t) => { document.documentElement.dataset.theme = t; }, name);

/** Nothing but the panels scrolls, and nothing sticks out of the window. */
const fits = (page: Page) => page.evaluate(() => {
  const out: string[] = [], el = document.scrollingElement!;
  if (el.scrollHeight > innerHeight || el.scrollWidth > innerWidth) out.push(`the page is ${el.scrollWidth} by ${el.scrollHeight}`);
  for (const sel of ["main", ".sl-slide", ".sl-overview", ".sl-right", ".sl-dock", ".sl-next", ".sl-film", ".sl-change"])
    for (const e of document.querySelectorAll<HTMLElement>(sel)) {
      const b = e.getBoundingClientRect();
      if (b.width && (b.right > innerWidth + 0.5 || b.bottom > innerHeight + 0.5 || b.left < -0.5 || b.top < -0.5)) out.push(`${sel} is outside`);
      if (sel !== ".sl-next" && b.width && getComputedStyle(e).overflowY !== "auto" && e.scrollHeight > e.clientHeight + 1) out.push(`${sel} is ${e.scrollHeight} high in ${e.clientHeight}`);
    }
  return out;
});
/** The first lit line, or the marked one, stands wholly in the part of the code that can be seen. */
const inView = (page: Page, which = "lit") => page.evaluate((which) => {
  const l = document.querySelector(`.gd-line.${which}:not([aria-hidden])`)?.getBoundingClientRect(), box = document.querySelector(".sl-scroll")!.getBoundingClientRect();
  return !!l && l.top >= box.top && l.bottom <= box.bottom;
}, which);
/** How many whole lines of code can be read between the file's header and the call stack. */
const linesSeen = (page: Page) => page.evaluate(() => {
  const { top, bottom } = document.querySelector(".sl-scroll")!.getBoundingClientRect(), high = document.querySelector<HTMLElement>(".gd-line")!.offsetHeight;
  return Math.floor((bottom - top - document.querySelector<HTMLElement>(".sl-head")!.offsetHeight) / high);
});

test("Next alone goes through every topic of every batch, and Back returns the same way", async ({ page }) => {
  await page.goto(await review(page));
  await expect(page.getByRole("heading", { level: 1, name: /Sending over 64 bytes/ })).toBeVisible();
  await expect(tabs(page).getByRole("link")).toHaveText(["Overview", ...SHORTS]);
  await expect(next(page)).toHaveAccessibleName("Start with Long writes refused");
  await expect(back(page)).toHaveCount(0);
  for (const [title, says] of STOPS) {
    await next(page).click();
    await expect(topic(page)).toHaveText(title);
    await expect(next(page)).toHaveAccessibleName(says);
  }
  await expect(tabs(page).getByRole("link", { name: "Engine steps by 3" })).toHaveAttribute("aria-current", "page");
  for (const [title] of STOPS.slice(0, -1).reverse()) {
    await back(page).click();
    await expect(topic(page)).toHaveText(title);
  }
  await back(page).click();
  await expect(next(page)).toHaveAccessibleName("Start with Long writes refused");
});

test("the arrow keys go on and back, and every slide has an address and a step in the browser's history", async ({ page }) => {
  const base = await review(page);
  await page.goto(base);
  await expect(next(page)).toBeVisible();
  for (const [title] of STOPS.slice(0, 3)) { await page.keyboard.press("ArrowRight"); await expect(topic(page)).toHaveText(title); }
  expect(new URL(page.url()).pathname + new URL(page.url()).hash).toBe(`${base}/b/2`);
  await page.goBack();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  expect(new URL(page.url()).hash).toBe("#solution");
  await page.reload();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await page.keyboard.press("ArrowLeft");
  await expect(topic(page)).toHaveText(STOPS[0][0]);
});

test("a topic tells what was wrong and whose words say so; one that wasn't opened yet says it is unread", async ({ page }) => {
  await slides(page, (v) => {
    Object.assign(v.batches[0].issue!, { quote: "Writes longer than the FIFO were dropped in silence.", by: "CL 101", inferred: false });
  });
  await page.goto(`${await review(page)}/b/1`);
  const cards = page.locator(".sl-topic");
  await expect(cards.nth(0)).toContainText("The issue");
  await expect(cards.nth(0).locator("blockquote")).toHaveText("Writes longer than the FIFO were dropped in silence.From the description of CL 101");
  await expect(cards.nth(1)).toContainText("Unread");
  await cards.nth(1).getByRole("button", { name: /Long writes are refused/ }).click();
  await expect(cards.nth(1)).toContainText("Does this solve the issue?");
  await expect(cards.nth(0)).not.toContainText("Unread");
  await tabs(page).getByRole("link", { name: "UART struct grows" }).click();
  await expect(cards.nth(0)).toContainText("Read from the code. The description gives no reason for this part.");
  await tabs(page).getByRole("link", { name: "Logger level" }).click();
  await expect(cards.nth(0)).toContainText("The need");
});

test("Start, Next and Back stand in one place, on every slide of a size", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(base);
    const start = (await next(page).boundingBox())!, backs = new Set<string>();
    for (const [title] of STOPS) {
      await next(page).click();
      await expect(topic(page)).toHaveText(title);
      const b = (await next(page).boundingBox())!, k = (await back(page).boundingBox())!;
      for (const side of ["x", "y", "width", "height"] as const) expect(Math.abs(b[side] - start[side]), `${title}: ${side} of Next at ${size.width}`).toBeLessThanOrEqual(1);
      backs.add([k.x, k.y, k.width, k.height].map(Math.round).join());
      const { x, width } = (await play(page).count()) && size.width > 820 ? (await play(page).boundingBox())! : { x: k.x, width: 0 };
      expect(k.x - x - width).toBeLessThan(40);                                  // Play, Back and Next stand together
    }
    expect([...backs]).toHaveLength(1);
  }
});

for (const size of SIZES)
  test(`nothing scrolls but the panels, at ${size.width} by ${size.height}, in both themes, at every topic and moment`, async ({ page }) => {
    test.setTimeout(240_000);
    await page.setViewportSize(size);
    await slides(page, animated);
    await page.goto(await review(page));
    for (const name of ["light", "dark"] as const) {
      await theme(page, name);
      expect(await fits(page)).toEqual([]);
      for (const [title] of STOPS) {
        await next(page).click();
        await expect(topic(page)).toHaveText(title);
        for (const tab of size.width > 820 ? [null] : ["Animation", "Code"]) {
          const button = tab && page.getByRole("button", { name: tab, exact: true });
          if (button && (await button.count())) await button.click();
          expect(await fits(page), title).toEqual([]);
          for (let n = 1, all = await page.locator(".sl-bar").count(); n <= all && (await moment(page, n).isVisible()); n++) {
            await moment(page, n).click();
            expect(await fits(page), `${title}, moment ${n}`).toEqual([]);
          }
        }
      }
      await next(page).click();
      await expect(next(page)).toHaveAccessibleName(/^Start with/);
    }
  });

test("the longest texts, names and call paths fit too", async ({ page }) => {
  const long = (n: number, word: string) => word.repeat(Math.ceil(n / word.length)).slice(0, n).trimEnd();
  await slides(page, (v) => {
    for (const b of v.batches) {
      b.short = long(22, "Longest short names ");
      for (const t of [b.issue!, b.solution!]) {
        t.title = long(60, "Every write that was too long ");
        t.what = `${long(108, "The driver sends more than fits ")}. ${long(108, "It says nothing ")}.`;
        t.hit = `${long(108, "Messages arrive cut short ")}. ${long(108, "Nobody hears of it ")}.`;
        Object.assign(t, { quote: long(300, "This is what the author wrote about it "), by: "CL 101", inferred: false });
      }
      b.scene = longest();
    }
  });
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(`${base}/b/1#solution`);
    for (const tab of size.width > 820 ? [null] : ["Animation", "Code"]) {
      if (tab) await page.getByRole("button", { name: tab, exact: true }).click();
      expect(await fits(page)).toEqual([]);
      if (await moment(page, 6).isVisible()) await moment(page, 6).click();
      expect(await fits(page)).toEqual([]);
    }
    if (size.width > 820) {
      const tell = page.locator(".sl-tell");
      expect(await tell.evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(0);
      await expect(stack(page).locator(".sl-frame.here")).toBeInViewport({ ratio: 0.9 });       // where it is now, of ten calls
    }
  }
});

test("the line of each moment is lit and in view: an old one in the issue, a new one in the solution", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await expect(page.getByText("Old code", { exact: true })).toBeVisible();
  for (const [n, text, old] of [[2, "hal_write(u->regs, REG_STATUS, buf[i]);", "15"], [3, "return 0;", "16"]] as const) {
    await moment(page, n).click();
    await expect(lit(page)).toHaveCount(1);
    await expect(lit(page)).toContainText(text);
    await expect(lit(page)).toHaveAttribute("data-old", old);
    await expect.poll(() => inView(page)).toBe(true);
  }
  await next(page).click();
  await expect(page.getByText("New code", { exact: true })).toBeVisible();
  for (const [n, text, now] of [[2, "*err += 1;", "17"], [3, "return -2;", "18"]] as const) {
    await moment(page, n).click();
    await expect(lit(page)).toContainText(text);
    await expect(lit(page)).toHaveAttribute("data-new", now);
    await expect.poll(() => inView(page)).toBe(true);
  }
  await expect(page.locator(".gd-tip")).toContainText("return -2 when len > 64");
  await moment(page, 4).click();                                                 // in a file that this batch leaves alone
  await expect(file(page, "service/logger.c")).toContainText("not changed in this batch");
  await expect(file(page, "service/logger.c").locator(".gd-line.lit")).toContainText("lg->dropped++");
  await expect.poll(() => inView(page)).toBe(true);
});

test("a scene plays only when it is asked to: by its button, by a click on the picture, or with Space", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await expect(play(page)).toHaveText("Play");
  await page.waitForTimeout(1500);
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await expect(moment(page, 2)).toHaveAttribute("aria-current", "step", { timeout: 4000 });
  await expect(lit(page)).toContainText("if (len > 64) {");                       // the first line of the moment, before the second
  await page.locator(".sl-picture").click();
  await expect(play(page)).toHaveText("Play");
  await page.locator("h1").click();
  await page.keyboard.press("Space");
  await expect(play(page)).toHaveText("Pause");
  await expect(play(page)).toHaveText("Replay", { timeout: 10_000 });
  await expect(moment(page, 4)).toHaveAttribute("aria-current", "step");
  await play(page).click();
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");
  await next(page).focus();
  await page.keyboard.press("Space");                                            // on a button, Space is the button's
  await expect(topic(page)).toHaveText(STOPS[2][0]);
});

test("the values stand beside the picture as they are at the moment, with what changed", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  const rows = page.getByRole("table", { name: "Variables, with example values" }).getByRole("row");
  await expect(rows).toHaveText(["len100", "errors0", "result–"]);
  await moment(page, 2).click();
  await expect(rows).toHaveText(["len100", "errors0 1", "result–"]);
  await expect(rows.nth(1)).toHaveClass("changed");
  await expect(said(page)).toHaveText("100 is more than 64, so the driver counts an error.");
  await expect(said(page)).toHaveAttribute("aria-live", "polite");
  await expect(page.getByText("Suggested by AI. Not confirmed by the creator.")).toBeVisible();
  await expect(page.locator("ol.vh > li")).toHaveCount(4);
});

/** Every place that the message on the picture is drawn at from now on. */
const watch = (page: Page) => page.evaluate(() => {
  const seen = new Set<string>(), look = () => { const e = document.querySelector(".sl-picture [data-id=msg]")!; seen.add([e.querySelector("rect")!.getAttribute("x"), e.getAttribute("opacity")].join()); requestAnimationFrame(look); };
  (window as any).seen = seen;
  look();
});
test("with reduced motion a scene goes from still to still", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page), places = async () => {
    await page.goto(`${base}/b/1#solution`);
    const stills = new Set<string>();
    for (const n of [1, 2, 3, 4]) { await moment(page, n).click(); stills.add(await page.locator(".sl-picture [data-id=msg]").evaluate((e) => [e.querySelector("rect")!.getAttribute("x"), e.getAttribute("opacity")].join())); }
    await watch(page);
    await play(page).click();
    await expect(play(page)).toHaveText("Pause");
    await expect(play(page)).toHaveText("Replay", { timeout: 15_000 });
    return { stills, seen: await page.evaluate(() => [...(window as any).seen] as string[]) };
  };
  const moves = await places();
  expect(moves.seen.length).toBeGreaterThan(moves.stills.size + 3);              // else nothing is measured
  await page.emulateMedia({ reducedMotion: "reduce" });
  const still = await places();
  expect(still.seen.filter((x) => !still.stills.has(x))).toEqual([]);
});

test("a batch without a scene has its code at full height, and says so", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page);
  await page.goto(`${base}/b/1`);
  const small = (await change(page).boundingBox())!.height;
  await page.goto(`${base}/b/4`);
  await expect(page.getByText("No animation", { exact: true })).toBeVisible();
  await expect(play(page)).toHaveCount(0);
  expect((await change(page).boundingBox())!.height).toBeGreaterThan(small + 180);
  await expect(marked(page)).toContainText("r.n += 2;");                          // what the topic speaks of
});

test("the function at the reading line stands in the file's header, and unchanged lines open by 5, by 10 and all, and shut again", async ({ page }) => {
  await longer(page, 80);
  await page.goto(`${await review(page)}/b/1`);
  const uart = file(page, "driver/uart.c"), head = uart.locator(".sl-fn"), gap = uart.locator(".sl-gap").first(), lines = uart.locator(".gd-line");
  await expect(head).toHaveText("in uart_send()");
  await expect(gap).toContainText("90 unchanged lines, then uart_send()");
  const shut = await lines.count(), rows = await lines.allTextContents();
  await gap.getByRole("button", { name: "Show 5 more lines, upward" }).click();
  await expect(lines).toHaveCount(shut + 5);
  await gap.getByRole("button", { name: "Show 10 more lines, upward" }).click();
  await expect(lines).toHaveCount(shut + 15);
  await expect(gap).toContainText("75 unchanged lines");
  await gap.getByRole("button", { name: "Show all 75 lines" }).click();
  await code(page).evaluate((e) => e.scrollTo(0, 0));
  await expect(head).toHaveText("");                                             // the comments at the top are in none
  while (await uart.locator(".sl-gap").count()) await uart.locator(".sl-gap").first().getByRole("button", { name: /^Show all/ }).click();
  const got = await uart.locator(".gd-line").evaluateAll((all) => all.map((e) => [(e as HTMLElement).dataset.new, e.classList.contains("d"), e.querySelector(".tx")!.textContent] as const));
  const depot = "//fixture/driver/uart.c", text = await (await page.request.get(`${new URL(page.url()).pathname.replace("/r/", "/api/reviews/").replace("/b/1", "")}/file?path=${encodeURIComponent(depot)}`)).json();
  const whole = [...Array.from({ length: 80 }, (_, i) => `/* line ${i + 1} */`), ...text.after.split("\n").slice(0, -1)];
  expect(got.filter(([, gone]) => !gone).map(([, , t]) => t)).toEqual(whole);
  await code(page).evaluate((e) => { e.scrollTo(0, e.scrollHeight); });
  await uart.getByRole("button", { name: "Collapse lines" }).click();
  await expect(lines).toHaveText(rows);
});

test("Stacked or side by side stays chosen over a reload", async ({ page }) => {
  await page.setViewportSize(SIZES[1]);
  await page.goto(`${await review(page)}/b/1`);
  const both = change(page).getByRole("button", { name: "Side by side" });
  await expect(both).toHaveAttribute("aria-pressed", "false");
  await both.click();
  await expect(page.locator(".gd-two").first()).toBeVisible();
  await expect(page.locator(".sl-left")).toBeVisible();                          // there is room beside the topics
  await page.reload();
  await expect(both).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".gd-two").first()).toBeVisible();
  await both.click();
  await expect(page.locator(".gd-two")).toHaveCount(0);
});

test("in a narrower window Side by side takes the whole of it, and gives it back", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1`);
  const both = change(page).getByRole("button", { name: "Side by side" }), full = change(page).getByRole("button", { name: "Full size" });
  await both.click();
  await expect(full).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".gd-two").first()).toBeVisible();
  await both.click();
  await expect(full).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator(".gd-two")).toHaveCount(0);
  await full.click();
  await both.click();
  await both.click();
  await expect(full).toHaveAttribute("aria-pressed", "true");                    // the reader's own Full size stays
  await both.click();
  await page.keyboard.press("Escape");
  await expect(page.locator(".gd-two")).toHaveCount(0);                          // no two narrow columns
});

test("Full size gives the code the window; Next and Escape leave it", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  const full = change(page).getByRole("button", { name: "Full size" }), was = (await change(page).boundingBox())!, stands = (await next(page).boundingBox())!;
  await full.click();
  await expect(page.locator(".sl-left")).toBeHidden();
  await expect(page.locator(".sl-film")).toBeHidden();
  const big = (await change(page).boundingBox())!;
  expect(big.width).toBeGreaterThan(1200);
  expect(big.height).toBeGreaterThan(was.height + 180);
  expect(await next(page).boundingBox()).toEqual(stands);
  await expect(page.locator(".sl-bar2")).toContainText("Long writes refused. The issue: Every write looked like a success");
  await page.keyboard.press("Escape");
  await expect(page.locator(".sl-left")).toBeVisible();
  await full.click();
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await expect(page.locator(".sl-left")).toBeVisible();
  await expect(full).toHaveAttribute("aria-pressed", "false");
});

test("the code this change reaches stands below its own files, with how it is reached", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1`);
  const reached = change(page).getByRole("button", { name: /^Code this change reaches/ });
  await expect(reached).toHaveAttribute("aria-expanded", "false");
  await reached.click();
  const caller = change(page).getByRole("region", { name: "logger_write in service/logger.c" });
  await expect(caller).toContainText("result compared with !=0");
  await expect(caller).toContainText("if (uart_send(lg->uart, msg, len) != 0) {");
  await expect(change(page)).not.toContainText(/Copes|Ignores it|Side effect/);
});

test("the call stack of each moment stands under the code, and a click on a name leads to its line", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page).getByRole("heading")).toHaveText("Call stack, before");
  await expect(stack(page).getByRole("listitem")).toHaveText(["mainmain.c:11", "→logger_writelogger.c:13", "→uart_senduart.c:15"]);
  await expect(stack(page).getByRole("listitem").last()).toHaveAttribute("aria-current", "true");
  await next(page).click();
  await moment(page, 2).click();
  await expect(stack(page).getByRole("heading")).toHaveText("Call stack");
  await expect(stack(page).getByRole("listitem")).toHaveText(["…", "→logger_writelogger.c:13", "→uart_senduart.c:17"]);
  await stack(page).getByRole("button", { name: /logger_write/ }).click();
  await expect(marked(page)).toContainText("if (uart_send(lg->uart, msg, len) != 0) {");
  await expect.poll(() => inView(page, "marked")).toBe(true);
  await expect(lit(page)).toContainText("*err += 1;");                            // which still runs
  await stack(page).getByRole("button", { name: /uart_send/ }).click();
  await expect(marked(page)).toHaveCount(0);
  await expect.poll(() => inView(page)).toBe(true);
});

test("the call stack is never blank: the first path before anything ran, the last one after, and what is known where the scene names none", async ({ page }) => {
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE), steps = s.scene.before!.steps;
    delete steps[1].runs![1].stack;                                              // nobody knows how the second line was reached
    steps[2].runs = [{ line: null }];                                            // and then nothing runs
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1`);
  const items = stack(page).getByRole("listitem"), high = async () => (await stack(page).boundingBox())!.height, was = await high();
  await expect(stack(page).getByRole("heading")).toHaveText("Coming up");
  await expect(items).toHaveText(["mainmain.c:11", "→logger_writelogger.c:13", "→uart_senduart.c:14"]);
  await expect(stack(page)).toHaveClass(/dim/);
  await moment(page, 2).click();
  await expect(items).toHaveText(["2 known callers", "→uart_senduart.c:15", "Who calls it?"]);
  await expect(stack(page)).not.toHaveClass(/dim/);
  await moment(page, 3).click();
  await expect(stack(page).getByRole("heading")).toHaveText("Last ran");
  await expect(items).toHaveText(["2 known callers", "→uart_senduart.c:15", "Who calls it?"]);
  await expect(stack(page)).toHaveClass(/dim/);
  expect(await high()).toBe(was);                                                // nothing jumps while it plays
  await next(page).click();
  await moment(page, 4).click();                                                 // the only call that there is
  await expect(stack(page).getByRole("heading")).toHaveText("Known calls");
  await expect(items.filter({ hasText: "main.c:11" })).toHaveCount(1);
  await expect(items.filter({ hasText: "logger_writelogger.c:14" })).toHaveAttribute("aria-current", "true");
});

test("a topic without any known path has one row for it, and the code gets the room", async ({ page }) => {
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE);
    for (const act of [s.scene.before!, s.scene.now]) for (const step of act.steps) for (const r of step.runs ?? []) delete r.stack;
    s.scene.now.steps.pop();
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1`);
  expect((await stack(page).boundingBox())!.height).toBeLessThanOrEqual(32);
  await expect(stack(page)).toHaveText("No line runs yet.");
  await moment(page, 2).click();
  await expect(stack(page)).toContainText("In uart_send() uart.c:15. 2 known callers.");
  expect(await linesSeen(page)).toBeGreaterThanOrEqual(8);
  await stack(page).getByRole("button", { name: "Who calls it?" }).click();
  const who = page.locator(".sl-who");
  await expect(who).toContainText("2 calls of uart_send() found in the code.");
  await expect(who).toContainText("would not be among them");                    // it isn't said to be the whole list
  await expect(who.locator("li")).toHaveText(["logger_writelogger.c:12", "logger_flushlogger.c:21"]);
  await moment(page, 3).click();
  await expect(who).toHaveCount(0);
});

test("a function nobody is known to call says so, and one where the program starts too", async ({ page }) => {
  await page.route("**/api/reviews/*/callers", async (route) => {
    const res = await route.fetch(), j = await res.json();
    for (const f of j.functions) if (f.name === "uart_send") Object.assign(f, f.side === "before" ? { callers: [], way: [], goes_on: false } : { callers: [], way: [], entry: true });
    await route.fulfill({ response: res, json: j });
  });
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE);
    for (const act of [s.scene.before!, s.scene.now]) delete act.steps[1].runs![1].stack;
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page).getByRole("listitem")).toHaveText(["callers not known", "→uart_senduart.c:15", "Who calls it?"]);
  await stack(page).getByRole("button", { name: "Who calls it?" }).click();
  await expect(page.locator(".sl-who")).toContainText("No call of uart_send() was found in the code. It may be called through a pointer");
  await next(page).click();
  await moment(page, 2).click();
  await expect(stack(page).getByRole("listitem")).toHaveText(["uart_senduart.c:17", "the program starts here"]);
});

test("the call stack is made higher or lower with the mouse and with the keys, and stays so", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  const bar = page.getByRole("separator", { name: "Height of the call stack" }), high = async () => Math.round((await stack(page).boundingBox())!.height);
  const was = await high(), at = (await bar.boundingBox())!;
  await page.mouse.move(at.x + 200, at.y + 3);
  await page.mouse.down();
  await page.mouse.move(at.x + 200, at.y - 47, { steps: 4 });
  await page.mouse.up();
  expect(await high()).toBe(was + 50);
  await bar.focus();
  await page.keyboard.press("ArrowDown");
  expect(await high()).toBe(was + 34);
  expect(await fits(page)).toEqual([]);
  await page.reload();
  await moment(page, 2).click();
  expect(await high()).toBe(was + 34);
  await page.mouse.move(at.x + 200, (await bar.boundingBox())!.y + 3);           // a finger's drag that the system takes over ends there
  await page.mouse.down();
  await page.mouse.move(at.x + 200, at.y - 20, { steps: 2 });
  const then = await high();
  await bar.dispatchEvent("pointercancel", { pointerId: 1 });
  await page.mouse.move(at.x + 200, at.y - 90, { steps: 2 });
  expect(await high()).toBe(then);
  await page.mouse.up();
});

test("a call stack made high elsewhere leaves the code its lines, at every size", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  const full = change(page).getByRole("button", { name: "Full size" }), bar = page.getByRole("separator", { name: "Height of the call stack" });
  await full.click();
  const at = (await bar.boundingBox())!;
  await page.mouse.move(at.x + 200, at.y + 3);
  await page.mouse.down();
  await page.mouse.move(at.x + 200, at.y - 600, { steps: 4 });
  await page.mouse.up();
  expect((await stack(page).boundingBox())!.height).toBeGreaterThan(500);
  const enough = async (where: string) => { expect(await linesSeen(page), where).toBeGreaterThanOrEqual(7); expect(await fits(page), where).toEqual([]); };
  await enough("in Full size");
  await page.keyboard.press("Escape");
  await enough("after Full size");
  await page.setViewportSize(SIZES[0]);
  await enough("in a smaller window");
  await page.reload();
  await moment(page, 2).click();
  await enough("after a reload");
});

test("Looks good marks a batch reviewed, on its tab and on the overview, and can be taken back", async ({ page }) => {
  const base = await review(page);
  await page.goto(`${base}/b/2#solution`);
  await page.getByRole("button", { name: "Looks good" }).click();
  await expect(page.locator(".sl-topic")).toContainText(["", "Looks good"]);
  await expect(tabs(page).getByRole("link", { name: /Logger level/ })).toHaveAccessibleName("Logger level reviewed");
  await tabs(page).getByRole("link", { name: "Overview" }).click();
  await expect(page.getByRole("heading", { name: "1 of 4 reviewed" })).toBeVisible();
  await page.goto(`${base}/b/2#solution`);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("button", { name: "Looks good" })).toBeVisible();
});

test("a line and a topic take a comment, and Ask AI begins one to the AI", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1#solution`);
  await page.locator('.gd-line[data-new="18"]').click();
  const box = page.locator(".gd-thread").getByPlaceholder("Leave a comment…");
  await expect(box).toBeFocused();
  await box.fill("Why two?");
  await page.keyboard.press("ArrowRight");                                       // in a box the keys are the box's
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await page.locator(".gd-thread").getByRole("button", { name: "Comment" }).click();
  await expect(page.locator(".gd-thread .thread")).toContainText("Why two?");
  await page.locator(".sl-topic").getByRole("button", { name: "Comment", exact: true }).click();
  await page.locator(".sl-topic").getByPlaceholder("Leave a comment…").fill("Good.");
  await page.locator(".sl-topic .composer").getByRole("button", { name: "Comment" }).click();
  await expect(page.locator(".sl-topic .thread")).toContainText("Good.");
});

test("Ask AI asks: about the line that runs, or the one that is read, and says who sees it", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await moment(page, 2).click();
  await expect.poll(() => inView(page)).toBe(true);
  const uart = file(page, "driver/uart.c"), box = page.locator(".gd-thread .gd-box");
  await uart.getByRole("button", { name: "Ask AI" }).click();
  await expect(page.locator(".gd-thread").filter({ has: page.locator(".gd-box") })).toHaveAttribute("data-thread", "driver/uart.c|new|17");
  await expect(box.getByPlaceholder("Ask about uart_send()")).toBeFocused();
  await expect(box.getByRole("button", { name: "Ask", exact: true })).toBeVisible();
  await expect(box).toContainText("Everyone in this review sees the question and the answer.");
  await box.getByRole("button", { name: "Who calls it?" }).click();
  await expect(box.locator(".sl-who li")).toHaveText(["logger_writelogger.c:13", "logger_flushlogger.c:22"]);
  expect(await fits(page)).toEqual([]);
  const sent = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/comments"));
  await page.route("**/comments", (route) => (route.request().method() === "POST" ? route.fulfill({ status: 503, json: { detail: "Not now" } }) : route.fallback()));
  await box.getByRole("textbox").fill("Why 64?");
  await page.reload();                                                           // a question stays one
  await box.getByRole("button", { name: "Ask", exact: true }).click();
  expect((await sent).postDataJSON().body).toBe("@tortoise Why 64?");
  await box.getByRole("button", { name: "Discard" }).click();
  await code(page).evaluate((e) => { e.scrollTo(0, e.scrollHeight); });
  const card = page.locator(".sl-topic.open");
  await card.getByRole("button", { name: "Ask AI" }).click();
  await expect(card.getByPlaceholder("Ask about the solution")).toBeFocused();
  await expect(card.getByRole("button", { name: "Ask", exact: true })).toBeVisible();
  await expect(card).toContainText("Everyone in this review sees the question and the answer.");
  await card.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(card.getByPlaceholder("Leave a comment…")).toBeVisible();
});

test("Ask AI is about the line at the reading line when the lit one is out of sight", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  const uart = file(page, "driver/uart.c"), line = Number(await marked(page).getAttribute("data-old"));
  await expect(uart.locator(".sl-gap").first()).toBeVisible();                   // the file's text is here
  while (await uart.locator(".sl-gap").count()) await uart.locator(".sl-gap").first().getByRole("button", { name: /^Show all/ }).click();
  await code(page).hover();
  await page.mouse.wheel(0, -5000);
  await expect.poll(() => code(page).evaluate((e) => e.scrollTop)).toBe(0);
  await uart.getByRole("button", { name: "Ask AI" }).click();
  const no = Number((await page.locator(".gd-thread").filter({ has: page.locator(".gd-box") }).getAttribute("data-thread"))!.split("|")[2]);
  expect(no).toBeLessThan(line - 4);
});

test("on a phone a slide has three tabs, with its controls below", async ({ page }) => {
  await page.setViewportSize(SIZES[2]);
  await slides(page, animated);
  await page.goto(await review(page));
  await expect(page.locator(".sl-map")).toBeHidden();
  await page.getByRole("button", { name: "Show the map" }).click();
  await expect(page.locator(".sl-map")).toBeVisible();
  await next(page).click();
  const views = page.getByRole("group", { name: "What the slide shows" });
  await expect(views.getByRole("button")).toHaveText(["Explanation", "Animation", "Code"]);
  await expect(play(page)).toBeHidden();
  await views.getByRole("button", { name: "Animation" }).click();
  await expect(page.locator(".sl-picture")).toBeVisible();
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await views.getByRole("button", { name: "Code" }).click();
  await expect(change(page)).toBeVisible();
  await tabs(page).getByRole("link", { name: "Engine steps by 3" }).click();
  await expect(views.getByRole("button")).toHaveText(["Explanation", "Code"]);
  await expect(views.getByRole("button", { name: "Explanation" })).toHaveAttribute("aria-pressed", "true");
});

test("a reviewer's browser gets and asks for nothing that is the creator's, and everything has a name", async ({ page }) => {
  const asked: string[] = [], base = await review(page, "ana");
  let got: SlidesView | null = null;
  page.on("request", (r) => asked.push(new URL(r.url()).pathname));
  await slides(page, (v) => { got = structuredClone(v); animated(v); });
  await page.goto(base);
  for (const _ of STOPS) await next(page).click();
  expect(got!.role).toBe("reviewer");
  expect(got!.batches.map((b) => [b.points, b.more])).toEqual(SHORTS.map(() => [null, null]));
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expectNamed(page);
  await tabs(page).getByRole("link", { name: SHORTS[0] }).click();
  await moment(page, 2).click();
  await expectNamed(page);
  await page.waitForLoadState("networkidle");
  expect(asked.filter((p) => /\/(findings|marks|checks|guided|reading|stories|board)(\/|$)/.test(p))).toEqual([]);
  expect(asked.filter((p) => p.endsWith("/callers"))).toHaveLength(1);
  const text = await page.locator("main").innerText();
  expect(text.match(/\b(thread|story|stories|flow|piece)\b|\bslide-|\b[SP]\d+\b/gi) ?? []).toEqual([]);
});

for (const size of DESKTOP)
  test(`the code is wide and high enough to read at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await slides(page, animated);
    await page.goto(`${await review(page)}/b/1`);
    const box = async (at: Locator) => (await at.boundingBox())!;
    expect((await box(code(page))).width).toBeGreaterThan(780);
    expect((await box(code(page))).height).toBeGreaterThan(size.height * 0.2);
    expect((await box(page.locator(".sl-picture"))).height).toBeGreaterThan(200);
  });

test("the words of a picture are large enough to read in a small window, and the code keeps seven lines", async ({ page }) => {
  test.setTimeout(240_000);
  const scenes = readdirSync(SAMPLES).filter((f) => f.endsWith(".json")).map((f) => [f, JSON.parse(readFileSync(SAMPLES + f, "utf8")).scene as Scene] as const);
  let scene: SceneView = LONG_WRITE;
  await slides(page, (v) => { v.batches[0].scene = scene; });
  const base = await review(page);
  for (const [name, view] of [["the densest", densest()], ["the longest", longest()], ["long write", LONG_WRITE], ...scenes.map(([f, s]) => [f, { scene: s, rows: [], key: f, stacks: [], by: "" }] as const)] as const) {
    scene = view as SceneView;
    await page.goto("about:blank");                                              // the same address again would not be loaded again
    await page.goto(`${base}/b/1#solution`);
    await expect(page.locator(".sl-bar")).toHaveCount(scene.scene.now.steps.length);
    const steps = await page.locator(".sl-bar").count(), high = (await page.locator(".sl-picture").boundingBox())!.height;
    for (let n = 1; n <= steps; n++) {
      await moment(page, n).click();
      const least = await page.locator(".sl-picture svg").evaluate((svg: SVGSVGElement) => svg.getScreenCTM()!.a * Math.min(...[...svg.querySelectorAll("text")].map((t) => parseFloat(getComputedStyle(t).fontSize))));
      expect(least, `${name}, moment ${n}`).toBeGreaterThanOrEqual(11);
      expect((await page.locator(".sl-picture").boundingBox())!.height, name).toBe(high);
    }
    expect(high, name).toBeGreaterThanOrEqual(226);
    expect(high, name).toBeLessThanOrEqual(290);
    expect(await linesSeen(page), name).toBeGreaterThanOrEqual(7);
    expect(await fits(page), name).toEqual([]);
    expect(await page.locator(".sl-tell").evaluate((e) => e.scrollHeight - e.clientHeight), name).toBeLessThanOrEqual(0);
    await expect(page.locator(".sl-tell")).toContainText("Suggested by AI. Not confirmed by the creator.");
  }
});

test("an animation doesn't go on by itself when its topic is come back to", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await back(page).click();
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await expect(play(page)).toHaveText("Play");
  await page.waitForTimeout(1500);
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");
});

test("after a click on Start or Next Space plays; pressed with the keyboard they keep the focus", async ({ page }) => {
  await slides(page, animated);
  await page.goto(await review(page));
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await page.keyboard.press("Space");
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await expect(play(page)).toHaveText("Pause");
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await page.keyboard.press("Space");
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await expect(play(page)).toHaveText("Pause");
  await next(page).focus();
  for (const [title] of STOPS.slice(2, 5)) {
    await page.keyboard.press("Enter");
    await expect(topic(page)).toHaveText(title);
    await expect(next(page)).toBeFocused();
  }
});

test("the keys can be switched off, and one that is held counts once", async ({ page }) => {
  await slides(page, animated);
  await page.goto(await review(page));
  await expect(next(page)).toBeVisible();
  await page.keyboard.down("ArrowRight");
  for (let i = 0; i < 4; i++) await page.keyboard.down("ArrowRight");
  await page.keyboard.up("ArrowRight");
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await page.keyboard.down("Space");
  await page.keyboard.down("Space");
  await page.keyboard.up("Space");
  await expect(play(page)).toHaveText("Pause");
  await expect(next(page)).toHaveAttribute("title", /\(→\)$/);
  await page.getByRole("button", { name: /^Review menu/ }).click();
  await page.getByRole("menuitemcheckbox", { name: /Single-key shortcuts/ }).click();
  await expect(next(page)).not.toHaveAttribute("title", /→/);
  await page.locator("h1").click();
  await page.keyboard.press("ArrowRight");
  await page.waitForTimeout(300);
  await expect(topic(page)).toHaveText(STOPS[0][0]);
});

test("a line that a topic speaks of has a quiet mark until something runs", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await expect(marked(page)).toHaveCount(1);
  await expect(lit(page)).toHaveCount(0);
  await expect.poll(() => inView(page, "marked")).toBe(true);
  await moment(page, 2).click();
  await expect(lit(page)).toHaveCount(1);
  await expect(marked(page)).toHaveCount(0);
});

test("the overview fits with six systems and its legend, and tabs that don't fit show that there are more", async ({ page }) => {
  await slides(page, (v) => {
    const four = v.systems;
    v.systems = [...four, ...["storage/engine", "top level"].map((name, i) => ({ ...four[1], name, does: "Keeps what the others hand over, for as long as anybody may still ask for it", batches: [1 + i, 3, 4] }))];
    v.batches.push(...[5, 6, 7].map((n) => ({ ...v.batches[0], n, key: `more-${n}`, short: `One more batch, no. ${n}` })));
  });
  await page.goto(await review(page));
  const map = page.locator(".sl-map"), nav = tabs(page);
  expect(await map.evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(0);
  await expect(map.getByText("Green: you have reviewed it.")).toBeInViewport({ ratio: 1 });
  expect(await page.locator(".sl-list").evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(0);
  expect(await fits(page)).toEqual([]);
  await expect(nav).toHaveAttribute("data-more", "right");
  await page.locator(".sl-list a").last().click();
  await expect(nav).toHaveAttribute("data-more", "left");
  await expect(nav.locator("[aria-current]")).toBeInViewport({ ratio: 1 });
});

test("Start goes on with the first batch that isn't reviewed, and steps back when all are", async ({ page }) => {
  const base = await review(page);
  let done: string[] = [];
  await page.route("**/api/reviews/*/ticks", async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: { ...j, batches: done } });
  });
  let keys: string[] = [];
  await slides(page, (v) => { keys = v.batches.map((b) => b.key); });
  await page.goto(base);
  await expect(next(page)).toHaveAccessibleName("Start with Long writes refused");
  const stands = await next(page).boundingBox();
  done = [keys[0], keys[2]];
  await page.reload();
  await expect(next(page)).toHaveAccessibleName("Continue with Logger level");
  await next(page).click();
  await expect(topic(page)).toHaveText("No log level");
  done = keys;
  await page.goto(base);
  await expect(page.getByRole("heading", { name: "All 4 reviewed" })).toBeVisible();
  await expect(next(page)).toHaveAccessibleName("All 4 reviewed Look again");
  await expect(next(page)).toHaveClass(/quiet/);
  expect(await next(page).boundingBox()).toEqual(stands);
});

test("Next, Back and Play name their keys, and Next says all of where it goes", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await expect(next(page)).toHaveAttribute("title", "Next: the solution, Long writes are refused and counted (→)");
  await expect(next(page)).toHaveAccessibleName("Next: the solution Long writes are refused and counted");
  await expect(back(page)).toHaveAttribute("title", "Back (←)");
  await expect(play(page)).toHaveAttribute("title", "Play the animation (Space)");
});

for (const name of ["light", "dark"] as const)
  test(`what is written on the line that runs is easy to read, and the clicked moment stays blue: ${name}`, async ({ page }) => {
    await slides(page, animated);
    await page.goto(`${await review(page)}/b/1#solution`);
    await theme(page, name);
    await moment(page, 2).click();                                               // the pointer stays on it
    const blue = await moment(page, 1).evaluate((e) => getComputedStyle(e, "::before").backgroundColor);
    expect(await moment(page, 2).evaluate((e) => getComputedStyle(e, "::before").backgroundColor)).toBe(blue);
    const low = await lit(page).evaluate((line) => {
      const rgb = (c: string) => c.match(/[\d.]+/g)!.map(Number);
      const light = (c: string) => { const [r, g, b] = rgb(c).map((x) => (x /= 255) <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const ratio = (a: string, b: string) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
      const under = getComputedStyle(line).backgroundColor, out: string[] = [], probe = document.createElement("span");
      line.append(probe);
      for (const e of [...line.querySelectorAll<HTMLElement>(".was, .no:not(.gone), .sg")]) { const r = ratio(getComputedStyle(e).color, under); if (r < 4.5) out.push(`${e.className} ${r.toFixed(2)}`); }
      for (const k of ["kw", "ty", "num", "str", "cm", "fn", "mc", "pp"]) { probe.className = `hl-${k}`; const r = ratio(getComputedStyle(probe).color, under); if (r < 4.5) out.push(`${k} ${r.toFixed(2)}`); }
      probe.remove();
      return out;
    });
    expect(low).toEqual([]);
  });

test("code this change reaches opens by itself when something was said in it", async ({ page }) => {
  await page.route("**/api/reviews/*/comments", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const res = await route.fetch(), j = await res.json();
    j.push({ id: 9001, review_id: 1, parent_id: null, author: "ana", body: "Is this one checked?", anchor_kind: "line", resolved: false, created_at: "2026-12-28T10:00:00", edited_at: null, ai_meta: null,
      anchor: { path: "//fixture/service/logger.c", line: 13, side: "new", text: "    if (uart_send(lg->uart, msg, len) != 0) {" } });
    await route.fulfill({ response: res, json: j });
  });
  await page.goto(`${await review(page)}/b/1`);
  const reached = change(page).getByRole("button", { name: /^Code this change reaches/ });
  await expect(reached).toHaveAttribute("aria-expanded", "true");
  await expect(reached).toContainText("1 comment");
  await expect(change(page)).toContainText("Is this one checked?");
  await reached.click();
  await expect(reached).toHaveAttribute("aria-expanded", "false");
});

test("writing pauses the animation, and the code stays where it is", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await page.locator('.gd-line[data-new="18"]').click();
  await expect(page.locator(".gd-thread .gd-box textarea")).toBeFocused();
  await expect(play(page)).toHaveText("Play");
  const top = await code(page).evaluate((e) => e.scrollTop);
  await page.locator(".sl-bar").nth(3).evaluate((e) => (e as HTMLElement).click());               // as a screen reader presses it: the focus stays in the box
  await expect(moment(page, 4)).toHaveAttribute("aria-current", "step");
  await page.waitForTimeout(500);
  expect(await code(page).evaluate((e) => e.scrollTop)).toBe(top);
});
