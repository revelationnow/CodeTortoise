/** What the creator reads when the model's service refuses (spec 2026-12-27-issue-then-solution §5): which animations are missing and why, the one button
 * that has them drawn, and why a wish brought nothing. The fake service refuses as the review's design context or a wish tells it (fake_llm.py). */
import { type Browser, expect, type Page } from "@playwright/test";
import type { SlidesView } from "../src/slides/types";
import { login, SCENES, seen } from "./helpers";
import { fits, next, tabs, test, theme } from "./slides.helpers";

test.use({ baseURL: SCENES, viewport: { width: 1280, height: 720 } });
const FOUR = [{ width: 1280, height: 720 }, { width: 1440, height: 900 }, { width: 390, height: 844 }, { width: 390, height: 760 }];
declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.SCENE_SHOTS, SERVICE = "http://127.0.0.1:8797", SECRET = /4711|Words of the service|HTTP|\b40\d\b|\b5\d\d\b/;
const KEY = "The AI's key wasn't accepted: ask whoever runs this server.", LOADED = "The AI was overloaded: try again later.", BUTTON = "Draw what is missing";
const DRAWN = "The missing animations are being drawn. You can go on meanwhile.";

const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
const guided = async (page: Page, base: string) => (await (await page.request.get(api(base))).json()).guided;
/** A review whose service refuses all animations but the first `after`, until `back`. */
async function draft(page: Page, status: number, after: number): Promise<Draft> {
  return drafted(page, (name) => `Away with ${status} after ${after}: ${name}.`, (g) => g.scenes !== "making");
}
/** One whose first animations are being drawn until `back`. */
const held = (page: Page) => drafted(page, (name) => `Hold the animations of ${name}.`, (g) => g.scenes === "making");
interface Draft { base: string; back: () => Promise<unknown> }
let count = 0;
const names: string[] = [];
test.afterEach(async ({ request }) => {                    // whatever became of the test, nothing waits for the service any longer
  for (const name of names.splice(0)) await request.post(`${SERVICE}/back`, { data: { name } });
});
async function drafted(page: Page, says: (name: string) => string, until: (g: { scenes: string }) => boolean): Promise<Draft> {
  await login(page);
  const name = `n${Date.now()}w${test.info().workerIndex}n${count++}`;
  names.push(name);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: `Say one thing to fix and one to know. ${says(name)}` } });
  const base = `/r/${(await res.json()).id}`;
  await expect.poll(async () => { const g = await guided(page, base); return g.state === "ready" && g.read && until(g); }, { timeout: 90_000 }).toBe(true);
  return { base, back: () => page.request.post(`${SERVICE}/back`, { data: { name } }) };
}
async function reviewer(browser: Browser, viewport = { width: 1280, height: 720 }): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: SCENES, viewport })).newPage();
  await login(page, "ana");
  return page;
}
const missing = (page: Page) => page.locator(".sl-missing"), draw = (page: Page) => missing(page).getByRole("button", { name: BUTTON });
const own = (page: Page) => page.locator(".sl-own:visible"), line = (page: Page) => own(page).locator("p[role=status]");
const share = (page: Page) => page.getByRole("button", { name: "Share with reviewers" });
const spot = async (page: Page) => { const b = (await share(page).boundingBox())!; return [Math.round(b.x), Math.round(b.y)]; };

test("the creator reads which animations are missing and why, and has only those drawn", async ({ page, browser }) => {
  const { base, back } = await draft(page, 503, 1), ana = await reviewer(browser);
  const was: SlidesView = await (await page.request.get(api(base, "/slides"))).json();
  expect(was.batches[0].scene).not.toBeNull();             // the first was drawn before
  await page.goto(base);
  await expect(missing(page).getByRole("status")).toHaveText(new RegExp(`^\\d animations are missing\\. ${LOADED.replaceAll(".", "\\.")}$`));
  expect(JSON.stringify(await guided(page, base))).not.toMatch(SECRET);
  const at = await spot(page);
  await draw(page).click();                                // it is still away
  await expect(missing(page)).toHaveText(DRAWN);
  expect(await spot(page)).toEqual(at);
  expect((await page.request.post(api(base, "/missing-scenes"))).status()).toBe(409);
  await expect(draw(page)).toBeVisible({ timeout: 40_000 });
  expect(await spot(page)).toEqual(at);
  await back();
  await seen(page);
  await draw(page).click();
  await expect(missing(page)).toHaveText("", { timeout: 40_000 });                           // the others were declined, and one point has its own
  expect(await spot(page)).toEqual(at);
  await expect(page.locator(".gd-state.offer")).toContainText("The animations are ready.");
  const now: SlidesView = await (await page.request.get(api(base, "/slides"))).json();
  expect(now.batches[0].scene).toEqual(was.batches[0].scene);
  expect(now.batches[0].points!.some((p) => p.scene)).toBe(true);
  expect((await guided(page, base)).missing).toBeNull();
  await page.reload();
  await expect(share(page)).toBeVisible();
  await expect(missing(page)).toHaveCount(0);

  expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  expect(await guided(ana, base)).not.toHaveProperty("missing");
  expect((await ana.request.post(api(base, "/missing-scenes"))).status()).toBe(403);
});

test("a slide whose animation is missing says so, and has the same button", async ({ page, browser }) => {
  const { base, back } = await draft(page, 401, 0), ana = await reviewer(browser);
  expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  await ana.goto(`${base}/b/1`);
  await expect(tabs(ana)).toBeVisible();
  await expect(ana.locator("main")).not.toContainText(/missing|key wasn't/);
  await page.goto(`${base}/b/1?side=reviewers`);
  await expect(line(page)).toHaveText(`This animation is missing. ${KEY}`);
  await back();
  await seen(page);
  await own(page).getByRole("button", { name: BUTTON }).click();
  await expect(line(page)).toHaveText("This animation is being drawn. You can go on meanwhile.");
  await expect(line(page)).toHaveText("The animation is ready.", { timeout: 40_000 });
  await seen(page);
  await own(page).getByRole("button", { name: "Update" }).click();
  await expect(page.locator(".sl-picture")).toBeVisible();
});

test("no button where none can be drawn", async ({ page }) => {
  const { base } = await draft(page, 401, 0), used = "This run of the review has used its AI calls for animations.";
  await page.route(new RegExp(`${api(base)}$`), async (r) => {
    const res = await r.fetch(), j = await res.json();
    await r.fulfill({ response: res, json: { ...j, guided: { ...j.guided, missing: { ...j.guided.missing, why: used, can: false } } } });
  });
  await page.goto(base);
  await expect(missing(page)).toContainText(used);
  await expect(draw(page)).toHaveCount(0);
  await page.goto(`${base}/b/2?side=reviewers`);
  await expect(line(page)).toHaveText(`This animation is missing. ${used}`);
  await expect(own(page).getByRole("button")).toHaveCount(0);
});

const UNREACHED = "The server can’t be reached. Nothing was lost; try again.";
const looks = (page: Page) => page.evaluate(() => { window.dispatchEvent(new Event("focus")); });
const only = (base: string) => new RegExp(`${api(base)}$`);
test("a press while the server is away says so beside the button, and the page stays", async ({ page }) => {
  const { base } = await draft(page, 503, 1);
  await page.goto(base);
  await expect(draw(page)).toBeVisible();
  const at = await spot(page);
  await page.route(/missing-scenes$/, (r) => r.abort());
  await page.route(only(base), (r) => r.abort());
  await draw(page).click();
  await expect(missing(page).getByRole("status")).toHaveText(UNREACHED);
  await expect(tabs(page)).toBeVisible();
  expect(await spot(page)).toEqual(at);
  await page.waitForTimeout(300);
  await expect(missing(page).getByRole("status")).toHaveText(UNREACHED);           // while nothing else is known
  await page.unroute(only(base));
  await looks(page);                                       // they come back to the window, and the server answers
  await expect(missing(page).getByRole("status")).toContainText(LOADED);
  await expect(draw(page)).toBeEnabled();
  expect(await spot(page)).toEqual(at);
  await page.goto(`${base}/b/2?side=reviewers`);
  await expect(line(page)).toContainText("This animation is missing.");
  await page.route(only(base), (r) => r.abort());
  await own(page).getByRole("button", { name: BUTTON }).click();
  await expect(line(page)).toHaveText(UNREACHED);
  await expect(tabs(page)).toBeVisible();
  await expect(own(page).getByRole("button", { name: BUTTON })).toBeEnabled();
  await looks(page);                                       // it is still away
  await page.waitForTimeout(300);
  await expect(line(page)).toHaveText(UNREACHED);
  await page.unroute(only(base));
  await looks(page);
  await expect(line(page)).toHaveText(`This animation is missing. ${LOADED}`);
  await expect(own(page).getByRole("button", { name: BUTTON })).toBeEnabled();
});

test("when only the look after the press fails, the animations are being drawn and the page says so", async ({ page }) => {
  const { base, back } = await draft(page, 503, 1);
  await back();
  await page.goto(base);
  await expect(draw(page)).toBeVisible();
  await seen(page);
  let failed = 0;
  await page.route(only(base), (r) => (failed++ < 1 ? r.abort() : r.fallback()));
  await draw(page).click();
  await expect(missing(page)).toHaveText(DRAWN);
  expect(failed).toBeGreaterThan(0);
  await expect(tabs(page)).toBeVisible();
  await expect(missing(page)).toHaveText("", { timeout: 40_000 });                           // and is asked again
});

const WAIT = "The animations are being drawn. Wait until that is done.";
for (const where of ["the overview", "a slide"])
  test(`a refusal goes when it isn't true any more: ${where}`, async ({ page }) => {
    const { base } = await draft(page, 503, 1), slide = where === "a slide", says = () => (slide ? line(page) : missing(page).getByRole("status"));
    await page.goto(slide ? `${base}/b/2?side=reviewers` : base);
    await page.route(/missing-scenes$/, async (r) => {     // another window was first
      await page.request.post(api(base, "/missing-scenes"));
      await r.fulfill({ status: 409, json: { detail: WAIT } });
    });
    await (slide ? own(page).getByRole("button", { name: BUTTON }) : draw(page)).click();
    await expect(says()).toHaveText(WAIT);
    await expect(says()).toContainText(LOADED, { timeout: 40_000 });                        // the service is still away
    await expect(says()).not.toContainText(WAIT);
  });

test("one that the model declines when it is asked again says so", async ({ page }) => {
  const { base, back } = await draft(page, 503, 1);
  await back();
  await page.goto(`${base}/b/2?side=reviewers`);
  await own(page).getByRole("button", { name: BUTTON }).click();
  await expect(line(page)).toHaveText("The AI found nothing here that an animation would show.", { timeout: 40_000 });
  await expect(own(page).getByRole("button")).toHaveCount(0);
});

test("after sharing, the creator still reads on the overview that animations are missing, and no reviewer does", async ({ page, browser }) => {
  const { base } = await draft(page, 503, 1), ana = await reviewer(browser);
  await page.goto(base);
  await share(page).click();
  await page.getByRole("button", { name: "Share anyway" }).click();
  await expect(page).toHaveURL(/side=reviewers/);
  await expect(missing(page).getByRole("status")).toContainText(`missing. ${LOADED}`);
  await expect(draw(page)).toBeInViewport({ ratio: 1 });
  expect(await fits(page)).toEqual([]);
  await ana.goto(base);
  await expect(tabs(ana)).toBeVisible();
  await expect(missing(ana)).toHaveCount(0);
});

/** All that the animation's place says from now on, whenever it is on the page. */
async function hears(page: Page): Promise<() => Promise<string[]>> {
  await page.addInitScript(() => {
    const all: string[] = ((window as any).said = []);
    const look = () => { for (const e of document.querySelectorAll<HTMLElement>(".sl-none, .sl-own")) { const t = e.textContent!; if (all.at(-1) !== t) all.push(t); } requestAnimationFrame(look); };
    requestAnimationFrame(look);
  });
  return () => page.evaluate(() => (window as any).said);
}
/** Where all stands that can be pressed on the slide, but for what the animation's own line offers. The tabs above it make room for any offer. */
const places = (page: Page) => page.evaluate(() => Object.fromEntries([...document.querySelectorAll<HTMLElement>(".sl-slide :is(a, button)")]
  .filter((e) => e.checkVisibility() && !e.closest(".sl-own, .sl-change")).map((e) => { const b = e.getBoundingClientRect(); return [(e.getAttribute("aria-label") ?? e.textContent!).replace(/, a new one is ready$/, ""), [b.x, b.y, b.width, b.height].map(Math.round).join()]; })));

for (const size of [FOUR[0], FOUR[3]]) {
  const phone = size.width < 800, to = (page: Page, name: string) => page.locator(".sl-parts").getByRole("button", { name }).click();
  test(`while the first animations are drawn, no slide of the creator's says that there is none, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const { base, back } = await held(page), said = await hears(page);
    await page.goto(base);
    await expect(missing(page)).toHaveText("The animations are being drawn. You can go on meanwhile.");
    await page.goto(`${base}/b/1?side=reviewers`);
    if (phone) await to(page, "Animation");
    await expect(line(page)).toHaveText("This animation is being drawn. You can go on meanwhile.");
    await expect(own(page).getByRole("button")).toHaveCount(0);
    if (!phone) await expect(page.getByRole("button", { name: "More for this text" }).first()).toBeVisible();        // the server has told all
    const was = await places(page);
    await back();
    await expect(line(page)).toHaveText("The animation is ready.", { timeout: 40_000 });
    expect(await places(page)).toEqual(was);
    expect(await said()).not.toContain("No animation");
  });

  test(`a point whose animation is on its way offers none, and one that is declined takes nothing away, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const { base, back } = await held(page);
    await page.goto(`${base}/b/1?side=points`);
    if (phone) await to(page, "Animation");
    await expect(line(page)).toHaveText("This animation is being drawn. You can go on meanwhile.");               // the first is the one to fix
    await expect(page.getByRole("button", { name: "Animate this point" })).toHaveCount(0);
    await page.goto(`${base}/b/2?side=reviewers`);
    if (phone) await to(page, "Animation");
    await expect(line(page)).toHaveText("This animation is being drawn. You can go on meanwhile.");
    if (!phone) await expect(page.getByRole("button", { name: "More for this text" }).first()).toBeVisible();        // the server has told all
    const was = await places(page);
    await back();
    await expect(line(page)).toHaveText("No animation", { timeout: 40_000 });                // there is nothing to show
    expect(await places(page)).toEqual(was);
  });

  test(`a reviewer reads of no animation that is still to come that there is none, at ${size.width}`, async ({ page, browser }) => {
    const { base, back } = await held(page), ana = await reviewer(browser, size), said = await hears(ana);
    expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
    await ana.goto(`${base}/b/1`);
    await expect(next(ana)).toBeVisible();
    await expect(ana.locator("main")).not.toContainText(/No animation|missing/);
    const was = await places(ana);
    await back();
    await expect(ana.getByText("The animations are ready.")).toBeVisible({ timeout: 40_000 });
    expect(await places(ana)).toEqual(was);
    expect((await said()).join()).not.toContain("No animation");
    await ana.goto(`${base}/b/2`);
    if (!phone) await expect(ana.locator(".sl-none")).toHaveText("No animation");             // now that is known
  });
}

for (const size of FOUR)
  test(`a slide during the first drawing, and the overview after sharing, at ${size.width}x${size.height}, in both themes`, async ({ page, browser }) => {
    test.setTimeout(120_000);
    await page.setViewportSize(size);
    const phone = size.width < 800, { base, back } = await held(page), ana = await reviewer(browser, size);
    const both = async (page: Page, name: string) => {
      for (const mode of ["light", "dark"] as const) {
        await theme(page, mode);
        expect(await fits(page), `${name} ${mode}`).toEqual([]);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-${name}-${mode}.png` });
      }
    };
    expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
    await page.goto(`${base}?side=reviewers`);
    await expect(missing(page)).toBeInViewport({ ratio: 1 });
    await both(page, "first-overview-creator");
    await page.goto(`${base}/b/1?side=reviewers`);
    if (phone) await page.locator(".sl-parts").getByRole("button", { name: "Animation" }).click();
    await expect(line(page)).toBeInViewport({ ratio: 1 });
    await both(page, "first-slide-creator");
    await ana.goto(`${base}/b/1`);
    await expect(next(ana)).toBeVisible();
    await both(ana, "first-slide-reviewer");
    await back();
  });

const REFUSED = { 401: KEY, 402: "The AI account has no credit left: ask whoever runs this server.", 404: "The AI's service didn't know the model: ask whoever runs this server.",
  429: "The AI got too many requests: try again later.", 529: LOADED };
test("a wish that the service refuses says what happened, and takes none of the creator's calls", async ({ page }) => {
  test.setTimeout(120_000);
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "" } }), base = `/r/${(await res.json()).id}`;
  await expect.poll(async () => (await guided(page, base)).scenes, { timeout: 90_000 }).toBe("ready");
  const scenes = async () => (await page.request.get(api(base, "/scenes"))).json(), { left } = await scenes();
  for (const [status, why] of Object.entries(REFUSED)) {
    await page.goto(`${base}/b/1?side=reviewers`);
    await own(page).getByRole("button", { name: "More for this animation" }).click();
    await own(page).getByRole("menuitem", { name: "Change something" }).click();
    await own(page).getByRole("textbox").fill(`refused with ${status}`);
    await own(page).getByRole("button", { name: "Draw it again" }).click();
    await expect(line(page)).toHaveText(`${why} This one stays.`, { timeout: 20_000 });
  }
  const card = page.locator(".sl-topic.open");
  for (const [status, why] of Object.entries(REFUSED).slice(0, 2)) {
    await card.getByRole("button", { name: "More for this text" }).click();
    await card.getByRole("menuitem", { name: "Write it again…" }).click();
    await card.getByRole("textbox").fill(`refused with ${status}`);
    await card.getByRole("button", { name: "Write it again" }).click();
    await expect(card.locator(".sl-anew p[role=status]")).toHaveText(why, { timeout: 20_000 });
    await seen(page);
  }
  const now = await scenes();
  expect(now.left).toBe(left);
  expect(JSON.stringify(now)).not.toMatch(/4711|Words of the service/);
});

for (const size of FOUR)
  test(`all of it is to be seen at ${size.width}x${size.height}, in both themes`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize(size);
    const { base } = await draft(page, 402, 1), phone = size.width < 800;
    const both = async (name: string) => {
      for (const mode of ["light", "dark"] as const) {
        await theme(page, mode);
        expect(await fits(page), `${name} ${mode}`).toEqual([]);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-${name}-${mode}.png` });
      }
    };
    await page.goto(base);
    await expect(draw(page)).toBeInViewport({ ratio: 1 });
    await expect(share(page)).toBeInViewport({ ratio: 1 });
    await expect(missing(page).getByRole("status")).toBeInViewport({ ratio: 1 });
    await both("overview");
    await page.goto(`${base}/b/2?side=reviewers`);
    if (phone) await page.locator(".sl-parts").getByRole("button", { name: "Animation" }).click();
    await expect(own(page).getByRole("button", { name: BUTTON })).toBeInViewport({ ratio: 1 });
    await expect(line(page)).toHaveText(`This animation is missing. ${REFUSED[402]}`);
    await both("slide");
    await expect(own(page).locator(".sl-cut")).toHaveCount(0);                             // all of it is to be read
    const at = (await next(page).boundingBox())!;
    await page.route(/missing-scenes$/, (r) => r.fulfill({ status: 409, json: { detail: "The animations are being drawn. Wait until that is done." } }));
    await own(page).getByRole("button", { name: BUTTON }).click();
    await expect(line(page)).toHaveText("The animations are being drawn. Wait until that is done.");
    expect((await next(page).boundingBox())!).toEqual(at);
    await page.goto(`${base}/b/1?side=reviewers`);
    await next(page).click();
    if (phone) await page.locator(".sl-parts").getByRole("button", { name: "Animation" }).click();
    await seen(page);
    await own(page).getByRole("button", { name: "More for this animation" }).click();
    await own(page).getByRole("menuitem", { name: "Change something" }).click();
    await own(page).getByRole("textbox").fill("refused with 402");
    await own(page).getByRole("button", { name: "Draw it again" }).click();
    await expect(line(page)).toContainText(REFUSED[402], { timeout: 20_000 });
    await both("refused");
  });
