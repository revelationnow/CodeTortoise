/** Settling points against the real server (spec 2026-12-27-issue-then-solution §5): each kind of point as it is stored, requests that take their time or
 * are refused, words that are never lost, presses that were meant for another button, and what is said of all that. */
import { expect, type Locator, type Page } from "@playwright/test";
import type { Point, SlidesView } from "../src/slides/types";
import { GUIDED, login, seen } from "./helpers";
import { asksWho, back, code, fits, marked, next, review, SHORTS, SIZES, slides, stack, tabs, test } from "./slides.helpers";

test.use({ baseURL: GUIDED, viewport: SIZES[1] });

const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
/** In a design context the fake model takes it for a point of each kind in the first batch (e2e/fake_llm.py). */
const KINDS = "Say one thing to fix and one to know.";
const FIX = "A refused write is dropped", NOTE = "Each byte is counted now";
async function ready(page: Page, base: string) {
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true });
}
async function draft(page: Page, design_context = KINDS): Promise<string> {
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context } }), base = `/r/${(await res.json()).id}`;
  await ready(page, base);
  return base;
}
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
const own = async (page: Page, base: string): Promise<Point[]> => (await view(page, base)).batches[0].points!;
const card = (page: Page) => page.locator(".sl-card"), press = (page: Page, name: string | RegExp) => card(page).getByRole("button", { name, exact: typeof name === "string" });
const became = (page: Page) => card(page).locator(".sl-became"), foot = (page: Page) => card(page).locator("footer");
/** Two presses of the mouse at the middle of what is there, `gap` ms apart, whatever stands there by the second. */
async function twice(page: Page, l: Locator, gap: number) {
  const b = (await l.boundingBox())!;
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
  await page.mouse.down({ clickCount: 1 }); await page.mouse.up({ clickCount: 1 });
  await page.waitForTimeout(gap);
  await page.mouse.down({ clickCount: 2 }); await page.mouse.up({ clickCount: 2 });
}
/** Holds what matches until it is let go, with `status` for a refusal. */
async function held(page: Page, url: RegExp, method: string) {
  let go: (status?: number) => void = () => { /* set at once */ };
  const wait = new Promise<number | undefined>((r) => { go = r; });
  await page.route(url, async (r) => {
    if (r.request().method() !== method) return r.fallback();
    const status = await wait;
    return status ? r.fulfill({ status, json: { detail: "Not now" } }) : r.continue();
  });
  return go;
}
const inSight = async (inner: Locator, outer: Locator) => { const [a, b] = [(await inner.boundingBox())!, (await outer.boundingBox())!]; return a.y >= b.y - 1 && a.y + a.height <= b.y + b.height + 1; };

test("a point to fix and a note are settled on the server, and taken back", async ({ page }) => {
  const base = await draft(page), state = async (i: number) => { const p = (await own(page, base))[i]; return [p.kind, p.state, p.said]; };
  await page.goto(`${base}/b/1`);
  await expect(card(page)).toContainText(FIX);
  await press(page, "I’ll fix it").click();
  await expect(became(page)).toHaveText("You’ll fix it");
  expect(await state(0)).toEqual(["fix", "fixing", ""]);
  await seen(page);
  await press(page, "Undo").click();
  await expect(press(page, "Fine as it is")).toBeVisible();
  await seen(page);
  await press(page, "Fine as it is").click();
  await press(page, "Say why").click();
  await page.getByLabel("Why is it fine?").fill("Nobody resends it.");
  await press(page, "Save").click();
  await expect(card(page).locator("blockquote")).toContainText("Nobody resends it.");
  expect(await state(0)).toEqual(["fix", "fine", "Nobody resends it."]);
  for (let i = 0; i < 3; i++) await next(page).click();
  await expect(card(page)).toContainText(NOTE);
  await expect(press(page, "I’ll fix it")).toHaveCount(0);
  await press(page, "Fine as it is").click();
  await expect(became(page)).toHaveText("Fine as it is");
  expect(await state(3)).toEqual(["note", "fine", ""]);
  await seen(page);
  await press(page, "Undo").click();
  await expect(press(page, "Fine as it is")).toBeVisible();
  expect(await state(3)).toEqual(["note", "open", ""]);
  await page.reload();
  await expect(card(page)).toContainText(NOTE);
});

test("words on their way take no others, wherever they are shown by then, and are gone from the box when they land", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base))[2], go = await held(page, /\/reasons\/\d+$/, "PUT"), words = card(page).locator("textarea");
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await words.fill("First words.");
  await press(page, "Post the reason").click();
  await next(page).click();
  await back(page).click();
  await expect(words).toHaveValue("First words.");
  await expect(words).not.toBeEditable();
  await expect(press(page, "Post the reason")).toBeDisabled();
  go();
  await expect(became(page)).toHaveText("Reason added");
  await expect(card(page).locator("blockquote")).toContainText("First words.");
});

test("a refusal that comes while they are at another point stands there when they are back, with their words", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base))[2], go = await held(page, /\/reasons\/\d+$/, "PUT");
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await card(page).locator("textarea").fill("First words.");
  await press(page, "Post the reason").click();
  await next(page).click();
  const answer = page.waitForResponse(/\/reasons\//);
  go(503);
  await answer;
  await back(page).click();
  await expect(card(page).getByRole("alert")).toHaveText("Not now");
  await expect(card(page).locator("textarea")).toHaveValue("First words.");
  await expect(card(page).locator("textarea")).toBeEditable();
});

test("a point that is being settled can't be settled otherwise until the server answered", async ({ page }) => {
  const base = await draft(page), go = await held(page, /\/points\//, "PUT");
  await page.goto(`${base}/b/1`);
  await press(page, "I’ll fix it").click();
  await next(page).click();
  await back(page).click();
  await expect(press(page, "Fine as it is")).toBeDisabled();
  go();
  await expect(became(page)).toHaveText("You’ll fix it");
});

test("a sentence that was saved can be cleared and written anew", async ({ page }) => {
  const base = await draft(page), [fix] = await own(page, base);
  await page.request.put(api(base, `/points/${fix.key}`), { data: { state: "fine", text: "Old sentence" } });
  await page.goto(`${base}/b/1`);
  await press(page, "Change why").click();
  const words = page.getByLabel("Why is it fine?");
  await expect(words).toHaveValue("Old sentence");
  await words.press("ControlOrMeta+a");
  await words.press("Delete");
  await expect(words).toHaveValue("");
  await words.pressSequentially("New");
  await expect(words).toHaveValue("New");
  await press(page, "Save").click();
  await expect(card(page).locator("blockquote")).toContainText("New");
  await page.reload();
  await expect(card(page).locator("blockquote")).toContainText(/^New/);
});

test("a comment that is edited can be cleared and written anew", async ({ page }) => {
  const base = await draft(page);
  await page.request.post(api(base, "/comments"), { data: { body: "Old comment", anchor_kind: "review", anchor: {} } });
  await page.goto(`${base}#comments`);
  await page.locator(".sl-comments .comment").getByRole("button", { name: "edit" }).click();
  const words = page.locator(".sl-comments .comment textarea");
  await words.press("ControlOrMeta+a");
  await words.press("Delete");
  await expect(words).toHaveValue("");
  await words.pressSequentially("New");
  await expect(words).toHaveValue("New");
});

test("what is written on a point is told in the tab, on the overview and before sharing", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base))[2];
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await card(page).locator("textarea").fill("Precious words");
  await tabs(page).getByRole("link", { name: "Overview" }).click();
  await expect(tabs(page).getByRole("link", { name: /Long writes refused/ })).toHaveAccessibleName(/1 reason not sent$/);
  const row = page.locator(".sl-list li", { has: page.locator(".sl-mark.unsent") });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("Missing: what triggered it");
  await expect(page.locator(".sl-listhead a")).toHaveAccessibleName("Comments. 1 reason not sent");
  await page.getByRole("button", { name: "Share with reviewers" }).click();
  await expect(page.getByRole("group", { name: "Share it as it is?" })).toContainText("1 reason not sent.");
  await page.locator(".sl-listhead a").click();
  await page.locator(".sl-comments a", { hasText: "Precious words" }).click();
  await expect(card(page).locator("textarea")).toBeFocused();
  await expect(card(page).locator("textarea")).toHaveValue("Precious words");
});

test("what was written for a question that isn't asked any more can be found, copied and thrown away", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base))[2];
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await card(page).locator("textarea").fill("Precious words");
  await slides(page, (v) => { if (v.role === "creator") v.batches[0].points = v.batches[0].points!.filter((p) => p.key !== reason.key); });
  await page.reload();
  await page.goto(`${base}#comments`);
  const gone = page.locator(".sl-gone");
  await expect(gone).toContainText("This isn’t asked any more.");
  await expect(gone.locator("textarea")).toHaveValue("Precious words");
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await gone.getByRole("button", { name: "Copy" }).click();
  await expect(gone.getByRole("status")).toHaveText("Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Precious words");
  await gone.getByRole("button", { name: "Throw away" }).click();
  await expect(gone).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Comments" })).toBeVisible();
  await expect(gone).toHaveCount(0);
});

test("a new explanation that says something else, taken with Show it, leaves a half-written sentence with its question", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base))[2];
  let newer = false;
  await slides(page, (v) => { if (newer && v.role === "creator") { v.headline = "Another headline"; const p = v.batches[0].points![2]; p.title = "Missing: why now"; v.batches[0].points = [v.batches[0].points![3], p]; } });
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await page.keyboard.type("Half a sen");
  newer = true;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByRole("button", { name: /Show it/ })).toBeVisible();
  await expect(card(page).locator("header b")).toHaveText("Missing: what triggered it");
  await page.keyboard.type("tence.");
  await expect(card(page).locator("textarea")).toHaveValue("Half a sentence.");
  await page.getByRole("button", { name: /Show it/ }).click();
  await expect(page.locator(".sl-about h1")).toContainText("Another headline");
  await page.locator(".sl-list a", { hasText: "Missing: why now" }).click();
  await expect(card(page).locator("textarea")).toHaveValue("Half a sentence.");
});

for (const [i, size] of SIZES.entries()) test(`the second press of a double click does nothing that the first didn't, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  const base = await draft(page), sent: string[] = [];
  page.on("request", (r) => { if (/\/(points|checks|share)\b/.test(r.url()) && r.method() !== "GET") sent.push(`${r.method()} ${new URL(r.url()).pathname.split("/").slice(4, 6).join("/").replace(/point-\w+/, "one")}`); });
  await page.goto(`${base}/b/1`);
  await twice(page, press(page, "Fine as it is"), [80, 150, 250][i]);
  await expect(became(page)).toHaveText("Fine as it is");
  await page.waitForTimeout(300);
  expect(sent.splice(0)).toEqual(["PUT points/one"]);
  await expect(became(page)).toHaveText("Fine as it is");
  await page.goto(`${base}/b/1#more`);
  await twice(page, press(page, /^Looks fine: /).first(), 120);
  await expect(press(page, /^Reopen: /)).toHaveCount(1);
  await page.waitForTimeout(300);
  expect(sent.splice(0)).toHaveLength(1);
  await expect(press(page, /^Reopen: /)).toHaveCount(1);
  await page.goto(base);
  const share = page.getByRole("button", { name: "Share with reviewers" }), was = (await share.boundingBox())!;
  await twice(page, share, 120);
  await page.waitForTimeout(300);
  expect(sent).toEqual([]);
  const no = page.getByRole("button", { name: "Not yet" }), yes = page.getByRole("button", { name: "Share anyway" });
  const at = (await no.boundingBox())!;
  expect([at.x, at.y].map(Math.round)).toEqual([was.x, was.y].map(Math.round));                              // so that a press too many shares nothing
  expect(await fits(page)).toEqual([]);
  await yes.click();
  await expect(page.locator(".sl-shared")).toBeVisible();
});

test("a second Undo, with checks that were marked before, isn't sent by the keyboard, and has another name", async ({ page }) => {
  const base = await draft(page), check = (await own(page, base))[1], sent: string[] = [];
  expect((await page.request.post(api(base, "/checks/marks"), { data: { keys: check.checks } })).ok()).toBe(true);
  const { sign } = (await own(page, base))[1];
  page.on("request", (r) => { if (r.url().includes("/points/")) sent.push(r.method()); });
  expect((await page.request.put(api(base, `/points/${check.key}`), { data: { state: "fine", text: "", was: sign } })).ok()).toBe(true);
  await page.goto(`${base}/b/1#${check.key}`);
  await press(page, "Undo").focus();
  await page.keyboard.press("Enter");
  await expect(press(page, "Reopen its checks")).toBeVisible();
  await expect(card(page).locator(".sl-cardin")).toBeFocused();
  await expect(became(page)).toHaveText("Settled");
  await page.waitForTimeout(600);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(200);
  expect(sent).toEqual(["DELETE"]);
  expect(Object.keys(await (await page.request.get(api(base, "/checks/marks"))).json())).toEqual(check.checks);
  await press(page, "Reopen its checks").click();
  await expect(press(page, "I’ll fix it")).toBeVisible();
  expect(await (await page.request.get(api(base, "/checks/marks"))).json()).toEqual({});
});

test("Enter pressed twice settles once, and the keyboard stays with the places", async ({ page }) => {
  const base = await draft(page), sent: string[] = [];
  page.on("request", (r) => { if (/\/(points|checks)\b/.test(r.url()) && r.method() !== "GET") sent.push(r.method()); });
  await page.goto(`${base}/b/1`);
  await press(page, "Fine as it is").focus();
  await page.keyboard.press("Enter");
  await expect(press(page, "Undo")).toBeFocused();
  await page.keyboard.press("Enter");
  await page.waitForTimeout(200);
  expect(sent.splice(0)).toEqual(["PUT"]);
  await page.goto(`${base}/b/1#more`);
  await seen(page);
  await press(page, /^Looks fine: /).first().focus();
  await page.keyboard.press("Enter");
  await expect(press(page, /^Reopen: /)).toBeFocused();
  await seen(page);
  await page.keyboard.press("Enter");
  await expect(press(page, /^Reopen: /)).toHaveCount(0);
  await expect(press(page, /^Looks fine: /).first()).toBeFocused();
});

test("for a reviewer a double click on Looks good keeps it", async ({ page }) => {
  await page.goto(`${await review(page, "ana")}/b/2#solution`);
  const good = page.locator(".sl-told").getByRole("button", { name: "Looks good" }), undo = page.locator(".sl-told").getByRole("button", { name: "Undo" });
  await twice(page, good, 200);
  await expect(undo).toBeVisible();
  await page.waitForTimeout(500);                        // Undo takes no press in the 400 ms after it has come
  await expect(undo).toBeVisible();
  await undo.click();
  await expect(good).toBeVisible();
});

test("the focus stays on the button after Looks good and its Undo, and Enter twice keeps what the first did", async ({ page }) => {
  await page.goto(`${await review(page, "ana")}/b/2#solution`);
  const good = page.locator(".sl-told").getByRole("button", { name: "Looks good", exact: true }), undo = page.locator(".sl-told").getByRole("button", { name: "Undo", exact: true });
  for (const [first, then] of [[good, undo], [undo, good]])
    for (const wait of [60, 300, 550]) {
      await first.focus();
      await page.waitForTimeout(700);
      await page.keyboard.press("Enter");
      await page.waitForTimeout(wait);
      await page.keyboard.press("Enter");
      await page.waitForTimeout(400);
      await expect(then, `after ${wait} ms`).toBeFocused();
      if (wait === 550) break;
      await page.waitForTimeout(700);
      await page.keyboard.press("Enter");                  // meant, and back to where this began
      await expect(first).toBeFocused();
    }
});

test("sharing says that it is done, with the focus on it, until they go on", async ({ page }) => {
  const base = await draft(page), said = page.getByRole("status").filter({ hasText: "Shared. Reviewers can see this review now." });
  await page.goto(base);
  await page.getByRole("button", { name: "Share with reviewers" }).click();
  await expect(page.getByRole("button", { name: "Not yet" })).toBeFocused();                                // there is no way back from the other
  await page.getByRole("button", { name: "Share anyway" }).click();
  await expect(said).toBeFocused();
  await expect(page.locator("#sl-list")).toHaveText("What was wrong or needed");
  await next(page).click();
  await tabs(page).getByRole("link", { name: "Overview" }).click();
  await expect(page.locator(".sl-about h1")).toBeVisible();
  await expect(said).toHaveCount(0);
  await page.goto(base);
  await expect(page.locator(".sl-about h1")).toBeVisible();
  await expect(said).toHaveCount(0);
});

/** The review as it is while its explanation is being made: `told` is what the creator hears of that. */
async function making(page: Page, base: string, told: () => object, state = "making") {
  await page.route(/\/api\/reviews\/\d+$/, async (r) => {
    const res = await r.fetch(), j = await res.json();
    await r.fulfill({ response: res, json: { ...j, guided: { state, why: "", scenes: "none", read: false, kept: false } } });
  });
  await page.route(/\/slides$/, (r) => r.fulfill({ status: 404, json: { detail: "none" } }));
  await page.route("**/making", (r) => r.fulfill({ json: told() }));
  await page.goto(base);
}
const ASKS = [{ cl: 101, about: "trigger", text: "What made you change the uart now?", said: "" }, { cl: 103, about: "noticed", text: "Who noticed it?", said: "" }];

test("sharing while it is being made asks for the reasons that are missing, and says there that it is done", async ({ page }) => {
  const base = await draft(page);
  await making(page, base, () => ({ step: "chapters", done: 1, of: 4, asks: ASKS }));
  const panel = page.getByRole("region", { name: "The explanation" });
  await expect(panel).toContainText("2 reasons are missing.");
  await panel.getByRole("button", { name: "Share with reviewers" }).click();
  await expect(panel.getByRole("group", { name: "Share it as it is?" })).toContainText("Still open: 2 reasons missing.");
  await seen(page);
  await panel.getByRole("button", { name: "Share anyway" }).click();
  await expect(panel.getByText("Shared. Reviewers can see the changes now, and the explanation when it is ready.")).toBeFocused();
});

test("a reason that starts the explanation again says so", async ({ page }) => {
  const base = await draft(page);
  let told: object = { step: "chapters", done: 0, of: 4, asks: ASKS };
  await making(page, base, () => told);
  await page.route("**/reasons/*", (r) => { told = { step: "", done: 0, of: 0, asks: ASKS }; return r.fulfill({ status: 202, json: { cl: 101, kind: "trigger", about: "", text: "", by: "demo", at: "", queued: true } }); });
  const panel = page.getByRole("region", { name: "The explanation" });
  await panel.getByLabel("CL 101: What made you change the uart now?").fill("A customer lost log lines.");
  await panel.getByRole("button", { name: "Post the reason" }).click();
  await expect(panel.getByRole("status")).toContainText("Starting again with your reason.");
  told = { step: "points", done: 0, of: 0, asks: ASKS };
  await expect(panel.getByRole("status")).toHaveText("Looking for what could go wrong");
});

test("the box stays where it is when the explanation comes while they write", async ({ page }) => {
  const base = await draft(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto("about:blank");
    await making(page, base, () => ({ step: "chapters", done: 1, of: 4, asks: ASKS }));
    const words = page.getByLabel("CL 101: What made you change the uart now?");
    await words.fill("Half a sentence");
    const was = (await words.boundingBox())!.y;
    await page.unroute(/\/api\/reviews\/\d+$/);
    await page.unroute(/\/slides$/);
    await expect(page.getByRole("button", { name: "Show it" })).toBeVisible({ timeout: 20_000 });
    expect((await words.boundingBox())!.y, `at ${size.width}`).toBe(was);
  }
});

test("a draft whose last run was without AI can be shared from its page", async ({ page }) => {
  const base = await draft(page);
  await page.route(/\/api\/reviews\/\d+$/, async (r) => {
    const res = await r.fetch(), j = await res.json();
    await r.fulfill({ response: res, json: { ...j, mode: "changes", guided: { state: "off", why: "", scenes: "none", read: false, kept: false } } });
  });
  await page.route(/\/slides$/, (r) => r.fulfill({ status: 404, json: { detail: "none" } }));
  await page.goto(base);
  await page.getByRole("button", { name: "Share with reviewers" }).click();
  await expect(page.getByText("Shared. Reviewers can see this review now.")).toBeFocused();
  expect((await (await page.request.get(api(base))).json()).review.shared_at).not.toBeNull();
});

test("a refusal is in sight wherever the button stands, and moves no button", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => {
    if (v.role !== "creator") return;
    const m = v.batches[0].more!, r = m.rows[0].rows[0];
    m.rows = [{ label: "Hazard", at: "", text: "", shown: 30, rows: Array.from({ length: 30 }, (_, i) => ({ ...r, check: `hazard|${i}`, text: `Place ${i} may go wrong` })) }];
  });
  await page.route(/\/(checks\/(un)?marks?|points\/[^/]+)$/, (r) => (r.request().method() === "GET" ? r.fallback() : r.fulfill({ status: 503, json: { detail: "Not now" } })));
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto("about:blank");
    await page.goto(`${base}/b/1#more`);
    await press(page, /^All look fine/).click();
    await expect(foot(page).getByRole("alert")).toHaveText("Not now");
    await expect(foot(page).getByRole("alert")).toBeInViewport({ ratio: 1 });
    await page.goto("about:blank");
    await page.goto(`${base}/b/1`);
    const at = async () => JSON.stringify(await press(page, "I’ll fix it").boundingBox()), was = await at();
    await press(page, "I’ll fix it").click();
    await expect(foot(page).getByRole("alert")).toHaveText("Not now");
    expect(await at(), `at ${size.width}`).toBe(was);
    expect(await inSight(foot(page).getByRole("alert"), card(page))).toBe(true);
  }
});

test("a server that is away is told in words, with nothing lost", async ({ page }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  await page.route("**/points/*", (r) => r.abort());
  await press(page, "Fine as it is").click();
  await expect(foot(page).getByRole("alert")).toHaveText("The server can’t be reached. Nothing was lost; try again.");
});

test("the buttons stay in one row of their place, whatever became of the point", async ({ page }) => {
  const row = async () => { const all = await foot(page).locator(".sl-acts").boundingBox(); return [Math.round(all!.y), Math.round(all!.height)]; };
  for (const size of SIZES) {
    await page.setViewportSize(size);
    const base = await draft(page);                        // nothing was said of it before
    await page.goto(`${base}/b/1`);
    const was = await row();
    await press(page, "Fine as it is").click();
    await expect(became(page)).toHaveText("Fine as it is");
    expect(await row(), `fine at ${size.width}`).toEqual(was);
    await press(page, "Say why").click();
    await page.getByLabel("Why is it fine?").fill("Nobody resends it.");
    await press(page, "Save").click();
    await expect(press(page, "Change why")).toBeVisible();
    expect(await row(), `why at ${size.width}`).toEqual(was);
    await seen(page);
    await press(page, "Undo").click();
    await expect(press(page, "I’ll fix it")).toBeVisible();
    // the sentence is kept: it stands in the box when the point is called fine again
    await seen(page);
    await press(page, "Fine as it is").click();
    await expect(page.getByLabel("Why is it fine?")).toHaveValue("Nobody resends it.");
    await press(page, "Save").click();
    await expect(became(page)).toHaveText("Fine as it is");
    await expect(card(page).locator("blockquote")).toContainText("Nobody resends it.");
  }
});

test("the question stands over the buttons however long the texts are, and an edge tells that there is more", async ({ page }) => {
  const base = await draft(page), long = (s: string) => `${s} `.repeat(20).slice(0, 219).trim();
  let on = true;
  await slides(page, (v) => { if (on && v.role === "creator") Object.assign(v.batches[0].points![0], { what: long("The write returns before a byte."), hit: long("The caller has lost its text."), ask: `${long("Should the caller get it back")}?` }); });
  for (const size of SIZES) {
    await page.setViewportSize(size);
    on = true;
    await page.goto("about:blank");
    await page.goto(`${base}/b/1`);
    const ask = card(page).locator(".sl-does"), text = card(page).locator(".sl-cardin");
    await expect(ask).toBeInViewport({ ratio: 1 });
    expect(await inSight(ask, card(page)), `at ${size.width}`).toBe(true);
    if (await text.evaluate((e) => e.scrollHeight === e.clientHeight)) { expect(size.width).toBe(1440); continue; }                 // there it has room for all
    await expect(text).toHaveAttribute("data-more", "down");
    expect(await text.evaluate((e) => getComputedStyle(e).maskImage)).toContain("gradient");
    await text.evaluate((e) => { e.scrollTop = e.scrollHeight; });
    await expect(text).toHaveAttribute("data-more", "up");
    expect(await fits(page)).toEqual([]);
    on = false;
    await page.goto("about:blank");
    await page.goto(`${base}/b/1`);
    await expect(ask).toBeInViewport({ ratio: 1 });
    await expect(text).not.toHaveAttribute("data-more", /./);                                                  // as long as they are meant to be
  }
});

test("places are counted once, in the same words at the card, its foot, its row, the tab and the overview", async ({ page }) => {
  const base = await draft(page), words = "3 to look over, 1 only to know";
  await page.goto(`${base}/b/1#more`);
  await expect(card(page).locator("header b")).toHaveText(`Other places: ${words}`);
  await expect(foot(page)).toHaveText(words);
  await expect(page.locator(".sl-items [aria-current]")).toHaveText(`Other places: ${words}`);
  await expect(tabs(page).getByRole("link", { name: /Long writes refused/ })).toHaveAttribute("title", new RegExp(words));
  await press(page, /^Looks fine: /).first().click();
  await expect(foot(page)).toHaveText("2 to look over, 1 only to know");
  for (let i = 0; i < 2; i++) { await press(page, /^Looks fine: /).first().click(); await expect(press(page, /^Looks fine: /)).toHaveCount(1 - i); await seen(page); }
  await expect(foot(page)).toHaveText("All looked over, 1 only to know");
  await expect(page.locator(".sl-items [aria-current]")).toHaveText("Other places: all looked over, 1 only to know");
  await page.goto(base);
  await expect(page.locator(".sl-list li.done")).toHaveText(/Other places: all looked over, 1 only to know/);
});

test("the kinds of places are told in plain words, and who looked at them as you", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => {
    if (v.role !== "creator") return;
    const m = v.batches[0].more!, r = m.rows[0].rows[0];
    m.rows = [...m.rows, { label: "Not judged", at: "", text: "", shown: 1, rows: [{ ...r, check: "x|1", text: "A guess" }] }];
    m.unjudged = [{ at: "", finding: "F9", text: "Another guess", path: "", line: null, checks: [], state: "open" }];
  });
  await page.goto(`${base}/b/1#more`);
  await expect(card(page)).toContainText("Another guess");
  const heads = await card(page).locator("h3").allInnerTexts();
  expect(heads.join("\n")).not.toMatch(/Hazard|Unchanged reader|old way/);
  expect(heads.filter((h) => /judged/i.test(h)).map((h) => h.replace(/\s*All look fine/, ""))).toEqual(["Not judged by the AI (2)"]);
  await expect(card(page).getByRole("link", { name: "Settle it in Explore: Another guess" })).toHaveText("Settle in Explore");
  await press(page, /^Looks fine: /).first().click();
  await expect(card(page).getByText("Looks fine to you")).toBeVisible();
});

test("the legend's yellow is yellow in both themes", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => { if (v.role === "creator") v.batches[0].points = v.batches[0].points!.filter((p) => p.kind === "check"); });
  await page.goto(base);
  await expect(page.locator(".sl-map")).toContainText("Yellow: to check.");
  for (const theme of ["light", "dark"]) {
    const [r, g, b] = await page.evaluate((t) => { document.documentElement.dataset.theme = t; return getComputedStyle(document.querySelector(".sl-sys i.check")!).backgroundColor.match(/\d+/g)!.map(Number); }, theme);
    expect(r > 200 && g > 160 && b < 90, `${theme}: ${r} ${g} ${b}`).toBe(true);
  }
});

test("a point that the reviewers were asked about says that the comment stays, and leads to it", async ({ page }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  await press(page, "More for this point").click();
  await page.getByRole("menuitem", { name: "Ask the reviewers" }).click();
  await page.getByLabel("What do you want to ask?").fill("Would you want it back?");
  await press(page, "Ask the reviewers").click();
  await expect(foot(page)).toContainText("If you undo this, your comment stays.");
  await code(page).evaluate((e) => { e.dispatchEvent(new WheelEvent("wheel")); e.scrollTo(0, e.scrollHeight); });
  await foot(page).getByRole("button", { name: "your comment" }).click();
  await expect(page.locator(".sl-scroll .thread")).toBeInViewport();
  await press(page, "Undo").click();
  await expect(press(page, "I’ll fix it")).toBeVisible();
  await expect(page.locator(".sl-scroll .thread")).toContainText("Would you want it back?");
});

test("a new explanation is offered when it is there, not while it is being written", async ({ page }) => {
  const base = await draft(page);
  let making = false;
  await page.route(/\/api\/reviews\/\d+$/, async (r) => {
    const res = await r.fetch(), j = await res.json();
    await r.fulfill({ response: res, json: making ? { ...j, guided: { ...j.guided, state: "making", kept: false, why: "" } } : j });
  });
  await slides(page, (v) => { if (making) v.notes = ["A new explanation is being written. Until it is ready, this is the one before."]; });
  await page.goto(`${base}/b/1`);
  await expect(card(page)).toBeVisible();
  making = true;
  const read = page.waitForResponse((r) => /\/slides$/.test(r.url()));
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));                                      // as when they come back to the window
  await read;
  await expect(page.locator(".gd-state")).toContainText("A new explanation is being written.");
  await page.waitForTimeout(500);
  await expect(page.getByRole("button", { name: /Show it/ })).toHaveCount(0);
});

test("a reason is said to stand in the issue, also once a new explanation has it", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base))[2];
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await card(page).locator("textarea").fill("A customer lost log lines.");
  await press(page, "Post the reason").click();
  await expect(page.getByRole("button", { name: /Show it/ })).toBeVisible({ timeout: 60_000 });
  await expect(card(page).locator("blockquote")).toContainText("It stands in the issue.");
});

test.describe("in another time zone", () => {
  test.use({ timezoneId: "Pacific/Kiritimati" });
  test("the day of sharing is the reader's own", async ({ page }) => {
    const base = await draft(page);
    await page.route(/\/api\/reviews\/\d+$/, async (r) => {
      const res = await r.fetch(), j = await res.json();
      await r.fulfill({ response: res, json: { ...j, review: { ...j.review, shared_at: "2026-12-28T20:15:00+00:00" } } });
    });
    await page.goto(`${base}?side=points`);
    await expect(page.locator(".sl-foot")).toContainText("Shared with reviewers on 2026-12-29.");
  });
});

test("an address of a comment on a point leads to it after sharing too", async ({ page }) => {
  const base = await draft(page), reason = (await own(page, base))[2], b = (await view(page, base)).batches[0];
  const { id } = await (await page.request.post(api(base, "/comments"), { data: { body: "@tortoise Who reads it?", anchor_kind: "point", anchor: { key: reason.key, title: b.title, text: reason.title } } })).json();
  await page.request.post(api(base, "/share"));
  await page.goto(`${base}/b/1#comment-${id}`);
  await expect(card(page).locator(".gd-said")).toContainText("Who reads it?");
});

test("comments that the server couldn't give for the reviewers' side are asked for again, and until then said to be on their way", async ({ page }) => {
  const base = await draft(page);
  const seenBy = await (await page.request.post(api(base, "/comments"), { data: { body: "For all.", anchor_kind: "review", anchor: {} } })).json();
  let fails = 1;
  await page.route(/\/comments\?as=reviewer$/, (r) => (fails-- > 0 ? r.fulfill({ status: 503, json: { detail: "Not now" } }) : r.fallback()));
  await page.goto(`${base}?side=reviewers#comments`);
  await expect(page.locator(".sl-comments")).toContainText("The comments are on their way.");
  await expect(page.locator(".sl-comments")).toContainText("For all.", { timeout: 15_000 });
  await expect(page.locator(".sl-comments")).not.toContainText("on their way");
  fails = 1;
  await page.goto("about:blank");
  await page.goto(`${base}?side=reviewers#comment-${seenBy.id}`);
  await expect(page.locator(".sl-comments")).toContainText("For all.", { timeout: 15_000 });
});

test("Explore hears of a point whose checks stand with another one", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => { if (v.role === "creator") v.batches[0].points![0].checks = []; });
  await page.goto(`${base}/explore`);
  await expect(page.locator(".ws-progress")).toBeVisible();
  await page.getByRole("link", { name: "Guided read" }).click();
  await tabs(page).getByRole("link", { name: /Long writes refused/ }).click();
  const asked = page.waitForRequest((r) => r.method() === "GET" && r.url().endsWith("/checks/marks"), { timeout: 5000 });
  await press(page, "Fine as it is").click();
  await asked;
});

test("a batch that nobody could explain isn't called settled", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => { if (v.role === "creator") Object.assign(v.batches[3], { issue: null, solution: null, points: [], more: null }); });
  await page.goto(base);
  const tab = tabs(page).getByRole("link", { name: new RegExp(SHORTS[3]) });
  await expect(tab).toBeVisible();
  await expect(tab).not.toContainText("settled");
  await expect(page.locator(".sl-sys i.ok")).toHaveCount(0);
});

// ------------------------------------------------------------------ the call stack where nothing plays
test("beside a point the split shows how the code reaches the function of its first line, and a name leads there", async ({ page }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  await expect(stack(page).locator(".sl-frame.here")).toContainText("uart_send");
  await expect(stack(page).locator(".sl-frame.here")).toContainText("uart.c:18");
  await expect(stack(page)).toContainText(/logger_write\s*logger\.c:\d+\s*or\s*logger_flush/);
  await expect(stack(page)).not.toContainText("No line runs yet");
  await asksWho(page).click();
  await expect(page.locator(".sl-who")).toContainText("known to call uart_send()");
  await page.locator(".sl-who").getByRole("button", { name: /logger_write/ }).click();
  await expect(marked(page)).toHaveAttribute("data-key", /logger/);
  await expect(marked(page)).toBeInViewport();
  await expect(stack(page).locator(".sl-frame.here")).toContainText("uart_send");                          // it stays with the point
  for (const size of SIZES) { await page.setViewportSize(size); expect(await fits(page)).toEqual([]); }
});

test("a reader without an animation sees how the function they read is reached; scrolling to another moves only that", async ({ page }) => {
  await page.setViewportSize(SIZES[0]);                    // on a larger one there is nothing to scroll in this batch
  await page.goto(`${await review(page)}/b/3#solution`);
  await expect(stack(page)).toBeVisible();
  await expect.poll(() => code(page).evaluate((e) => e.scrollHeight - e.clientHeight)).toBeGreaterThan(60);        // the code is there
  const at = async () => JSON.stringify([await code(page).boundingBox(), await stack(page).boundingBox()]), was = await at(), names = new Set<string>();
  for (let y = 0; y < 3000; y += 60) {
    const [top, most] = await code(page).evaluate((e, y) => { e.dispatchEvent(new WheelEvent("wheel")); e.scrollTop = y; return [e.scrollTop, e.scrollHeight - e.clientHeight]; }, y);
    await page.waitForTimeout(40);
    names.add(await stack(page).innerText());
    expect(await code(page).evaluate((e) => e.scrollTop)).toBe(top);
    expect(await at()).toBe(was);
    if (top >= most - 1) break;
  }
  expect(names.size).toBeGreaterThan(1);
});

test("a change that is in no function has no split", async ({ page }) => {
  const base = await review(page);
  await slides(page, (v) => { for (const f of Object.values(v.files)) f.functions = []; });
  await page.route("**/api/reviews/*/callers", (r) => r.fulfill({ json: { functions: [], included: {} } }));
  await page.route("**/api/reviews/*/file?*", async (r) => { const res = await r.fetch(), j = await res.json(); await r.fulfill({ response: res, json: { ...j, functions: [] } }); });
  await page.goto(`${base}/b/1#solution`);
  await expect(page.locator(".gd-line").first()).toBeVisible();
  await expect(stack(page)).toHaveCount(0);
  await expect(page.locator(".sl-split")).toHaveCount(0);
});
