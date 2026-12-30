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

test("on what reviewers see, an answer from another window stands above the draft on it, and only one that was seen is replaced", async ({ page, browser }) => {
  test.setTimeout(180_000);
  await page.setViewportSize(DESK);
  const { base } = await draft(page), { n, p } = await pointOf(page, base, "reason"), other = await window2(browser, PHONE);
  const said = async () => (await pointOf(page, base, "reason")).p.said, open = (w: Page) => w.locator(".sl-topic.open"), mine = open(page).locator("textarea");
  await page.goto(`${base}/b/${n}#${p.key}`);
  await press(page, "Write the reason").click();
  await box(page).fill("First answer.");
  await press(page, "Post the reason").click();
  await expect(became(page)).toHaveText("Reason added");
  await settled(page, base);
  const change = async (w: Page) => {
    await w.goto(`${base}/b/${n}?side=reviewers`);
    await open(w).getByRole("button", { name: "More for this answer" }).click();
    await w.getByRole("menuitem", { name: "Change it" }).click();
  };
  await change(page);
  await mine.fill("Mine, from the desk.");
  await expect(open(page).locator("blockquote").filter({ hasText: "First answer." })).toHaveCount(1);
  await change(other);
  await open(other).locator("textarea").fill("The regulator demanded it.");
  await open(other).getByRole("button", { name: "Post the reason" }).click();
  const theirs = open(page).locator("blockquote").filter({ hasText: "The regulator demanded it." });
  await expect(theirs).toHaveCount(1, SOON);
  await expect(mine).toHaveValue("Mine, from the desk.");
  await expect(mine).toBeFocused();
  const [above, below] = [await theirs.boundingBox(), await mine.boundingBox()];
  expect(above!.y + above!.height).toBeLessThanOrEqual(below!.y);
  expect(await said()).toBe("The regulator demanded it.");
  expect(await fits(page)).toEqual([]);
  await shot(page, "answered-on-the-other-side");
  await open(page).getByRole("button", { name: "Post the reason" }).click();                       // they have read it, and decide
  await expect.poll(said).toBe("Mine, from the desk.");
});

for (const size of [DESK, PHONE])
  test(`what is written on a comment that is deleted elsewhere stays under the reader's hands, and can be posted by itself, at ${size.width}`, async ({ page, browser }) => {
    test.setTimeout(180_000);
    const { base } = await draft(page), LINE = "This comment was deleted. What you wrote is still here.";
    expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
    const ana = await window2(browser, size, "ana"), ana2 = await window2(browser, DESK, "ana"), s = (await view(page, base)).batches[1];
    const list = async (): Promise<{ id: number; body: string; parent_id: number | null; anchor_kind: string }[]> => (await page.request.get(api(base, "/comments"))).json();
    const say = async (w: Page, body: string) => (await (await w.request.post(api(base, "/comments"), { data: { body, anchor_kind: "batch", anchor: { key: s.key, text: `${s.issue!.name}: ${s.issue!.title}`, title: s.title }, parent_id: null } })).json()).id as number;
    const root = await say(page, "Is this so?"), own = await say(ana2, "My own words."), thread = (id: number) => ana.locator(`.thread[data-root="${id}"]`);

    // an answer: whoever writes goes on in the middle of a word
    await ana.goto(`${base}/b/2`);
    await thread(root).getByRole("button", { name: "Reply" }).click();
    const reply = thread(root).locator("textarea");
    await reply.pressSequentially("Three minutes of");
    expect((await page.request.delete(`/api/comments/${root}`)).ok()).toBe(true);
    await expect(thread(root).getByRole("status")).toHaveText(LINE, SOON);
    await expect(thread(root)).not.toContainText("Is this so?");
    await expect(reply).toBeFocused();
    await ana.keyboard.type(" work");
    await expect(reply).toHaveValue("Three minutes of work");
    await expect(thread(root).getByRole("button")).toHaveText(["Post as a new comment", "Discard"]);
    expect(await fits(ana)).toEqual([]);
    await shot(ana, "comment-deleted");

    // it is still there after another batch, and told in the list
    await ana.goto(`${base}/b/2`);                                                                         // loaded anew, only the list has it
    await expect(thread(own)).toBeVisible();
    await expect(thread(root)).toHaveCount(0);
    await ana.goto(`${base}#comments`);
    const gone = ana.getByRole("region", { name: "Not sent yet" });
    await expect(gone).toContainText("An answer. The comment it was for was deleted.");
    await expect(gone.locator("textarea")).toHaveValue("Three minutes of work");
    await expect(gone.getByRole("button", { name: "Copy" })).toBeVisible();
    await shot(ana, "comment-deleted-list");
    await gone.getByRole("button", { name: "Throw away" }).click();
    await expect(gone).toHaveCount(0);

    // an edit of one's own comment, posted by itself
    await ana.goto(`${base}/b/2`);
    await thread(own).getByRole("button", { name: "edit" }).click();
    await thread(own).locator("textarea").fill("My own words, and more.");
    expect((await ana2.request.delete(`/api/comments/${own}`)).ok()).toBe(true);
    await expect(thread(own).getByRole("status")).toHaveText(LINE, SOON);
    await expect(thread(own).locator("textarea")).toHaveValue("My own words, and more.");
    await thread(own).getByRole("button", { name: "Post as a new comment" }).click();
    await expect(thread(own)).toHaveCount(0);
    await expect(ana.locator(".sl-topic.open .thread")).toContainText("My own words, and more.");
    expect((await list()).map((c) => [c.body, c.parent_id, c.anchor_kind])).toEqual([["My own words, and more.", null, "batch"]]);

    // an answer that is given up takes the place of the comment with it, and one that is posted is a comment of its own
    const [next, last] = [await say(page, "And this?"), await say(page, "And that?")];
    for (const id of [next, last]) {
      await thread(id).getByRole("button", { name: "Reply" }).click(SOON);
      await thread(id).locator("textarea").fill(`About ${id}`);
      expect((await page.request.delete(`/api/comments/${id}`)).ok()).toBe(true);
      await expect(thread(id).getByRole("status")).toHaveText(LINE, SOON);
    }
    await thread(next).getByRole("button", { name: "Discard" }).click();
    await expect(thread(next)).toHaveCount(0);
    await thread(last).getByRole("button", { name: "Post as a new comment" }).click();
    await expect(thread(last)).toHaveCount(0);
    expect((await list()).map((c) => [c.body, c.parent_id])).toEqual([["My own words, and more.", null], [`About ${last}`, null]]);
    await expect(ana.locator(".sl-tabs .unsent")).toHaveCount(0);
  });
