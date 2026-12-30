/** What a person is about to press never moves by itself (spec 2026-12-27-issue-then-solution §3): not when something new is offered or told of
 * above the slides, and not when it is known whether there is an AI. */
import { type Browser, expect, type Page } from "@playwright/test";
import type { Scenes, SlidesView } from "../src/slides/types";
import { GUIDED, login } from "./helpers";
import { fits, review, SHORTS, SLIDES, tabs, test, theme } from "./slides.helpers";
import { LONG_WRITE } from "./slides.scenes";

const FOUR = [{ width: 1280, height: 720 }, { width: 1440, height: 900 }, { width: 390, height: 844 }, { width: 390, height: 760 }];
test.use({ baseURL: GUIDED, viewport: FOUR[0] });
declare const process: { env: Record<string, string | undefined> };
test.afterEach(({ page }) => page.unrouteAll({ behavior: "ignoreErrors" }));      // the stream may have asked for the slides once more
const SHOTS = process.env.SCENE_SHOTS;

type Rect = [number, number, number, number];
/** Where all stands that can be pressed in `where`, but for what is offered; the tabs with what they say, too. */
const places = (page: Page, where: string) => page.evaluate((where) => Object.fromEntries([...document.querySelectorAll<HTMLElement>(where)]
  .filter((e) => e.checkVisibility() && !e.closest(".gd-state")).map((e, i, all) => { const b = e.getBoundingClientRect(), says = (x: HTMLElement) => x.getAttribute("aria-label") ?? x.innerText.replace(/\s+/g, " "); return [`${says(e)} ${all.slice(0, i).filter((x) => says(x) === says(e)).length}`, [b.x, b.y, b.width, b.height].map(Math.round) as Rect]; })), where);
/** Every place that each of them has from now on, in any frame that is drawn: more than one is a move. */
async function moves(page: Page, where: string): Promise<() => Promise<string[]>> {
  await page.evaluate((where) => {
    const seen: Record<string, Set<string>> = {}, w = window as any;
    w.moved = () => Object.entries(seen).filter(([, all]) => all.size > 1).map(([what, all]) => `${what}: ${[...all].join(" then ")}`);
    const look = () => {
      const all = [...document.querySelectorAll<HTMLElement>(where)].filter((e) => e.checkVisibility() && !e.closest(".gd-state")), says = (e: HTMLElement) => e.getAttribute("aria-label") ?? e.innerText.replace(/\s+/g, " ");
      all.forEach((e, i) => { const b = e.getBoundingClientRect(); (seen[`${says(e)} ${all.slice(0, i).filter((x) => says(x) === says(e)).length}`] ??= new Set()).add([b.x, b.y, b.width, b.height].map(Math.round).join()); });
      w.frame = requestAnimationFrame(look);
    };
    cancelAnimationFrame(w.frame);
    look();
  }, where);
  return () => page.evaluate(() => (window as any).moved());
}
const HEADER = ".topbar :is(a, button, summary), .sl-tabs :is(a, button)", state = (page: Page) => page.locator(".gd-state");
const meet = (a: Rect, b: Rect) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];

/** Names as long as six of them fit at 1280 where nothing is offered. */
const SIX = ["Long writes", "Logger level", "UART struct", "Engine steps", "Write retry", "Error counts"];
const six = (v: SlidesView) => {
  for (const n of [5, 6]) { const s = structuredClone(v.batches[n - 4]); v.batches.push({ ...s, n, key: `${s.key.slice(0, -2)}0${n}`, points: s.points?.map((p) => ({ ...p, key: `${p.key.slice(0, -2)}0${n}` })) ?? null } as typeof s); }
  v.batches.forEach((b, i) => { b.short = SIX[i]; });
};
type Kind = "nothing" | "animations" | "changed" | "text" | "explanation" | "waits" | "making" | "failed";
const SAYS: Record<Exclude<Kind, "nothing">, string> = { animations: "The animations are ready.", changed: "The animations have changed.", text: " has changed.", explanation: "A new explanation is ready.",
  waits: "Your new animation for ", making: "A new explanation is being written.", failed: "A new explanation couldn't be written" };

/** Serves the review as it is while `now()` is what the page has to tell. */
async function tells(page: Page, many: boolean, now: () => Kind) {
  await page.route(SLIDES, async (route) => {
    const { "if-none-match": _, ...headers } = route.request().headers(), res = await route.fetch({ headers }), v: SlidesView = await res.json(), kind = now();
    if (many) six(v);
    if (kind === "changed" || was === "changed") v.batches[3].scene = structuredClone(LONG_WRITE);
    if (kind === "changed") v.batches[3].scene!.scene.now.steps[0].text = "Told in other words.";
    if (kind === "animations") v.batches[3].scene = LONG_WRITE;
    if (kind === "text") Object.assign(v.batches[1].solution!, { title: "Told in other words", tag: "another" });
    if (kind === "explanation") v.batches[1].title = "Told in other words";
    await route.fulfill({ response: res, json: v });
  });
  let was: Kind = "nothing";
  await page.route(/\/api\/reviews\/\d+$/, async (route) => {
    const res = await route.fetch(), j = await res.json(), kind = now();
    if (kind === "making") j.guided.state = "making";
    if (kind === "failed") Object.assign(j.guided, { state: "failed", kept: true, why: j.viewer.is_owner ? "The AI got too many requests: try again later." : "" });
    await route.fulfill({ response: res, json: j });
  });
  await page.route(/\/scenes$/, async (route) => {
    const res = await route.fetch(), j: Scenes = await res.json();
    if (now() === "waits") {
      const v: SlidesView = await (await page.request.get(route.request().url().replace(/scenes$/, "slides"))).json();
      j.scenes.push({ slide: v.batches[2].key, point: "", key: "k", state: "", by: "", wish: "", undo: false, tag: "t", step: "", drawing: false, ready: "r", asked: "", why: "", short: "" });
    }
    await route.fulfill({ response: res, json: j });
  });
  return (kind: Kind) => { was = kind; };
}
const looks = (page: Page) => page.evaluate(() => { window.dispatchEvent(new Event("focus")); });
async function guest(browser: Browser, viewport: { width: number; height: number }, base: string): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: GUIDED, viewport })).newPage();
  await login(page, "guest");
  expect((await page.request.get(`/api${base.replace("/r/", "/reviews/")}`)).ok()).toBe(true);
  return page;
}

for (const size of FOUR) for (const many of [false, true])
  test(`no button or tab moves when something new is offered, changes or goes, at ${size.width}x${size.height}, with ${many ? "six" : "four"} batches`, async ({ page: mine, browser }) => {
    test.setTimeout(240_000);
    await mine.setViewportSize(size);
    const base = await review(mine), theirs = await guest(browser, size, base), names = many ? SIX : SHORTS, desktop = size.width > 820;
    for (const [who, page, at] of [["creator", mine, `${base}?side=points`], ["creator", mine, `${base}/b/1?side=reviewers`], ["reviewer", theirs, base], ["reviewer", theirs, `${base}/b/2`]] as const) {
      let kind: Kind = "nothing";
      await page.unrouteAll({ behavior: "ignoreErrors" });
      const opened = await tells(page, many, () => kind);
      for (const first of ["nothing", "changed"] as const) {            // the page opens without an animation, or with one
        const name = `${who} ${at.replace(base, "")} from ${first}`;
        kind = "nothing"; opened(first);
        await page.goto("about:blank");
        await page.goto(at);
        await expect(tabs(page)).toBeVisible();
        await expect(page.getByRole("button", { name: "Review menu" })).toBeVisible();
        await expect(state(page)).toHaveText("");
        const was = await places(page, HEADER);
        if (desktop) await expect(tabs(page), "all names fit without an offer").not.toHaveClass(/many/);
        const moved = await moves(page, HEADER);
        const kinds: Kind[] = first === "changed" ? ["changed"] : ["animations", "text", "explanation", ...(who === "creator" ? ["waits" as const] : []), "making", "failed"];
        for (kind of kinds) {
          await looks(page);
          await expect(state(page).getByRole("status"), `${name}: ${kind}`).toContainText(SAYS[kind as keyof typeof SAYS]);
          expect(await places(page, HEADER), `${name}: ${kind}`).toEqual(was);
          if (desktop) for (const n of names) await expect(tabs(page).getByText(n)).toBeVisible();
          expect(await fits(page), `${name}: ${kind}`).toEqual([]);
          const offers = await state(page).locator("a, button").evaluateAll((all) => all.filter((e) => e.checkVisibility()).map((e) => { const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height] as [number, number, number, number]; }));
          expect(offers.length, `${name}: ${kind}`).toBe((kind === "making" || kind === "failed" && who === "reviewer" ? 0 : 1) + (!desktop && (kind === "making" || kind === "failed") ? 1 : 0));
          for (const o of offers) {
            expect(o[2] > 0 && o[0] >= 0 && o[0] + o[2] <= size.width, `${name}: ${kind} is in the window`).toBe(true);
            for (const [what, b] of Object.entries(was)) expect(meet(o, b), `${name}: ${kind} on ${what}`).toBe(false);
          }
          if (SHOTS && many && (kind === "explanation" || kind === "waits" || kind === "failed")) for (const mode of ["light", "dark"] as const) {
            await theme(page, mode);
            await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-header-${who}${at.includes("/b/") ? "-slide" : ""}-${kind}-${mode}.png` });
          }
        }
        kind = "nothing";
        await looks(page);
        await expect(state(page)).toHaveText("");
        expect(await places(page, HEADER), `${name}: gone`).toEqual(was);
        expect(await moved(), name).toEqual([]);
        if (SHOTS && many && first === "nothing") for (const mode of ["light", "dark"] as const) {
          await theme(page, mode);
          await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-header-${who}${at.includes("/b/") ? "-slide" : ""}-nothing-${mode}.png` });
        }
      }
    }
    await theirs.context().close();
  });

for (const size of FOUR)
  test(`no button of a card moves or comes in when it is known whether there is an AI and what can be done with the text, at ${size.width}x${size.height}`, async ({ page: mine, browser }) => {
    test.setTimeout(120_000);
    await mine.setViewportSize(size);
    const base = await review(mine), theirs = await guest(browser, size, base);
    for (const [who, page, at, card] of [["creator", mine, `${base}/b/1?side=points`, ".sl-card"], ["creator-text", mine, `${base}/b/1?side=reviewers`, ".sl-topic.open .sl-told"], ["reviewer", theirs, `${base}/b/1`, ".sl-topic.open .sl-told"]] as const) {
      let go = () => { /* set below */ };
      const wait = new Promise<void>((done) => { go = done; });
      await page.route(/\/api\/reviews\/\d+\/(ai|scenes)$/, async (r) => { await wait; await r.fallback(); });
      await page.goto(at);
      const buttons = `${card} :is(button, a)`, ask = page.locator(card).getByRole("button", { name: "Ask AI" });
      await expect(page.locator(buttons).first()).toBeVisible();
      const was = await places(page, buttons), moved = await moves(page, buttons), answered = page.waitForResponse(/\/api\/reviews\/\d+\/ai$/);
      go();
      await answered;
      await expect(ask).toBeVisible();
      if (who === "creator-text") await expect(page.locator(card).getByRole("button", { name: "More for this text" })).toBeEnabled();
      const { "Ask AI 0": its, ...now } = await places(page, buttons), { "Ask AI 0": before = its, ...others } = was;
      expect(now, who).toEqual(others);
      expect(before, who).toEqual(its);
      expect(await moved(), who).toEqual([]);
      if (SHOTS) for (const mode of ["light", "dark"] as const) {
        await theme(page, mode);
        await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-card-${who}-${mode}.png` });
      }
      await page.unrouteAll({ behavior: "ignoreErrors" });
    }
    await theirs.context().close();
  });

test("in a review whose AI is gone, the buttons of a card stand together, from the start", async ({ page }) => {
  const base = await review(page);
  let go = () => { /* set below */ };
  const wait = new Promise<void>((done) => { go = done; });
  await page.route(/\/api\/reviews\/\d+$/, async (r) => { const res = await r.fetch(), j = await res.json(); await r.fulfill({ response: res, json: { ...j, workspace: { ...j.workspace, answers: false } } }); });
  await page.route(/\/api\/reviews\/\d+\/ai$/, async (r) => { await wait; const res = await r.fetch(), j = await res.json(); await r.fulfill({ response: res, json: { ...j, llm: false } }); });
  await page.goto(`${base}/b/1?side=points`);
  const buttons = ".sl-card footer button";
  await expect(page.locator(buttons).first()).toBeVisible();
  const was = await places(page, buttons), answered = page.waitForResponse(/\/api\/reviews\/\d+\/ai$/);
  go();
  await answered;
  await page.waitForTimeout(300);
  expect(await places(page, buttons)).toEqual(was);
  await expect(page.getByRole("button", { name: "Ask AI" })).toHaveCount(0);
  const all = Object.values(was);
  for (let i = 1; i < all.length; i++) expect(all[i][0] - all[i - 1][0] - all[i - 1][2]).toBeLessThanOrEqual(9);
});

for (const size of FOUR.slice(2))
  test(`on a phone the bar says in short what became of a new explanation, and a tap tells the whole, at ${size.width}x${size.height}`, async ({ page: mine, browser }) => {
    await mine.setViewportSize(size);
    const base = await review(mine), theirs = await guest(browser, size, base);
    let kind: Kind = "nothing";
    // One stand-in for as long as a page is used. Where they are taken away while two requests are with them, the one that is answered first makes
    // Playwright send the other to the server, and its answer from here comes second: "Route is already handled!"
    for (const page of [mine, theirs]) await tells(page, false, () => kind);
    for (const [who, page] of [["creator", mine], ["reviewer", theirs]] as const) for (const at of [base, `${base}/b/1`]) {
      await page.goto("about:blank");
      await page.goto(at);
      await expect(tabs(page)).toBeVisible();
      await expect(state(page)).toHaveText("");
      const was = await places(page, HEADER);
      for (const [now, short, full] of [["making", "Being written", "A new explanation is being written. This one stays until you open the new one."],
        ["failed", "Not written", `A new explanation couldn't be written${who === "creator" ? ": The AI got too many requests: try again later." : "."} This is the one from before.`]] as const) {
        kind = now;
        await looks(page);
        const words = state(page).getByRole("button", { name: short, exact: true }), told = state(page).getByRole("note");
        await expect(words).toBeInViewport({ ratio: 1 });
        expect(await words.evaluate((e) => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight), "its words are whole").toBe(true);
        await expect(state(page).getByRole("status")).toHaveText(full);                       // what a screen reader hears
        await expect(told).toHaveCount(0);
        const shot = async (name: string) => { if (SHOTS) for (const mode of ["light", "dark"] as const) { await theme(page, mode); await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-bar-${who}${at.includes("/b/") ? "-slide" : ""}-${now}-${name}-${mode}.png` }); } };
        await shot("closed");
        await words.click();
        await expect(told).toHaveText(full);
        await expect(told).toBeInViewport({ ratio: 1 });
        await expect(words).toHaveAttribute("aria-expanded", "true");
        expect(await told.evaluate((e) => { const b = e.getBoundingClientRect(); return e.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2)); }), "nothing covers it").toBe(true);
        expect(await places(page, HEADER)).toEqual(was);
        expect(await fits(page)).toEqual([]);
        await shot("tapped");
        await words.click();
        await expect(told).toHaveCount(0);
        await words.click();
        await page.keyboard.press("Escape");
        await expect(told).toHaveCount(0);
        await words.click();
        await page.locator("h1").first().click();
        await expect(told).toHaveCount(0);
      }
      kind = "nothing";
      await looks(page);
      await expect(state(page)).toHaveText("");
    }
    for (const page of [mine, theirs]) await page.unrouteAll({ behavior: "ignoreErrors" });
    await theirs.context().close();
  });

const LONG_NAME = "a.person.with.a.very.long.user.name";
for (const width of [601, 610, 640, 720]) for (const who of ["reviewer", "creator"])
  test(`with a long user name an offer to a ${who} covers no link, at ${width} pixels`, async ({ page: demo, browser }) => {
    const size = { width, height: 800 }, base = await review(demo);
    const page = await (await browser.newContext({ baseURL: GUIDED, viewport: size })).newPage();
    await login(page, who === "creator" ? "demo" : LONG_NAME);
    if (who === "creator") await page.route("**/api/me", async (route) => { const res = await route.fetch(), j = await res.json(); await route.fulfill({ response: res, json: { ...j, logins: [{ ...j.logins[0], user: LONG_NAME }] } }); });
    let kind: Kind = "nothing";
    await tells(page, true, () => kind);
    await page.goto(`${base}/b/1`);
    await expect(tabs(page)).toBeVisible();
    await expect(page.getByRole("button", { name: "Log out" })).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "Dark theme" })).toBeInViewport({ ratio: 1 });
    const was = await places(page, HEADER);
    for (kind of ["animations", "explanation", "making", "failed"] as Kind[]) {
      await looks(page);
      await expect(state(page).getByRole("status")).toContainText(SAYS[kind as keyof typeof SAYS]);
      expect(await places(page, HEADER), kind).toEqual(was);
      const offers = await state(page).locator("a, button").evaluateAll((all) => all.filter((e) => e.checkVisibility()).map((e) => { const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height] as Rect; }));
      expect(offers.length, kind).toBe(kind === "failed" && who === "creator" ? 2 : 1);
      for (const [what, b] of Object.entries(was)) {
        for (const o of offers) expect(meet(o, b), `${kind} on ${what}`).toBe(false);
        expect(b[0] >= 0 && b[0] + b[2] <= width || !what.startsWith("Log out"), what).toBe(true);
      }
      expect(await fits(page), kind).toEqual([]);
      if (SHOTS && width === 610) for (const mode of ["light", "dark"] as const) { await theme(page, mode); await page.screenshot({ path: `${SHOTS}/610x800-long-name-${who}-${kind}-${mode}.png` }); }
    }
    await page.locator(".account summary").click();                       // whose whole name is in its menu
    await expect(page.locator(".account ul")).toContainText(LONG_NAME);
    await expect(page.locator(".account ul")).toBeInViewport({ ratio: 1 });
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await page.context().close();
  });
