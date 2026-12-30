import { type Browser, expect, type Page } from "@playwright/test";
import type { SlidesView } from "../src/slides/types";
import { expectNamed, GUIDED } from "./helpers";
import { animated, back, change, code, file, fits, forget, next, play, review, SHORTS, SIZES, slides, STOPS, tabs, test, theme, topic } from "./slides.helpers";

/** What people say on the slides, and where it is found again (spec 2026-12-27-issue-then-solution §4). */

test.use({ baseURL: GUIDED, viewport: SIZES[0] });
test.beforeEach(async ({ page }) => { await forget(page); });
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); await forget(page); });

const card = (page: Page) => page.locator(".sl-topic.open");
const line = (page: Page, n: number) => page.locator(`.gd-line[data-new="${n}"]`).first();
const thread = (page: Page, text: string) => page.locator(".thread").filter({ hasText: text });
const box = (page: Page) => page.locator(".gd-box textarea");
const comments = (page: Page) => page.getByRole("link", { name: /^Comments/ });
const panel = (page: Page) => page.getByRole("region", { name: /^Comments/ });
const tab = (page: Page, name: string) => tabs(page).getByRole("link", { name });
const refocus = (page: Page) => page.evaluate(() => window.dispatchEvent(new Event("focus")));

/** Says it through the server, as whoever the page is signed in as; the comment's number. */
async function say(page: Page, base: string, anchor_kind: string, anchor: object, body: string, parent_id?: number): Promise<number> {
  const r = await page.request.post(`/api${base.replace("/r/", "/reviews/")}/comments`, { data: { body, anchor_kind, anchor, parent_id } });
  expect(r.ok()).toBe(true);
  return (await r.json()).id;
}
const UART = "//fixture/driver/uart.c", NEW = { path: UART, side: "new", line: 18 };
async function on(page: Page, base: string, n: number, which: "issue" | "solution") {
  const b = ((await (await page.request.get(`/api${base.replace("/r/", "/reviews/")}/slides`)).json()) as SlidesView).batches[n - 1], t = b[which]!;
  return { key: b.key, title: b.title, text: `${t.name}: ${t.title}` };
}
/** A page of its own for another person in the review. */
async function other(browser: Browser, page: Page, user = "ana"): Promise<Page> {
  const two = await (await browser.newContext({ baseURL: GUIDED, viewport: SIZES[0] })).newPage();
  await review(two, user);
  await two.goto(page.url());
  return two;
}
/** Another explanation, whose first solution has another title, is there from now on. */
const renamed = (v: SlidesView) => { v.batches[0].key = "slide-0123456789abcdef"; v.batches[0].solution!.title = "A write of over 64 bytes fails"; };

test("two people talk on a new line, an old line and a topic: they answer, change, resolve and delete", async ({ page, browser }) => {
  await page.goto(`${await review(page)}/b/1#solution`);
  await line(page, 18).click();
  await box(page).fill("Why two?");
  await page.locator(".gd-box").getByRole("button", { name: "Comment" }).click();
  await expect(thread(page, "Why two?")).toBeVisible();
  const old = file(page, "driver/uart.c").locator(".gd-line.d").first();
  await old.click();
  await box(page).fill("Was this wrong?");
  await page.locator(".gd-box").getByRole("button", { name: "Comment" }).click();
  await expect(thread(page, "Was this wrong?")).toBeVisible();
  await expect(box(page)).toHaveCount(0);                  // the page may be told of a comment before the answer to who sent it, which shuts its box
  await card(page).getByRole("button", { name: "Comment", exact: true }).click();
  await box(page).fill("Good.");
  await page.locator(".gd-box").getByRole("button", { name: "Comment" }).click();
  await expect(card(page).locator(".thread")).toContainText("Good.");

  const ana = await other(browser, page), first = thread(ana, "Why two?");
  await expect(first).toBeVisible();
  await expect(first.getByRole("button", { name: "edit" })).toHaveCount(0);       // it is another's
  await expect(first.getByRole("button", { name: "delete" })).toHaveCount(0);
  await first.getByRole("button", { name: "Reply" }).click();
  await first.getByPlaceholder("Reply…").fill("One is a refused write");
  await first.getByRole("button", { name: "Reply" }).click();
  await expect(first).toContainText("One is a refused write");
  await first.getByRole("button", { name: "edit" }).click();
  await first.locator("textarea").first().fill("Minus one is a refused write");
  await first.getByRole("button", { name: "Save" }).click();
  await expect(first).toContainText("Minus one is a refused write");
  await expect(first).toContainText("(edited)");
  await expect(ana.locator(".gd-thread", { has: thread(ana, "Was this wrong?") })).toHaveAttribute("data-thread", /\|old\|/);

  await refocus(page);
  await expect(thread(page, "Why two?")).toContainText("Minus one is a refused write");
  await thread(page, "Why two?").getByRole("button", { name: "Resolve" }).click();
  await expect(thread(page, "Why two?").getByRole("button", { name: "Reopen" })).toBeVisible();
  await thread(page, "Was this wrong?").getByRole("button", { name: "delete" }).click();
  await expect(thread(page, "Was this wrong?")).toHaveCount(0);
  await refocus(ana);
  await expect(first.getByRole("button", { name: "Reopen" })).toBeVisible();
  await expect(thread(ana, "Was this wrong?")).toHaveCount(0);
  await expect(tab(ana, SHORTS[0])).toHaveAccessibleName(/1 open comment$/);       // of three one is resolved and one is gone
  expect(await fits(ana)).toEqual([]);
  await ana.context().close();
});

test("what is written stays over other slides and a reload, and its tab says so", async ({ page }) => {
  const base = await review(page);
  await page.goto(`${base}/b/1#solution`);
  await line(page, 18).click();
  await box(page).fill("Why two");
  await card(page).getByRole("button", { name: "Comment", exact: true }).click();
  await card(page).locator(".gd-box textarea").fill("Is 64 enough");
  await expect(tab(page, SHORTS[0])).toHaveAccessibleName(/2 comments not sent$/);
  await next(page).click();
  await expect(tab(page, SHORTS[1])).toHaveAttribute("aria-current", "page");
  await expect(box(page)).toHaveCount(0);
  await tab(page, "Overview").click();
  await expect(comments(page)).toHaveText("Comments, 2 not sent");
  await page.reload();
  await tab(page, SHORTS[0]).click();
  await expect(page.locator(".gd-thread textarea")).toHaveValue("Why two");
  await expect(card(page).locator("textarea")).toHaveCount(0);                     // it is on the solution
  await next(page).click();
  await expect(card(page).locator("textarea")).toHaveValue("Is 64 enough");
  await page.locator(".gd-thread").getByRole("button", { name: "Discard" }).click();
  await expect(tab(page, SHORTS[0])).toHaveAccessibleName(/1 comment not sent$/);
});

test("a draft on a topic that a new explanation names otherwise is kept on the overview, with what it was about", async ({ page }) => {
  let newer = false;
  await slides(page, (v) => { if (newer) renamed(v); });
  const base = await review(page), was = await on(page, base, 1, "solution");
  await page.goto(`${base}/b/1#solution`);
  await card(page).getByRole("button", { name: "Comment", exact: true }).click();
  await box(page).fill("Is 64 enough?");
  await line(page, 18).click();
  await page.locator(".gd-thread textarea").fill("Why two?");
  newer = true;
  await refocus(page);
  await page.getByRole("button", { name: "Show it" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
  await expect(comments(page)).toHaveText("Comments, 2 not sent");
  await expect(tab(page, "Overview")).toHaveAccessibleName(/1 comment not sent$/);
  await expect(tab(page, SHORTS[0])).toHaveAccessibleName(/1 comment not sent$/);  // the one on the line
  await page.reload();
  await comments(page).click();
  const unsent = panel(page).getByRole("region", { name: "Not sent yet" });
  await expect(unsent).toContainText(`on the batch “${was.title}”, the solution`);
  await expect(unsent.locator("textarea")).toHaveValue("Is 64 enough?");
  await unsent.locator("textarea").fill("");                                       // cleared and typed on, the box stays
  await unsent.locator("textarea").pressSequentially("Is 64 enough? I mean it");
  await expect(unsent.locator("textarea")).toHaveValue("Is 64 enough? I mean it");
  await expect(unsent).not.toContainText("Posted as a comment on this batch");
  expect(await fits(page)).toEqual([]);
  await unsent.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(unsent.locator("textarea")).toHaveCount(0);
  await expect(unsent.getByRole("link")).toHaveText(/Why two\?/);                  // the one on the line has its place
  const gone = panel(page).getByRole("region", { name: "Not shown in a batch" });
  await expect(gone).toContainText(`on the batch “${was.title}”, the solution`);
  await expect(gone.locator(".thread")).toContainText("Is 64 enough?");
  await tab(page, SHORTS[0]).click();
  await expect(page.locator(".gd-thread textarea")).toHaveValue("Why two?");
});

test("the overview's Comments has all of them: on the whole review, by batch with a link to each, and those no batch shows", async ({ page }) => {
  const base = await review(page);
  const good = await say(page, base, "batch", await on(page, base, 2, "issue"), "Really none?"), two = await say(page, base, "line", NEW, "Why two?");
  await say(page, base, "line", NEW, "Because.", two);
  await say(page, base, "line", { path: UART, side: "new", line: 18, text: "    return -7;" }, "Seven?");
  await say(page, base, "file", { path: UART }, "This file is long.");
  await page.request.patch(`/api/comments/${good}`, { data: { resolved: true } });
  await page.goto(base);
  await expect(comments(page)).toHaveText("Comments 4");
  await expect(tab(page, "Overview")).toHaveAccessibleName(/2 open comments$/);
  await expect(tab(page, SHORTS[0])).toHaveAccessibleName(/1 open comment$/);
  await expect(tab(page, SHORTS[1])).toHaveAccessibleName(SHORTS[1]);              // it is resolved
  await comments(page).click();
  await expect(page).toHaveURL(/#comments$/);
  const whole = panel(page).getByRole("region", { name: "On the whole review" });
  await whole.getByPlaceholder("Leave a comment…").fill("Nice work");
  await next(page).click();
  await page.goBack();
  await expect(whole.getByPlaceholder("Leave a comment…")).toHaveValue("Nice work");
  await whole.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(whole.locator(".thread")).toContainText("Nice work");
  await expect(panel(page).getByRole("region", { name: SHORTS[1] }).getByRole("link")).toHaveText(/demo: Really none\?.*The need, Resolved/);
  const gone = panel(page).getByRole("region", { name: "Not shown in a batch" });
  await expect(gone.locator(".thread")).toHaveCount(2);
  await expect(gone).toContainText("on uart.c:18, “return -7;”");
  await expect(gone).toContainText("on uart.c");
  expect(await panel(page).innerText()).not.toMatch(/\b(thread|slide|story|flow|piece)\b/i);
  await expectNamed(page);
  await panel(page).getByRole("region", { name: SHORTS[0] }).getByRole("link", { name: /Why two\?/ }).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await expect(page.locator(`[data-comment="${two}"]`)).toBeFocused();
  await page.goBack();
  await expect(panel(page)).toBeVisible();
  await page.getByRole("link", { name: "Back to the issues" }).click();                                                    // the same place takes back to the list
  await expect(page.getByRole("heading", { name: "What was wrong or needed" })).toBeVisible();
});

for (const size of SIZES)
  test(`the address of a comment opens its batch and topic at it, at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await slides(page, animated);
    const base = await review(page), all: SlidesView = await (await page.request.get(`/api${base.replace("/r/", "/reviews/")}/slides`)).json();
    const old = { path: UART, side: "old", line: all.batches[0].files.find((f) => f.path === "driver/uart.c")!.hunks[0].rows.find((r) => r.mark === "del")!.old };
    const issue = await say(page, base, "batch", await on(page, base, 2, "issue"), "Really none?"), answer = await say(page, base, "batch", await on(page, base, 2, "issue"), "Yes.", issue);
    const solution = await say(page, base, "batch", await on(page, base, 2, "solution"), "Good.");
    const added = await say(page, base, "line", NEW, "Why two?"), removed = await say(page, base, "line", old, "Was this wrong?");
    const reached = await say(page, base, "line", { path: "//fixture/service/logger.c", line: 13, side: "new" }, "Is this one checked?");
    const far = await say(page, base, "line", { path: UART, side: "new", line: 1 }, "The first line.");
    const at = async (address: string, id: number, says: string, title: string) => {
      await page.goto("about:blank");
      await page.goto(`${base}${address}`);
      const it = page.locator(`[data-comment="${id}"]`).first();              // a line may stand in two places of the code that is reached
      await expect(it).toBeFocused();
      await expect(it).toContainText(says);
      await expect(it).toBeInViewport({ ratio: 0.2 });
      await expect(page.locator(".sl-topic").filter({ has: page.locator('[aria-expanded="true"]') }).locator("b").first()).toHaveText(title);
      expect(await fits(page)).toEqual([]);
    };
    await at(`#comment-${issue}`, issue, "Really none?", STOPS[2][0]);
    await at(`#comment-${answer}`, issue, "Yes.", STOPS[2][0]);
    await at(`/b/1#comment-${solution}`, solution, "Good.", STOPS[3][0]);           // it was in another batch once
    await at(`#comment-${added}`, added, "Why two?", STOPS[1][0]);
    await expect(play(page)).toHaveText(/Play/);
    await at(`#line-comment-${removed}`, removed, "Was this wrong?", STOPS[0][0]);
    await at(`#comment-${reached}`, reached, "Is this one checked?", STOPS[1][0]);
    await at(`#comment-${far}`, far, "The first line.", STOPS[5][0]);
    const lost = await say(page, base, "file", { path: UART }, "This file is long.");
    await page.goto("about:blank");
    await page.goto(`${base}/b/3#comment-${lost}`);
    await expect(page.locator(`[data-comment="${lost}"]`)).toBeFocused();
    await expect(panel(page)).toBeVisible();
    await page.goto("about:blank");
    await page.goto(`${base}#comment-999999`);
    await expect(page.getByText("There is no such comment in this review.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "What was wrong or needed" })).toBeVisible();
  });

test("a comment that is deleted while its address is open leaves the reader where they are", async ({ page }) => {
  const base = await review(page), id = await say(page, base, "batch", await on(page, base, 2, "solution"), "Good.");
  await page.goto(`${base}#comment-${id}`);
  await thread(page, "Good.").getByRole("button", { name: "delete" }).click();
  await expect(thread(page, "Good.")).toHaveCount(0);
  await expect(topic(page)).toHaveText(STOPS[3][0]);
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[4][0]);
  await back(page).click();
  await expect(topic(page)).toHaveText(STOPS[3][0]);
});

test("a question to the AI on a topic and on a function is answered in place, for everyone", async ({ page, browser }) => {
  await page.goto(`${await review(page)}/b/1#solution`);
  await card(page).getByRole("button", { name: "Ask AI" }).click();
  await box(page).fill("Is 64 enough?");
  await card(page).getByRole("button", { name: "Ask", exact: true }).click();
  await expect(card(page).locator(".thread")).toContainText("@tortoise Is 64 enough?");
  await expect(card(page).locator(".comment.ai:not(.pending) .comment-body")).toBeVisible({ timeout: 20_000 });
  await file(page, "driver/uart.c").getByRole("button", { name: "Ask AI" }).click();
  await page.locator(".gd-thread .gd-box textarea").fill("Who clears it?");
  await page.locator(".gd-thread").getByRole("button", { name: "Ask", exact: true }).click();
  await expect(change(page).locator(".thread")).toContainText("@tortoise Who clears it?");
  await expect(change(page).locator(".comment.ai:not(.pending) .comment-body")).toBeVisible({ timeout: 20_000 });
  const ana = await other(browser, page);
  await expect(card(ana).locator(".comment.ai:not(.pending)")).toBeVisible();
  await expect(change(ana).locator(".comment.ai:not(.pending)")).toBeVisible();
  await ana.context().close();
});

test("with much said nothing but the panels scrolls, in both themes, at three sizes", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page), words = "The driver counts what it refuses, and nobody reads that number. ".repeat(8);
  for (const which of ["issue", "solution"] as const) await say(page, base, "batch", await on(page, base, 1, which), words);
  for (const l of [16, 17, 18]) await say(page, base, "line", { ...NEW, line: l }, words);
  for (let i = 0; i < 6; i++) await say(page, base, "review", {}, words);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    for (const where of ["#comments", "/b/1", "/b/1#solution"]) {
      await page.goto("about:blank");
      await page.goto(`${base}${where}`);
      await expect(where === "#comments" ? panel(page) : card(page)).toBeVisible();
      for (const t of ["light", "dark"] as const) { await theme(page, t); expect(await fits(page), `${size.width} ${where} ${t}`).toEqual([]); }
      await expect(next(page)).toBeInViewport({ ratio: 1 });
      if (size.width > 1000 && where !== "#comments") await expect(code(page)).toBeInViewport();
    }
  }
});

test("on a phone what one talks with is large enough to hit, and a comment stays in view of its line", async ({ page }) => {
  await page.setViewportSize(SIZES[2]);
  const small = () => page.locator(".sl-page").evaluate((el) => [...el.querySelectorAll<HTMLElement>("button, a[href]")].filter((b) => b.checkVisibility() && !b.closest(".gd-line, .sl-head, .sl-gap, .sl-stack"))
    .map((b) => [b.textContent!.slice(0, 40), Math.round(b.getBoundingClientRect().height)] as const).filter(([, h]) => h < 44));
  const base = await review(page);
  await page.goto(base);
  await expect(next(page)).toBeVisible();
  expect(await small()).toEqual([]);
  await page.goto(`${base}/b/1#solution`);
  await card(page).getByRole("button", { name: "Comment", exact: true }).click();
  expect(await small()).toEqual([]);
  await page.getByRole("button", { name: "Code", exact: true }).click();
  await line(page, 18).click();
  await page.locator(".gd-thread textarea").fill("Why two?");
  expect(await small()).toEqual([]);
  const b = (await page.locator(".gd-thread").first().boundingBox())!;
  expect(b.x).toBeGreaterThanOrEqual(0);
  expect(b.x + b.width).toBeLessThanOrEqual(390);
  expect(await fits(page)).toEqual([]);
});
