/** The creator's page while they go on quickly, share, and leave things behind (spec 2026-12-27-issue-then-solution §5). */
import { expect, type Locator, type Page } from "@playwright/test";
import type { Called } from "../src/slides/callers";
import type { Point, SlidesView } from "../src/slides/types";
import { GUIDED, login, seen } from "./helpers";
import { fits, marked, next, review, SIZES, slides, stack, tabs, test } from "./slides.helpers";

test.use({ baseURL: GUIDED, viewport: SIZES[1] });

const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
const KINDS = "Say one thing to fix and one to know.";
async function draft(page: Page): Promise<string> {
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: KINDS } }), base = `/r/${(await res.json()).id}`;
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true });
  return base;
}
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
const own = async (page: Page, base: string): Promise<Point[]> => (await view(page, base)).batches[0].points!;
const card = (page: Page) => page.locator(".sl-card"), press = (page: Page, name: string | RegExp) => card(page).getByRole("button", { name, exact: typeof name === "string" });
const became = (page: Page) => card(page).locator(".sl-became");
const middle = async (l: Locator) => { const b = (await l.boundingBox())!; return [b.x + b.width / 2, b.y + b.height / 2] as const; };
async function click(page: Page, [x, y]: readonly [number, number], nth = 1) {
  await page.mouse.move(x, y);
  await page.mouse.down({ clickCount: nth }); await page.mouse.up({ clickCount: nth });
}
const box = async (l: Locator) => (await l.boundingBox())!;
/** The review as it is while its explanation is being made. */
async function making(page: Page, told: object) {
  await page.route(/\/api\/reviews\/\d+$/, async (r) => {
    const res = await r.fetch(), j = await res.json();
    await r.fulfill({ response: res, json: { ...j, guided: { state: "making", why: "", scenes: "none", read: false, kept: false } } });
  });
  await page.route(/\/slides(\?.*)?$/, (r) => r.fulfill({ status: 404, json: { detail: "none" } }));
  await page.route("**/making", (r) => r.fulfill({ json: told }));
}
const ASKS = [["trigger", 101, "What made you change the uart now?"], ["noticed", 103, "Who noticed it?"], ["origin", 104, "Since when is it so?"], ["trigger", 105, "Why now?"]]
  .map(([about, cl, text]) => ({ about, cl, text, said: "" }));
const TOLD = { step: "chapters", done: 1, of: 4, asks: ASKS };

test("points are settled as quickly as the arrow key goes on, and a double click on a row or on Next settles none", async ({ page }) => {
  const base = await draft(page), sent: string[] = [];
  page.on("request", (r) => { if (r.url().includes("/points/")) sent.push(r.method()); });
  await page.goto(`${base}/b/1`);
  const at = await middle(press(page, "I’ll fix it"));
  await click(page, at);
  await expect(became(page)).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(card(page).locator("header b")).toHaveText("One long line fails the whole program");
  await click(page, at, 2);                                // a browser counts it with the press before
  await expect(became(page)).toHaveText("You’ll fix it");
  expect(sent.splice(0)).toEqual(["PUT", "PUT"]);
  for (const l of [next(page), page.locator(".sl-items button").nth(3), tabs(page).getByRole("link", { name: /Logger level/ })]) {
    const to = await middle(l);
    await click(page, to); await page.waitForTimeout(100); await click(page, to, 2);
  }
  await page.waitForTimeout(300);
  expect(sent).toEqual([]);
});

for (const size of SIZES) test(`a double click on Skip skips one question, and Skip stays where it is, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  const base = await draft(page), panel = page.getByRole("region", { name: "The explanation" });
  await making(page, TOLD);
  await page.route("**/reasons/*", (r) => r.fulfill({ status: 202, json: { cl: 101, kind: "trigger", about: "", text: "x", by: "demo", at: "", queued: true } }));
  await page.goto(base);
  const skip = panel.getByRole("button", { name: "Skip" }), at = await middle(skip), was = await box(skip);
  await click(page, at); await page.waitForTimeout(120); await click(page, at, 2);
  await page.waitForTimeout(300);
  await expect(panel.getByLabel("CL 103: Who noticed it?")).toBeVisible();
  expect((await box(skip)).y).toBe(was.y);
  await panel.getByLabel("CL 103: Who noticed it?").fill("A tester.");
  await panel.getByRole("button", { name: "Post the reason" }).click();
  await expect(panel).toContainText("Thank you, that goes into the issue.");
  await expect(panel.getByLabel("CL 104: Since when is it so?")).toBeVisible();
  expect((await box(skip)).y).toBe(was.y);
  await seen(page);
  await skip.click();
  await expect(panel.getByLabel("CL 105: Why now?")).toBeVisible();
  expect((await box(skip)).y).toBe(was.y);
});

for (const size of SIZES) test(`while it is being made the question on sharing stands above its answers and covers nothing, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  const base = await draft(page), panel = page.getByRole("region", { name: "The explanation" });
  await making(page, TOLD);
  await page.goto(base);
  await expect(panel).toContainText("Only you see this review until you share it.");
  const share = panel.getByRole("button", { name: "Share with reviewers" }), was = await box(share), words = await box(panel.locator("textarea"));
  await share.click();
  const group = panel.getByRole("group", { name: "Share with points open?" }), asks = group.locator("p"), no = group.getByRole("button", { name: "Not yet" });
  await expect(asks).toContainText("Still open: 4 reasons missing.");
  const [q, n] = [await box(asks), await box(no)];
  expect([n.x, n.y].map(Math.round)).toEqual([was.x, was.y].map(Math.round));
  expect(q.y + q.height).toBeLessThanOrEqual(n.y + 1);
  expect(await box(panel.locator("textarea"))).toEqual(words);
  for (const other of await panel.locator("p:not([role=group] p), label, progress").all()) {
    const o = await box(other);
    expect(o.y >= q.y + q.height - 1 || o.y + o.height <= q.y + 1 || o.x >= q.x + q.width || o.x + o.width <= q.x, await other.innerText()).toBe(true);
  }
});

test("shared while it is being made, the creator is told what reviewers see then, which is what they see", async ({ page, browser }) => {
  const base = await draft(page), panel = page.getByRole("region", { name: "The explanation" });
  await making(page, TOLD);
  await page.goto(base);
  await panel.getByRole("button", { name: "Share with reviewers" }).click();
  await seen(page);
  await panel.getByRole("button", { name: "Share anyway" }).click();
  await expect(panel.locator(".sl-shared")).toHaveText("Shared. Reviewers can see the changes now, and the explanation when it is ready.");
  const other = await (await browser.newContext({ baseURL: GUIDED })).newPage();
  await login(other, "ana");
  await making(other, TOLD);
  await other.goto(base);
  await expect(other.locator(".gd-state")).toContainText("The explanation is being written.");
  await expect(other.getByRole("main")).toContainText("driver/uart.c");
  await expect(other.getByRole("region", { name: "The explanation" })).toHaveCount(0);
  await other.context().close();
});

test("in Explore too the word on sharing goes at the next step", async ({ page }) => {
  await page.goto(`${await draft(page)}/explore`);
  await page.getByRole("button", { name: "Share with reviewers" }).click();
  await seen(page);
  await page.getByRole("button", { name: "Share anyway" }).click();
  await expect(page.locator(".sl-shared")).toBeFocused();
  await page.locator("a[href*='/cl/']:visible, a[href*='/s/']:visible").first().click();
  await expect(page).not.toHaveURL(/explore$/);
  await expect(page.locator(".sl-shared")).toHaveCount(0);
});

test("in Explore's header the whole question on sharing can be read on a phone", async ({ page }) => {
  await page.setViewportSize(SIZES[2]);
  await page.goto(`${await draft(page)}/explore`);
  await page.getByRole("button", { name: "Share with reviewers" }).click();
  const asks = page.getByRole("group", { name: "Share with points open?" }).locator("p");
  await expect(asks).toContainText("Share anyway?");
  const b = await box(asks);
  expect(b.x + b.width).toBeLessThanOrEqual(SIZES[2].width);
  expect(await asks.evaluate((e) => e.scrollWidth - e.clientWidth)).toBe(0);
});

test("deleting the comment that the address names leaves the creator where they are", async ({ page }) => {
  const base = await draft(page), [p] = await own(page, base);
  const { id } = await (await page.request.post(api(base, "/comments"), { data: { body: "Mine.", anchor_kind: "point", anchor: { key: p.key, title: "b", text: p.title } } })).json();
  expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  await page.goto(`${base}/b/1#comment-${id}`);
  await expect(card(page)).toContainText("Mine.");
  await card(page).getByRole("button", { name: "delete", exact: true }).click();
  const sure = card(page).getByRole("button", { name: "Delete", exact: true });
  await sure.or(card(page).filter({ hasNotText: "Mine." })).first().waitFor();
  if (await sure.count()) { await seen(page); await sure.click(); }
  await expect(card(page)).not.toContainText("Mine.");
  await page.waitForTimeout(500);
  await expect(card(page).locator("header b")).toHaveText(p.title);
  await expect(page.getByText("There is no such comment")).toHaveCount(0);
});

test("places are settled one after the other without waiting for the server, and an old refusal goes", async ({ page }) => {
  const base = await draft(page), foot = card(page).locator("footer"), count = foot.locator(".muted");
  await page.goto(`${base}/b/1#more`);
  await expect(press(page, /^Looks fine: /).nth(1)).toBeVisible();
  const held: (() => void)[] = [];
  let status = 0;
  await page.route(/checks\/marks$/, async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    if (status) return r.fulfill({ status, json: { detail: "Not now" } });
    await new Promise<void>((go) => { held.push(go); });
    await r.continue();
  });
  const [a, b] = [await middle(press(page, /^Looks fine: /).nth(0)), await middle(press(page, /^Looks fine: /).nth(1))];
  await click(page, a); await page.waitForTimeout(100); await click(page, b);
  await expect.poll(() => held.length).toBe(2);
  await expect(press(page, /^Looks fine: /).nth(0)).toBeDisabled();                                         // the same one again waits
  await expect(press(page, /^Looks fine: /).nth(1)).toBeDisabled();
  held.splice(0).forEach((go) => go());
  await expect(press(page, /^Reopen: /)).toHaveCount(2);
  await expect(press(page, /^Reopen: /).nth(1)).toBeFocused();                                              // the last one that was pressed
  status = 503;
  await seen(page);
  await press(page, /^Looks fine: /).first().click();
  await expect(foot.getByRole("alert")).toHaveText("Not now");
  await page.locator(".sl-items button").first().click();
  await page.locator(".sl-items button").last().click();
  await expect(count).toBeVisible();                       // which the refusal hid
  await expect(foot.getByRole("alert")).toHaveCount(0);
});

test("a refusal of one place stays while another one is saved", async ({ page }) => {
  const base = await draft(page), foot = card(page).locator("footer");
  await page.goto(`${base}/b/1#more`);
  const goes: ((status: number) => void)[] = [];
  await page.route(/checks\/marks$/, async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    const status = await new Promise<number>((go) => { goes.push(go); });
    await (status ? r.fulfill({ status, json: { detail: "Not now" } }) : r.continue());
  });
  await press(page, /^Looks fine: /).nth(0).click();
  await press(page, /^Looks fine: /).nth(1).click();
  await expect.poll(() => goes.length).toBe(2);
  goes[0](503);
  await expect(foot.getByRole("alert")).toHaveText("Not now");
  goes[1](0);
  await expect(press(page, /^Reopen: /)).toHaveCount(1);
  await expect(foot.getByRole("alert")).toHaveText("Not now");
});

test("a new explanation without the reason is not said to have it", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base)).find((p) => p.kind === "reason")!;
  let newer = false, has = false;
  await slides(page, (v) => {
    if (v.role !== "creator") return;
    const s = v.batches[0], p = s.points!.find((x) => x.key === reason.key)!;
    Object.assign(p, { state: "answered", by: "demo", said: "A customer lost log lines." });
    if (newer) v.headline = "Another headline";
    if (has) { v.headline = "Yet another"; s.issue!.quotes = [{ text: "A customer lost log lines.", by: "demo", cl: reason.cl!, kind: "trigger", about: "" }]; }
  });
  await page.goto(`${base}/b/1#${reason.key}`);
  const said = card(page).locator("blockquote"), look = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(said).toContainText("It is in the issue once the explanation is made again.");
  newer = true;
  await look();
  await expect(page.getByRole("button", { name: /Show it/ })).toBeVisible();
  await expect(said).toContainText("It is in the issue once the explanation is made again.");
  has = true;
  await look();
  await expect(said).toContainText("It is in the new explanation.");
});

test("two callers are named, and each opens its place", async ({ page }) => {
  await page.goto(`${await draft(page)}/b/1`);
  await expect(stack(page).getByRole("listitem").first()).toHaveText(/^known callers:logger_write\s*logger\.c:13\s*or\s*logger_flush\s*logger\.c:22$/);
  await stack(page).getByRole("button", { name: /logger_flush/ }).click();
  await expect(marked(page)).toHaveAttribute("data-key", /logger/);
  await expect(marked(page)).toBeInViewport();
  for (const size of SIZES) { await page.setViewportSize(size); expect(await fits(page)).toEqual([]); }
});

/** What is known of who calls uart_send(), changed. */
const callers = (page: Page, edit: (f: Called) => void) => page.route("**/api/reviews/*/callers", async (r) => {
  const res = await r.fetch(), j = await res.json();
  for (const f of j.functions) if (f.name === "uart_send") edit(f);
  await r.fulfill({ response: res, json: j });
});
const LONG = "uart_send_with_retry_and_backoff";
/** Callers with names of so many letters, none of them in the slides. */
const named = (...letters: number[]) => (f: Called) => Object.assign(f, { more: 0, others: true, way: [], callers: letters.map((n, i) => ({ name: `caller_${i}_`.padEnd(n, "x"), path: "src/service.c", line: 40 + i, lines: 1 })) });

test("one known caller is named, and it is not said to be the only one", async ({ page }) => {
  await callers(page, named(12));
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  const first = stack(page).getByRole("listitem").first(), link = stack(page).getByRole("link", { name: /caller_0_/ });
  await expect(first).toHaveText(/^known caller:caller_0_xxx\s*service\.c:40$/);
  await expect(first).toHaveAttribute("title", /There may be others/);
  await expect(link).toHaveAttribute("href", /service\.c.*40/);
  for (const size of SIZES) { await page.setViewportSize(size); expect(await fits(page)).toEqual([]); }
});

test("a caller that calls more than once says so, in a link too", async ({ page }) => {
  await callers(page, (f) => { named(12, 12)(f); f.callers[0]!.lines = 2; });
  await page.goto(`${await draft(page)}/b/1`);
  await expect(stack(page).getByRole("link", { name: /caller_0_/ })).toHaveText(/service\.c:40 and 1 more$/);
});

test("a caller in the old code outside the topic is a name and a place, for Explore has the new code only", async ({ page }) => {
  await callers(page, named(12, 12));
  const base = await draft(page);
  await slides(page, (v) => { for (const p of v.batches[0].points ?? []) p.lines = [{ ...p.lines[0]!, path: "driver/uart.c", side: "before", line: 13 }]; });
  await page.goto(`${base}/b/1`);
  await expect(stack(page)).toContainText("old code");
  await expect(stack(page).getByRole("listitem").first()).toContainText("service.c:41");
  await expect(stack(page).getByRole("link")).toHaveCount(0);
});

test("callers whose names have no room beside the function are a number", async ({ page }) => {
  await page.setViewportSize(SIZES[0]);
  const base = await draft(page);
  for (const [letters, fit] of [[[31, 36], false], [[36], true], [[17, 18], true], [[11, 11, 12], true]] as const) {
    await callers(page, named(...letters));
    await page.goto(`${base}/b/1`);
    await expect(stack(page).getByRole("listitem").first()).toHaveText(fit ? /^known caller/ : /^2 known callers$/);
    await page.waitForTimeout(200);
    await expect(stack(page).getByRole("button", { name: /more above/ }), letters.join()).toHaveCount(0);
    expect(await stack(page).evaluate((e) => [...e.querySelectorAll(".sl-frame")].every((f) => f.getBoundingClientRect().top >= e.getBoundingClientRect().top)), letters.join()).toBe(true);
  }
  await callers(page, (f) => { named(11, 11)(f); f.name = LONG; });               // its own name takes the room too
  await page.goto(`${base}/b/1`);
  await expect(stack(page).getByRole("listitem").first()).toHaveText("2 known callers");
});

test("four callers and more are a number", async ({ page }) => {
  await page.route("**/api/reviews/*/callers", async (r) => {
    const res = await r.fetch(), j = await res.json(), f = j.functions.find((x: { name: string }) => x.name === "uart_send");
    f.callers = [...f.callers, ...f.callers.map((c: object, i: number) => ({ ...c, name: `other_${i}` }))];
    await r.fulfill({ response: res, json: j });
  });
  await page.goto(`${await draft(page)}/b/1`);
  await expect(stack(page).getByRole("button", { name: "4 known callers" })).toBeVisible();
});

test("on a phone the call stack is as high as what it says where nothing plays", async ({ page }) => {
  await page.setViewportSize(SIZES[2]);
  const base = await review(page);
  for (const at of ["/b/3#solution", "/b/1#solution"]) {
    await page.goto(base + at);
    await page.getByRole("button", { name: "Code", exact: true }).click();
    await expect(stack(page)).toBeVisible();
    await page.waitForTimeout(300);
    const [empty, end] = await stack(page).evaluate((e) => {
      const low = Math.max(...[...e.querySelectorAll("div > *, p, .sl-frame")].map((x) => x.getBoundingClientRect().bottom)), r = e.getBoundingClientRect();
      return [r.bottom - low, r.bottom - e.closest(".sl-change")!.getBoundingClientRect().bottom];
    });
    expect(empty, at).toBeLessThan(14);
    expect(Math.abs(end), at).toBeLessThan(3);
    expect(await fits(page)).toEqual([]);
  }
});

test("a half-written reason isn't counted as a comment", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base)).find((p) => p.kind === "reason")!;
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await page.keyboard.type("Half");
  await tabs(page).getByRole("link", { name: /^Overview/ }).click();
  const link = page.locator(".sl-listhead a");
  await expect(link).toHaveAccessibleName("Comments. 1 reason not sent");
  await expect(link.locator(".sl-mark")).toContainText("1 not sent");
});
