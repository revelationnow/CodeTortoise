/** Two windows on one review (spec 2026-12-27-issue-then-solution §3 and §5): what somebody does in one stands in the other within seconds, nobody replaces what
 * they haven't seen, no draft is lost, and no press is swallowed. */
import { type Browser, expect, type Page } from "@playwright/test";
import type { Point, SlidesView } from "../src/slides/types";
import { login, SCENES, seen } from "./helpers";
import { fits, test, theme } from "./slides.helpers";

test.use({ baseURL: SCENES });
const DESK = { width: 1440, height: 900 }, PHONE = { width: 390, height: 844 }, SERVICE = "http://127.0.0.1:8797", SOON = { timeout: 6000 };
declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.WINDOW_SHOTS;
const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
const settled = (page: Page, base: string) => expect.poll(async () => { const g = (await (await page.request.get(api(base))).json()).guided; return g.read && !["waiting", "making"].includes(g.state) && g.scenes !== "making"; }, { timeout: 90_000 }).toBe(true);
let count = 0;
const names: string[] = [];
test.afterEach(async ({ request }) => { for (const name of names.splice(0)) await request.post(`${SERVICE}/back`, { data: { name } }); });
async function draft(page: Page): Promise<{ base: string; name: string; away: () => Promise<unknown> }> {
  await login(page);
  const name = `w${Date.now()}w${test.info().workerIndex}n${count++}`;
  names.push(name);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: `Say one thing to fix and one to know. The service of ${name}.` } });
  const base = `/r/${(await res.json()).id}`;
  await settled(page, base);
  return { base, name, away: () => page.request.post(`${SERVICE}/away`, { data: { name } }) };
}
/** Another window, of this person. */
async function window2(browser: Browser, viewport: { width: number; height: number }, user = "demo"): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: SCENES, viewport })).newPage();
  await login(page, user);
  return page;
}
const card = (page: Page) => page.locator(".sl-card"), press = (page: Page, name: string) => card(page).getByRole("button", { name, exact: true }), became = (page: Page) => card(page).locator(".sl-became"), box = (page: Page) => card(page).locator("textarea");
const quotes = (page: Page) => page.locator(".sl-topic.open blockquote");
const pointOf = async (page: Page, base: string, kind: Point["kind"]) => (await view(page, base)).batches.flatMap((b) => (b.points ?? []).filter((p) => p.kind === kind && (kind !== "reason" || p.about === "trigger")).map((p) => ({ n: b.n, p })))[0];
/** Nothing tells this window of what others do. */
const deaf = (page: Page) => page.route("**/events?follow=true", (r) => r.abort());
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${name}-${page.viewportSize()!.width}-${t}.png` }); }
  await theme(page, "light");
}

test("a reason stands for reviewers at once, whatever becomes of the model", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize(DESK);
  const { base, away } = await draft(page), { n, p } = await pointOf(page, base, "reason"), side = page.locator(".sl-side");
  await page.goto(`${base}/b/${n}`);
  await side.click();                                      // that side is open before, and has the issue as it was
  await expect(quotes(page).filter({ hasText: "Written by" })).toHaveCount(0);
  await away();
  await page.goto(`${base}/b/${n}#${p.key}`);
  await side.click();
  await page.goBack();
  await press(page, "Write the reason").click();
  await box(page).fill("Support reported it.");
  await expect(card(page).locator(".sl-words small")).toContainText("after th");             // the question is shown with it
  await press(page, "Post the reason").click();
  await expect(card(page).locator("blockquote")).toContainText("It stands in the issue.");
  await side.click();
  await expect(quotes(page).filter({ hasText: "Support reported it." })).toHaveCount(1);
  await expect(page.locator(".gd-state")).not.toContainText("has changed");
});

test("a reason taken back that the issue was written with is said to stand there still, wherever its creator looks, until it is written anew", async ({ page, browser }) => {
  test.setTimeout(240_000);
  await page.setViewportSize(DESK);
  const { base, name, away } = await draft(page), { n, p } = await pointOf(page, base, "reason"), note = /[Ii]ts issue was written with a reason that you took back|It was written with a reason that you took back/;
  await page.goto(`${base}/b/${n}#${p.key}`);
  await press(page, "Write the reason").click();
  await box(page).fill("Support reported it.");
  await press(page, "Post the reason").click();
  await expect(card(page).locator("blockquote")).toContainText("It stands in the issue.");
  await expect.poll(async () => (await view(page, base)).batches[n - 1].issue!.hit, { timeout: 90_000 }).toContain("wrote to support");
  await settled(page, base);
  // what was answered before is had without the model, so it is asked with other words now
  expect((await page.request.put(api(base, "/design-context"), { data: { notes: `Say one thing to fix and one to know. The service of ${name}. Writes are short.` } })).ok()).toBe(true);
  await settled(page, base);
  await away();
  await card(page).getByRole("button", { name: "More for this answer" }).click();
  await page.getByRole("menuitem", { name: "Take it back" }).click();
  await expect(press(page, "Write the reason")).toBeVisible();
  await settled(page, base);
  await page.goto(`${base}/b/${n}#${p.key}`);
  await expect(card(page)).toContainText(note);
  await shot(page, "taken-back-point");
  await page.goto(base);
  await expect(page.locator(".sl-foot")).toContainText(note);
  expect(await fits(page)).toEqual([]);
  await shot(page, "taken-back-overview");
  await page.goto(`${base}/b/${n}`);
  await page.locator(".sl-side").click();
  await expect(page.locator(".sl-topic.open")).toContainText(note);
  await shot(page, "taken-back-issue");
  expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  const ana = await window2(browser, DESK, "ana");
  await ana.goto(`${base}/b/${n}`);
  await expect(ana.locator(".sl-topic.open")).toBeVisible();
  expect(await ana.locator("body").innerText()).not.toMatch(/took back/);
});

for (const first of ["desk", "phone"] as const)
  test(`an answer or a decision that a window doesn't show is never replaced without a word, the ${first} being first`, async ({ page, browser }) => {
    test.setTimeout(180_000);
    await page.setViewportSize(first === "desk" ? PHONE : DESK);
    const { base } = await draft(page), other = await window2(browser, first === "desk" ? DESK : PHONE), { n, p } = await pointOf(page, base, "reason"), fix = await pointOf(page, base, "fix");
    await deaf(page);
    await page.goto(`${base}/b/${n}#${p.key}`);
    await press(page, "Write the reason").click();
    await box(page).fill("I think it was a test.");
    await other.goto(`${base}/b/${n}#${p.key}`);
    await press(other, "Write the reason").click();
    await box(other).fill("A field unit hung.");
    await press(other, "Post the reason").click();
    await expect(became(other)).toHaveText("Reason added");

    await press(page, "Post the reason").click();
    await expect(card(page).getByRole("alert")).toHaveText("This was answered meanwhile, in another window.");
    await expect(card(page).locator("blockquote")).toContainText("A field unit hung.");
    await expect(box(page)).toHaveValue("I think it was a test.");
    const [quote, mine] = [await card(page).locator("blockquote").boundingBox(), await box(page).boundingBox()];
    expect(quote!.y + quote!.height).toBeLessThanOrEqual(mine!.y);                             // above the draft
    expect(await fits(page)).toEqual([]);
    await shot(page, "answered-meanwhile");
    expect((await pointOf(page, base, "reason")).p.said).toBe("A field unit hung.");
    await seen(page);
    await press(page, "Post the reason").click();                                              // they have read it, and decide
    await expect(became(page)).toHaveText("Reason added");
    await expect.poll(async () => (await pointOf(page, base, "reason")).p.said).toBe("I think it was a test.");

    await page.goto(`${base}/b/${fix.n}#${fix.p.key}`);
    await expect(press(page, "I’ll fix it")).toBeVisible();                                      // it is open here, before the other window decides
    await other.goto(`${base}/b/${fix.n}#${fix.p.key}`);
    await press(other, "Fine as it is").click();
    await expect(became(other)).toHaveText("Fine as it is");
    await seen(page);
    await press(page, "I’ll fix it").click();
    await expect(card(page).getByRole("alert")).toHaveText("Something was decided here meanwhile, in another window.");
    await expect(became(page)).toHaveText("Fine as it is");
    expect((await pointOf(page, base, "fix")).p.state).toBe("fine");
    await shot(page, "decided-meanwhile");
  });

test("a window that is left open learns of what is done elsewhere, and what is written there stays where it is", async ({ page, browser }) => {
  test.setTimeout(180_000);
  await page.setViewportSize(DESK);
  const { base } = await draft(page), { n, p } = await pointOf(page, base, "reason"), fix = await pointOf(page, base, "fix");
  expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  const phone = await window2(browser, PHONE), ana = await window2(browser, DESK, "ana"), ana2 = await window2(browser, PHONE, "ana");
  await page.goto(`${base}/b/${n}#${p.key}`);
  await ana.goto(`${base}/b/${n}`);
  await ana.locator(".sl-topic.open").getByRole("button", { name: "Comment", exact: true }).click();
  const writes = ana.locator(".sl-topic.open textarea");
  await writes.fill("Is this so?");
  const at = await writes.boundingBox();

  // a reason: the creator's other window has it, and so does the reviewer, who goes on writing
  await phone.goto(`${base}/b/${n}#${p.key}`);
  await press(page, "Write the reason").click();
  await box(page).fill("Not sure yet");
  await press(phone, "Write the reason").click();
  await box(phone).fill("A field unit hung.");
  await press(phone, "Post the reason").click();
  await expect(card(page).locator("blockquote")).toContainText("A field unit hung.", SOON);
  await expect(box(page)).toHaveValue("Not sure yet");
  await expect(quotes(ana).filter({ hasText: "A field unit hung." })).toHaveCount(1, SOON);
  await expect(writes).toHaveValue("Is this so?");
  await expect(writes).toBeFocused();
  expect(Math.abs((await writes.boundingBox())!.y - at!.y)).toBeLessThan(2);
  await shot(ana, "reason-arrived");

  // a decision, which the creator alone learns of
  await page.goto(`${base}/b/${fix.n}#${fix.p.key}`);
  await phone.goto(`${base}/b/${fix.n}#${fix.p.key}`);
  await press(phone, "Fine as it is").click();
  await expect(became(page)).toHaveText("Fine as it is", SOON);

  // reviewed batches and comments, of the same reviewer in the other window
  await ana.goto(base);
  await ana2.goto(`${base}/b/2#solution`);
  await ana2.getByRole("button", { name: "Looks good" }).click();
  await expect(ana.locator("#sl-list")).toHaveText("1 of 4 reviewed", SOON);
  expect((await ana2.request.post(api(base, "/comments"), { data: { body: "Is this so?", anchor_kind: "review", anchor: {}, parent_id: null } })).ok()).toBe(true);
  await expect(ana.locator(".sl-listhead .sl-btn")).toContainText("Comments 1", SOON);
  await page.goto(base);
  await expect(page.locator(".sl-listhead .sl-btn")).toContainText("Comments 1", SOON);
});

test("while something is saved its buttons show that they take no press, and so does the one that takes their place", async ({ page }) => {
  test.setTimeout(180_000);
  await page.setViewportSize(DESK);
  const { base } = await draft(page), { n, p } = await pointOf(page, base, "fix");
  await page.goto(`${base}/b/${n}#${p.key}`);
  let sent = 0;
  await page.route("**/points/*", async (r) => { sent++; await new Promise((done) => setTimeout(done, 1200)); await r.continue(); });
  const dim = (name: string) => press(page, name).evaluate((b) => getComputedStyle(b).opacity);
  const first = page.evaluate(() => new Promise<string>((done) => { const look = () => { const b = [...document.querySelectorAll(".sl-card button")].find((b) => b.textContent === "Undo"); if (b) done(getComputedStyle(b).opacity); else requestAnimationFrame(look); }; look(); }));
  await press(page, "Fine as it is").click();
  expect([await dim("Fine as it is"), await dim("I’ll fix it")]).toEqual(["0.5", "0.5"]);
  await expect(became(page)).toHaveText("Fine as it is");
  expect(await first).toBe("0.5");                                                       // a second press on "Fine as it is" would land on it
  await expect.poll(() => dim("Undo")).toBe("1");
  await press(page, "Undo").click();                                                           // from the moment it looks so it takes one
  await expect(press(page, "I’ll fix it")).toBeVisible();
  expect(sent).toBe(2);
});
