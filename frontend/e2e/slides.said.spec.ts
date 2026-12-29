import { expect, type Locator, type Page } from "@playwright/test";
import { contrast, GUIDED, login, seen } from "./helpers";
import { animated, back, change, code, COMMENTS, fits, forget, next, review, SHORTS, SIZES, slides, stack, tabs, test, theme, topic } from "./slides.helpers";

/** Talking in the code and under a topic: what one has just done is in sight, asking the AI is at hand, and nothing is lost by a slip. */

test.use({ baseURL: GUIDED, viewport: SIZES[0] });
test.beforeEach(async ({ page }) => { await forget(page); });
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); await forget(page); });

const UART = "//fixture/driver/uart.c";
const line = (page: Page, n: number) => page.locator(`.gd-line[data-new="${n}"]`).first();
const lineBox = (page: Page) => page.locator(".gd-thread .gd-box");
const thread = (page: Page, text: string) => page.locator(".thread").filter({ hasText: text });
const button = (at: Page | Locator, name: string) => at.getByRole("button", { name, exact: true });
const refocus = (page: Page) => page.evaluate(() => window.dispatchEvent(new Event("focus")));
const api = (base: string, rest = "") => `/api${base.replace("/r/", "/reviews/")}${rest}`;
async function say(page: Page, base: string, anchor_kind: string, anchor: object, body: string, parent_id?: number): Promise<number> {
  return (await (await page.request.post(api(base, "/comments"), { data: { body, anchor_kind, anchor, parent_id } })).json()).id;
}
const on = (n: number) => ({ path: UART, side: "new", line: n });
/** Every pixel row of it can be seen: in the panel it scrolls in, below the header that stays there. */
const wholly = (at: Locator) => at.first().evaluate((el) => {
  let box = el.parentElement!;
  while (!/auto|scroll/.test(getComputedStyle(box).overflowY)) box = box.parentElement!;
  const b = box.getBoundingClientRect(), e = el.getBoundingClientRect(), head = box.querySelector(".sl-head")?.getBoundingClientRect().height ?? 0;
  return e.height > 0 && e.top >= b.top + head - 1 && e.bottom <= b.bottom + 1;
});
/** The answer of the AI stays "thinking" until `ready`, so that a test says when it comes. */
async function slowly(page: Page) {
  const now = { ready: false };
  await page.route(COMMENTS, async (r) => {
    if (r.request().method() !== "GET") return r.fallback();
    const res = await r.fetch(), all = await res.json();
    if (!now.ready) for (const c of all) if (c.author === "tortoise") Object.assign(c, { body: "thinking…", ai_meta: { ...c.ai_meta, pending: true, read: [] } });
    await r.fulfill({ response: res, json: all });
  });
  return now;
}
const answered = async (page: Page, base: string) => expect.poll(async () => {
  const all = await (await page.request.get(api(base, "/comments"))).json();
  return all.some((c: any) => c.author === "tortoise" && !c.ai_meta?.pending);
}, { timeout: 20_000 }).toBe(true);

test("a line's box has Ask AI, which makes a question of what was written, as under a topic", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await line(page, 18).click();
  const box = lineBox(page);
  await box.locator("textarea").fill("Who reads this?");
  await button(box, "Ask AI").click();
  await expect(box.locator("textarea")).toHaveValue("Who reads this?");
  await expect(box.locator("textarea")).toBeFocused();
  await expect(box).toContainText("Everyone in this review sees the question and the answer.");
  await expect(button(stack(page), "Who calls it?")).toBeVisible();
  await expect(button(box, "Who calls it?")).toHaveCount(0);                       // it is offered under the code
  await expect.poll(() => wholly(box.locator("form"))).toBe(true);
  await button(box, "Comment instead").click();                                    // the same button takes it back
  await expect(button(box, "Comment")).toBeVisible();
  await button(box, "Ask AI").click();
  await button(box, "Ask").click();
  await expect(thread(page, "@tortoise Who reads this?")).toBeVisible();
  await expect(change(page).locator(".comment.ai:not(.pending) .comment-body")).toBeVisible({ timeout: 20_000 });
});

for (const size of SIZES)
  test(`the people and the AI that "@" offers can all be seen and picked, at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await slides(page, animated);
    const base = await review(page);
    for (const n of [14, 16, 18]) await say(page, base, "line", on(n), "Here too.");
    await page.goto(`${base}/b/1#solution`);
    if (size.width < 500) await button(page, "Code").click();
    for (const n of [16, 18, 20]) {
      await line(page, n).click();
      const box = lineBox(page);
      await box.locator("textarea").pressSequentially("Ask @");
      const menu = page.getByRole("listbox", { name: "Mention" });
      await expect(menu).toBeVisible();
      expect(await menu.evaluate((el) => [el, ...el.children].map((e) => {
        const b = e.getBoundingClientRect(), hit = document.elementFromPoint(b.left + b.width / 2, b.top + (e === el ? 2 : b.height / 2));
        return b.left >= 0 && b.right <= innerWidth && b.top >= 0 && b.bottom <= innerHeight && el.contains(hit);
      })), `line ${n}`).not.toContain(false);
      await menu.getByRole("option").first().click();
      await expect(box.locator("textarea")).toHaveValue(/^Ask @tortoise /);
      await button(box, "Discard").click();
    }
    expect(await fits(page)).toEqual([]);
  });

test("what was posted, its answer and an edit are in sight in the small panel, and Next, Back and Play stay", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page), now = await slowly(page);
  await page.goto(`${base}/b/1#solution`);
  const places = async () => Promise.all([".sl-next", ".sl-back", ".sl-play"].map((s) => page.locator(s).boundingBox())), were = await places();
  for (const n of [18, 20]) {
    await line(page, n).click();
    await lineBox(page).locator("textarea").fill(`Of line ${n}`);
    await button(lineBox(page), "Comment").click();
    await expect(lineBox(page)).toHaveCount(0);
    await expect.poll(() => wholly(thread(page, `Of line ${n}`)), `line ${n}`).toBe(true);
  }
  await button(thread(page, "Of line 20"), "edit").click();
  const edit = thread(page, "tortoise").or(page.locator(".thread", { has: button(page, "Save") })).first();
  await expect(edit.locator("textarea")).toBeFocused();
  expect(await edit.locator("textarea").evaluate((el: HTMLTextAreaElement) => el.selectionStart)).toBe("Of line 20".length);
  await expect.poll(() => wholly(button(page, "Save"))).toBe(true);
  await expect.poll(() => wholly(edit.locator("textarea"))).toBe(true);
  await page.keyboard.type(", edited");
  await page.keyboard.press("Control+Enter");
  await expect(thread(page, "Of line 20, edited")).toBeVisible();

  await line(page, 21).click();
  await button(lineBox(page), "Ask AI").click();
  await lineBox(page).locator("textarea").fill("Who reads this?");
  await page.keyboard.press("Control+Enter");
  const ai = page.locator(".comment.ai");
  await expect(ai).toContainText("thinking");
  await expect.poll(() => wholly(ai)).toBe(true);
  await answered(page, base);
  now.ready = true;
  await refocus(page);
  await expect(page.locator(".comment.ai:not(.pending)")).toBeVisible();
  await expect.poll(() => wholly(ai)).toBe(true);
  expect(await places()).toEqual(were);
  expect(await fits(page)).toEqual([]);
});

test("an answer moves nothing for whoever scrolled on, is writing, or didn't ask", async ({ page, browser }) => {
  await slides(page, animated);
  const base = await review(page), scroll = () => code(page).evaluate((el) => Math.round(el.scrollTop));
  const now = await slowly(page);
  let long = "";
  await page.route(COMMENTS, async (r) => {
    if (r.request().method() !== "GET" || !long) return r.fallback();
    const res = await r.fetch(), all = await res.json();
    for (const c of all) if (c.author === "tortoise") c.body = long;
    await r.fulfill({ response: res, json: all });
  });
  await page.goto(`${base}/b/1#solution`);
  const ask = async (n: number) => {
    await line(page, n).click();
    await button(lineBox(page), "Ask AI").click();
    await lineBox(page).locator("textarea").fill("Who reads this?");
    await page.keyboard.press("Control+Enter");
    await expect(page.locator(".comment.ai.pending")).toBeVisible();
    await expect(lineBox(page)).toHaveCount(0);
    await answered(page, base);
  };
  const comes = async () => { now.ready = true; await refocus(page); await expect(page.locator(".comment.ai")).toHaveCount(1); await expect(page.locator(".comment.ai.pending")).toHaveCount(0); };
  await ask(20);
  await code(page).hover();
  await page.mouse.wheel(0, -2000);
  await expect.poll(scroll).toBe(0);
  await comes();
  await page.waitForTimeout(200);
  expect(await scroll()).toBe(0);

  await forget(page);
  now.ready = false;
  await page.goto(`${base}/b/1#solution`);
  await ask(20);
  await line(page, 22).click();
  await lineBox(page).locator("textarea").fill("Meanwhile");
  const was = (await lineBox(page).boundingBox())!.y;
  await comes();
  await page.waitForTimeout(200);
  expect(Math.abs((await lineBox(page).boundingBox())!.y - was)).toBeLessThan(2);    // what is written stays where it is, though the answer above it is longer

  await button(lineBox(page), "Discard").click();
  await forget(page);
  now.ready = false;
  await page.goto(`${base}/b/1#solution`);
  await ask(20);
  const stood = await scroll();
  await button(page.locator(".sl-topic.open"), "Comment").click();                 // written elsewhere: the panel is as the question left it
  await page.locator(".sl-topic.open .gd-box textarea").fill("Meanwhile");
  long = "It is read by the logger. ".repeat(60);
  await comes();
  await page.waitForTimeout(200);
  expect(await wholly(page.locator(".comment.ai")), "the answer is longer than what can be seen of it").toBe(false);
  expect(await scroll()).toBe(stood);
  long = "";

  await forget(page);
  now.ready = true;
  await page.goto(`${base}/b/1#solution`);
  await expect(line(page, 14)).toBeVisible();
  const ana = await (await browser.newContext({ baseURL: GUIDED })).newPage();
  await login(ana, "ana");
  await code(page).hover();
  await page.mouse.wheel(0, 2000);
  await page.waitForTimeout(100);
  const seen = await page.locator(".gd-line").last().evaluate((el) => el.getBoundingClientRect().top);
  await say(ana, base, "line", on(14), "@tortoise is this one read?");
  await answered(page, base);
  await refocus(page);
  await expect(page.locator(".comment.ai:not(.pending)")).toHaveCount(1);
  await page.waitForTimeout(200);
  expect(Math.abs(await page.locator(".gd-line").last().evaluate((el) => el.getBoundingClientRect().top) - seen)).toBeLessThan(2);
  await ana.context().close();
});

test("a comment being sent is locked, also after Next and Back, and is posted once", async ({ page }) => {
  const base = await review(page);
  let posts = 0, go = () => { /* set below */ };
  const held = new Promise<void>((done) => { go = done; });
  await page.route(COMMENTS, async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    posts++;
    await held;
    await r.fallback();
  });
  await page.goto(`${base}/b/1#solution`);
  await line(page, 18).click();
  await lineBox(page).locator("textarea").fill("Why two?");
  await button(lineBox(page), "Comment").click();
  await next(page).click();
  await expect(tabs(page).getByRole("link", { name: SHORTS[1] })).toHaveAttribute("aria-current", "page");
  await back(page).click();
  await expect(lineBox(page).locator("textarea")).toHaveValue("Why two?");
  await expect(button(lineBox(page), "Sending…")).toBeDisabled();
  await expect(lineBox(page).locator("textarea")).not.toBeEditable();
  go();
  await expect(thread(page, "Why two?")).toHaveCount(1);
  await expect(lineBox(page)).toHaveCount(0);
  expect(posts).toBe(1);
});

test("a slide with three comments is calm: Reply opens a box, a resolved one is a line, and one frame marks the one that was jumped to", async ({ page }) => {
  const base = await review(page), one = await say(page, base, "line", on(17), "Why one?"), nit = await say(page, base, "line", on(18), "Nit: naming");
  await say(page, base, "line", on(18), "A better name is refused_writes.", nit);
  await say(page, base, "line", on(20), "Good.");
  await page.request.patch(`/api/comments/${nit}`, { data: { resolved: true } });
  await page.goto(`${base}/b/1#solution`);
  const first = thread(page, "Why one?"), folded = page.getByRole("button", { name: /^Resolved: demo, Nit: naming/ });
  await expect(first).toBeVisible();
  await expect(page.locator(".thread textarea")).toHaveCount(0);
  await expect(folded).toHaveAttribute("aria-expanded", "false");
  expect((await page.locator(".thread", { has: folded }).boundingBox())!.height).toBeLessThan(36);
  await expect(page.getByText("A better name is refused_writes.")).toHaveCount(0);
  await folded.click();
  await expect(page.getByText("A better name is refused_writes.")).toBeVisible();
  await expect(button(page.locator(".thread", { has: folded }), "Reopen")).toBeVisible();
  await folded.click();

  await button(first, "Reply").click();
  await expect(first.getByPlaceholder("Reply…")).toBeFocused();
  await button(first, "Cancel").click();
  await expect(button(first, "Reply")).toBeFocused();
  await button(first, "Reply").click();
  await page.keyboard.type("Since one is refused.");
  await page.keyboard.press("Control+Enter");
  await expect(first).toContainText("Since one is refused.");
  await expect(first.locator("textarea")).toHaveCount(0);
  await expect(button(first, "Reply")).toBeFocused();

  await page.goto("about:blank");
  await page.goto(`${base}#comment-${nit}`);                                      // an address that leads to a resolved one opens it
  await expect(page.getByText("A better name is refused_writes.")).toBeVisible();
  await page.goto("about:blank");
  await page.goto(`${base}#comment-${one}`);
  await page.keyboard.press("Shift");                                              // the keyboard is in use: what has the focus has a ring
  const at = page.locator(`[data-comment="${one}"]`).first();
  await expect(at).toBeFocused();
  expect(await at.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe("none");
  await expect(topic(page)).toBeVisible();
});

test("delete asks when answers or another person's words would go, and offers Undo for one's own", async ({ page }) => {
  const base = await review(page, "ana"), theirs = await say(page, base, "line", on(18), "Why two?");
  await say(page, base, "line", on(20), "A slip.");
  await login(page, "demo");
  await say(page, base, "line", on(18), "Since one is refused.", theirs);
  await say(page, base, "line", on(17), "My own.");
  await page.goto(`${base}/b/1#solution`);
  const all = async () => (await (await page.request.get(api(base, "/comments"))).json()).map((c: any) => c.body);
  const asks = page.getByRole("group", { name: /^Delete/ });
  await button(thread(page, "Why two?").locator(".comment").first(), "delete").click();
  await expect(asks).toContainText("Delete ana's comment and 1 answer?");
  await button(asks, "Keep").click();
  await expect(asks).toHaveCount(0);
  await button(thread(page, "A slip."), "delete").click();
  await expect(asks).toContainText("Delete ana's comment?");
  await page.keyboard.press("Escape");
  await expect(asks).toHaveCount(0);
  expect(await all()).toHaveLength(4);
  await button(thread(page, "A slip."), "delete").click();
  await button(asks, "Delete").click();
  await expect(thread(page, "A slip.")).toHaveCount(0);

  await button(thread(page, "My own."), "delete").click();                         // nothing of anybody else's goes: no question
  await expect(thread(page, "My own.")).toHaveCount(0);
  expect(await all()).not.toContain("My own.");
  const note = page.getByRole("status").filter({ hasText: "Comment deleted" });
  await expect(note).toBeVisible();
  expect(await fits(page)).toEqual([]);
  await button(note, "Undo").click();
  await expect(thread(page, "My own.")).toBeVisible();
  await expect(note).toHaveCount(0);
  const mine = await say(page, base, "review", {}, "Mine, with an answer.");
  await say(page, base, "review", {}, "The answer.", mine);
  await page.goto(`${base}#comments`);
  await button(thread(page, "Mine, with an answer.").locator(".comment").first(), "delete").click();
  await expect(asks).toContainText("Delete this and 1 answer?");
  await button(asks, "Delete").click();
  await expect(thread(page, "Mine, with an answer.")).toHaveCount(0);
});


const every = async (page: Page, base: string): Promise<{ id: number; body: string; resolved: boolean; parent_id: number | null }[]> => (await page.request.get(api(base, "/comments"))).json();
const note = (page: Page) => page.getByRole("status").filter({ hasText: /Comment deleted|back/ });

test("a comment that is brought back is folded, though the list came before it was resolved again", async ({ page }) => {
  const base = await review(page), id = await say(page, base, "line", on(18), "Settled.");
  await page.request.patch(`/api/comments/${id}`, { data: { resolved: true } });
  await page.goto(`${base}/b/1#solution`);
  const folded = page.getByRole("button", { name: /^Resolved: demo, Settled\./ });
  await expect(folded).toBeVisible();
  await page.waitForLoadState("networkidle");
  let posted = () => { /* set at once */ }, seen = () => { /* and this */ }, lists = 0;
  const anew = new Promise<void>((done) => { posted = done; }), between = new Promise<void>((done) => { seen = done; });
  await page.route("**/api/comments/*", async (r) => {
    if (r.request().method() === "PATCH") await between;   // until the page has drawn it as it was made
    await r.fallback();
  });
  await page.route(/\/comments\?as=reviewer$/, async (r) => {
    if (++lists > 1) await anew;                            // asked for after the deletion, and answered late
    await r.fallback();
  });
  page.on("response", (r) => { if (r.request().method() === "POST" && r.url().endsWith("/comments")) posted(); });
  await folded.click();
  await button(thread(page, "Settled."), "delete").click();
  await expect(folded).toHaveCount(0);
  await expect.poll(() => lists).toBe(2);
  await page.exposeFunction("drawn", seen);
  await page.evaluate(() => new MutationObserver((_, o) => { if (document.querySelector(".thread:not(.resolved)")) { o.disconnect(); (window as any).drawn(); } }).observe(document.body, { childList: true, subtree: true }));
  await button(note(page), "Undo").click();
  await expect(folded).toHaveCount(1);
  await expect(thread(page, "Settled.")).toHaveClass(/folded/);
});

test("a comment that was brought back and is opened again stays as it is when the reader resolves it", async ({ page }) => {
  const base = await review(page), id = await say(page, base, "line", on(18), "Settled.");
  await page.request.patch(`/api/comments/${id}`, { data: { resolved: true } });
  await page.goto(`${base}/b/1#solution`);
  const folded = page.getByRole("button", { name: /^Resolved: demo, Settled\./ }), it = thread(page, "Settled.");
  await folded.click();
  await button(it, "delete").click();
  await expect(folded).toHaveCount(0);
  await button(note(page), "Undo").click();
  await expect(it).toHaveClass(/folded/);
  const back = (await every(page, base)).find((c) => c.body === "Settled.")!.id;
  await page.request.patch(`/api/comments/${back}`, { data: { resolved: false } });           // by somebody else
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await button(it, "Resolve").click();
  await expect(button(it, "Reopen")).toBeVisible();
  await expect(folded).toHaveCount(0);
});

test("Undo brings a resolved comment back resolved, and one that fails half way goes on where it was", async ({ page }) => {
  const base = await review(page), id = await say(page, base, "line", on(18), "Settled.");
  await page.request.patch(`/api/comments/${id}`, { data: { resolved: true } });
  await page.goto(`${base}/b/1#solution`);
  const folded = page.getByRole("button", { name: /^Resolved: demo, Settled\./ });
  const fail = { patch: false, list: false };
  await page.route("**/api/comments/*", (r) => (r.request().method() === "PATCH" && fail.patch ? r.fulfill({ status: 503, json: { detail: "Not now" } }) : r.fallback()));
  await page.route(COMMENTS, (r) => (r.request().method() === "GET" && fail.list ? r.fulfill({ status: 503, json: { detail: "Not now" } }) : r.fallback()));
  const drop = async () => {
    await folded.click();
    await button(thread(page, "Settled."), "delete").click();
    await expect(folded).toHaveCount(0);
  };
  await drop();
  await button(note(page), "Undo").click();
  await expect(folded).toBeVisible();
  expect((await every(page, base)).map((c) => [c.body, c.resolved])).toEqual([["Settled.", true]]);

  await drop();
  fail.patch = true;
  await button(note(page), "Undo").click();
  await expect(note(page)).toContainText("The comment is back, but it could not be resolved.");
  fail.patch = false;
  fail.list = true;
  await button(note(page), "Undo").click();
  await expect(note(page)).toContainText("The comment is back, but the comments could not be reloaded.");
  fail.list = false;
  await button(note(page), "Undo").click();
  await expect(folded).toHaveCount(1);
  await expect(note(page)).toHaveCount(0);
  expect((await every(page, base)).map((c) => [c.body, c.resolved])).toEqual([["Settled.", true]]);       // posted once
});

test("after a delete the focus is on Undo, else on the next comment or the line, and never on the page", async ({ page }) => {
  const base = await review(page, "ana");
  await say(page, base, "line", on(18), "Theirs.");
  await say(page, base, "batch", { key: (await (await page.request.get(api(base, "/slides"))).json()).batches[0].key, title: "", text: "" }, "Of the batch.");
  await login(page, "demo");
  await say(page, base, "line", on(18), "Mine.");
  await page.goto(`${base}/b/1#solution`);
  const has = (what: Locator) => expect(what).toBeFocused();
  const key = async (at: Locator) => { await at.focus(); await page.keyboard.press("Enter"); };
  await key(button(thread(page, "Mine."), "delete"));
  await has(button(note(page), "Undo"));
  await page.keyboard.press("Enter");
  await expect(thread(page, "Mine.")).toBeVisible();
  await has(thread(page, "Mine.").locator(".comment"));

  await key(button(thread(page, "Theirs."), "delete"));                            // no Undo: to the comment after it
  await key(button(page.getByRole("group", { name: /^Delete/ }), "Delete"));
  await expect(thread(page, "Theirs.")).toHaveCount(0);
  await has(thread(page, "Mine.").locator(".comment"));
  const mine = (await every(page, base)).find((c) => c.body === "Mine.")!.id;
  await say(page, base, "line", on(18), "An answer.", mine);
  await refocus(page);
  await expect(thread(page, "An answer.")).toBeVisible();
  await key(button(thread(page, "Mine.").locator(".comment").first(), "delete"));
  await key(button(page.getByRole("group", { name: /^Delete/ }), "Delete"));
  await expect(page.locator(".gd-thread")).toHaveCount(0);
  await has(page.locator('.gd-line[data-new="18"] [data-line]').first());         // the last one there: the line

  await page.goto(`${base}#comments`);
  await say(page, base, "review", {}, "On all.");
  const all = (await every(page, base)).find((c) => c.body === "On all.")!.id;
  await say(page, base, "review", {}, "Its answer.", all);
  await refocus(page);
  await key(button(thread(page, "On all.").locator(".comment").first(), "delete"));
  await key(button(page.getByRole("group", { name: /^Delete/ }), "Delete"));
  await expect(thread(page, "On all.")).toHaveCount(0);
  expect(await page.evaluate(() => document.activeElement !== document.body && !!document.activeElement?.closest(".sl-comments"))).toBe(true);
});

test("an answer that came since is not deleted unasked: it is shown, and the question asked anew", async ({ page }) => {
  const base = await review(page), id = await say(page, base, "line", on(18), "Mine.");
  await page.goto(`${base}/b/1#solution`);
  await expect(thread(page, "Mine.")).toBeVisible();
  await say(page, base, "line", on(18), "Look here first.", id);
  await button(thread(page, "Mine."), "delete").click();
  const asks = page.getByRole("group", { name: /^Delete/ });
  await expect(asks).toContainText("Delete this and 1 answer?");
  await expect(thread(page, "Look here first.")).toContainText("An answer has come that you had not seen.");
  expect(await every(page, base)).toHaveLength(2);
  await say(page, base, "line", on(18), "And here.", id);                          // while it asks
  await button(asks, "Delete").click();
  await expect(asks).toContainText("Delete this and 2 answers?");
  expect(await every(page, base)).toHaveLength(3);
  await seen(page);
  await button(asks, "Delete").click();
  await expect(thread(page, "Mine.")).toHaveCount(0);
  expect(await every(page, base)).toEqual([]);
});

test("a comment that was refused while its box was away says why when the box is back", async ({ page }) => {
  const base = await review(page), root = await say(page, base, "line", on(20), "Good.");
  let go = () => { /* set below */ };
  const held = new Promise<void>((done) => { go = done; });
  await page.route(COMMENTS, async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    await held;
    await r.fulfill({ status: 503, json: { detail: "The server is being updated" } });
  });
  await page.goto(`${base}/b/1#solution`);
  await line(page, 18).click();
  await lineBox(page).locator("textarea").fill("Why two?");
  await button(lineBox(page), "Comment").click();
  const good = page.locator(`[data-comment="${root}"]`);
  await button(good, "Reply").click();
  await good.getByPlaceholder("Reply…").fill("Is it?");
  await page.keyboard.press("Control+Enter");
  await next(page).click();
  await expect(lineBox(page)).toHaveCount(0);
  go();
  await page.waitForTimeout(300);
  await back(page).click();
  await expect(lineBox(page).getByRole("alert")).toHaveText("The server is being updated");
  await expect(lineBox(page).locator("textarea")).toHaveValue("Why two?");
  await expect(good.getByRole("alert")).toHaveText("The server is being updated");
  await button(good, "Discard").click();
  await expect(good.getByRole("alert")).toHaveCount(0);
  await button(lineBox(page), "Discard").click();
  await line(page, 18).click();
  await expect(lineBox(page).getByRole("alert")).toHaveCount(0);                   // it went with the draft
});

for (const name of ["light", "dark"] as const)
  test(`the AI's name is easy to read wherever it answers: ${name}`, async ({ page }) => {
    const base = await review(page);
    await say(page, base, "line", on(18), "@tortoise who reads this?");
    await answered(page, base);
    for (const where of ["/b/1#solution", "/changes"]) {
      await page.goto(`${base}${where}`);
      await expect(page.locator(".comment.ai").first()).toBeVisible();
      await theme(page, name);
      expect(await contrast(page, ".comment.ai .comment-head strong"), where).toBeGreaterThanOrEqual(4.5);
    }
  });
