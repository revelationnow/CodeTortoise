import { expect, type Locator, type Page } from "@playwright/test";
import type { SlidesView } from "../src/slides/types";
import { GUIDED } from "./helpers";
import { back, code, COMMENTS, fits, forget, next, review, SHORTS, SIZES, slides, STOPS, tabs, test, topic } from "./slides.helpers";

/** What the tabs and the overview tell of what was said and what wasn't sent, and the way to it and back. */

test.use({ baseURL: GUIDED, viewport: SIZES[0] });
test.beforeEach(async ({ page }) => { await forget(page); });
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); await forget(page); });

const UART = "//fixture/driver/uart.c", on = (n: number) => ({ path: UART, side: "new", line: n });
const button = (at: Page | Locator, name: string) => at.getByRole("button", { name, exact: true });
const thread = (page: Page, text: string) => page.locator(".thread").filter({ hasText: text });
const tab = (page: Page, name: string) => tabs(page).getByRole("link", { name });
const mark = (page: Page, name: string) => tab(page, name).locator(".sl-mark");
const panel = (page: Page) => page.locator(".sl-comments"), list = (page: Page) => page.locator(".sl-list");
const toList = (page: Page) => page.locator(".sl-listhead .sl-btn");
const api = (base: string, rest = "") => `/api${base.replace("/r/", "/reviews/")}${rest}`;
async function say(page: Page, base: string, anchor_kind: string, anchor: object, body: string, parent_id?: number): Promise<number> {
  return (await (await page.request.post(api(base, "/comments"), { data: { body, anchor_kind, anchor, parent_id } })).json()).id;
}
const lefts = (page: Page) => tabs(page).getByRole("link").evaluateAll((all) => all.map((a) => Math.round(a.getBoundingClientRect().left)));

test("whatever isn't sent has a pencil on its tab and its topic, and stands under Not sent yet with a link to its place", async ({ page }) => {
  const base = await review(page), root = await say(page, base, "line", on(20), "Good.");
  await page.goto(`${base}/b/1#solution`);
  await expect(mark(page, SHORTS[0])).toHaveText(/^1/);
  const were = await lefts(page);
  await page.locator('.gd-line[data-new="18"]').click();
  await page.locator(".gd-thread .gd-box textarea").fill("Why two");
  await expect(mark(page, SHORTS[0]).locator("[aria-hidden]")).toHaveText("✎");     // though a comment is open there too
  await expect(mark(page, SHORTS[0])).toHaveAttribute("title", "1 open comment, 1 comment not sent");
  expect(await lefts(page)).toEqual(were);                                        // the tabs stay where they are
  await tab(page, SHORTS[1]).click();                                             // so they do at the first mark that a tab gets
  await expect(tab(page, SHORTS[1])).toHaveAttribute("aria-current", "page");       // the open one is bold, so wider
  await expect(tab(page, SHORTS[1])).toHaveAccessibleName(SHORTS[1]);
  const bare = await lefts(page);
  await button(page.locator(".sl-topic.open"), "Comment").click();
  await page.locator(".sl-topic.open .gd-box textarea").fill("Which level");
  await expect(mark(page, SHORTS[1])).toHaveAttribute("title", "1 comment not sent");
  expect(await lefts(page)).toEqual(bare);
  await button(page.locator(".sl-topic.open"), "Discard").click();
  await tab(page, SHORTS[0]).click();                                              // at the solution, where they were
  await button(page.locator(".sl-topic.open"), "Comment").click();
  await page.locator(".sl-topic.open .gd-box textarea").fill("Is 64 enough");
  await button(thread(page, "Good."), "Reply").click();
  await thread(page, "Good.").getByPlaceholder("Reply…").fill("Half a repl");
  await expect(mark(page, SHORTS[0])).toHaveAttribute("title", "1 open comment, 3 comments not sent");
  await page.locator(".sl-topic:not(.open) > button").click();
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await expect(page.locator(".sl-topic:not(.open) > button")).toHaveAccessibleName(/3 comments not sent$/);
  await expect(page.locator(".sl-topic:not(.open) > button small")).toContainText("✎");
  await tab(page, "Overview").click();
  await expect(toList(page)).toHaveText("Comments 1, 3 not sent");
  await toList(page).click();
  const unsent = panel(page).getByRole("region", { name: "Not sent yet" });
  await expect(unsent.getByRole("link")).toHaveCount(3);
  await expect(unsent.locator("textarea")).toHaveCount(0);
  expect(await fits(page)).toEqual([]);
  for (const [words, at] of [["Why two", "uart.c, line 18"], ["Is 64 enough", "The solution"], ["Half a repl", "uart.c, line 20"]]) {
    const link = unsent.getByRole("link", { name: words });
    await expect(link).toContainText(at);
    await expect(link).toContainText(SHORTS[0]);
    await link.click();
    const box = page.locator("textarea").filter({ hasText: words });
    await expect(topic(page)).toHaveText(STOPS[1][0]);
    await expect(box).toBeFocused();
    await expect(box).toBeInViewport({ ratio: 1 });
    await button(page, "Back to Comments").click();
  }
  await panel(page).getByPlaceholder("Leave a comment…").fill("On all of it");
  await expect(toList(page)).toHaveText("Back to the issues");
  await expect(unsent.getByRole("link")).toHaveCount(3);                          // what is written in the list itself stands there already
  await toList(page).click();
  await expect(toList(page)).toHaveText("Comments 1, 4 not sent");
});

test("Back goes to the comments after a jump from their list, where it was, and after Next it is the usual Back", async ({ page }) => {
  const base = await review(page);
  for (let n = 0; n < 14; n++) await say(page, base, "line", on(18), `Remark ${n + 1}.`);
  await page.goto(`${base}#comments`);
  const link = panel(page).getByRole("link", { name: "Remark 13." });
  await link.scrollIntoViewIfNeeded();
  const top = await list(page).evaluate((e) => e.scrollTop), usual = await (async () => { const p = await page.context().newPage(); await p.setViewportSize(SIZES[0]); await p.goto(`${base}/b/1`); const b = await back(p).boundingBox(); await p.close(); return b; })();
  expect(top).toBeGreaterThan(50);
  await link.click();
  const to = button(page, "Back to Comments");
  await expect(to).toHaveText(/Back to\s*Comments/);
  expect(await to.boundingBox()).toEqual(usual);
  expect(await to.evaluate((e) => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight)).toBe(true);
  await to.click();
  await expect(page).toHaveURL(/#comments$/);
  expect(await list(page).evaluate((e) => e.scrollTop)).toBe(top);
  await link.focus();
  await page.keyboard.press("Enter");
  await expect(to).toBeVisible();
  await page.keyboard.press("ArrowLeft");                                          // the key does what the button does
  await expect(link).toBeFocused();
  expect(await list(page).evaluate((e) => e.scrollTop)).toBe(top);
  await link.click();
  await expect(to).toBeVisible();
  await page.goBack();
  await expect(link).toBeVisible();
  expect(await list(page).evaluate((e) => e.scrollTop)).toBe(top);
  await link.click();
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[2][0]);
  await back(page).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);                               // of batch 1, as ever
  await expect(back(page)).toBeVisible();
});

test("a question that the AI answered isn't counted as open, one that it couldn't answer is", async ({ page }) => {
  const base = await review(page);
  await say(page, base, "line", on(18), "@tortoise who reads this?");
  await expect.poll(async () => (await (await page.request.get(api(base, "/comments"))).json()).some((c: any) => c.author === "tortoise" && !c.ai_meta?.pending), { timeout: 20_000 }).toBe(true);
  await page.goto(`${base}/b/1#solution`);
  await expect(page.locator(".comment.ai")).toBeVisible();
  await expect(tab(page, SHORTS[0])).toHaveAccessibleName(SHORTS[0]);
  let error = "it is over its budget";
  await page.route(COMMENTS, async (r) => {
    const res = await r.fetch(), all = await res.json();
    for (const c of all) if (c.author === "tortoise") c.ai_meta = { ...c.ai_meta, error };
    await r.fulfill({ response: res, json: all });
  });
  await page.reload();
  await expect(tab(page, SHORTS[0])).toHaveAccessibleName(/1 open comment$/);
  error = "";
  const [root] = await (await page.request.get(api(base, "/comments"))).json();
  await say(page, base, "line", on(18), "That isn't what I see.", root.id);         // a person answered: it is open again
  await page.reload();
  await expect(tab(page, SHORTS[0])).toHaveAccessibleName(/1 open comment$/);
});

test("with many batches a tab has a dot for what was said there, which nobody takes for a number, and the other changes have their name", async ({ page }) => {
  await slides(page, (v) => {
    const all = v.batches, stray = all.pop()!;
    v.stray = stray.files;
    v.batches = Array.from({ length: 11 }, (_, i) => (i < 3 ? all[i] : { ...structuredClone(all[1]), n: i + 1, key: `slide-${i}`, short: `Logger level ${i + 1}`, files: [] }));
  });
  const base = await review(page);
  await say(page, base, "line", on(18), "Why two?");
  await page.goto(base);
  await expect(tabs(page).getByRole("link").last()).toHaveText(/^\s*Other changes/);
  const one = tabs(page).getByRole("link").nth(1), dot = one.locator(".sl-mark");
  await expect(dot).toBeVisible();
  expect(await dot.evaluate((e) => [(e as HTMLElement).innerText.replace(e.querySelector<HTMLElement>(".vh")!.innerText, "").trim(), e.getBoundingClientRect().width < 10])).toEqual(["", true]);
  await expect(one).toHaveAttribute("title", /1 open comment$/);
  await expect(one).toHaveAccessibleName(/1 open comment$/);
  expect(await fits(page)).toEqual([]);
});

const NAMES = ["Refused long writes", "Logger level", "UART struct grows", "Engine steps by 3", "Flash pages erased", "Clock set twice", "Watchdog fed late"];
const seven = (v: SlidesView) => {
  const all = v.batches;
  v.batches = NAMES.map((short, i) => ({ ...structuredClone(all[i % 4]), n: i + 1, key: `slide-${i}`, short }));
};
const numbered = (page: Page) => tabs(page).evaluate((e) => e.classList.contains("many"));
const over = (page: Page) => tabs(page).evaluate((e) => e.scrollWidth - e.clientWidth);

test("names that don't fit give way to numbers, at one width and whatever is open, and not while one writes", async ({ page }) => {
  let more = "";
  await slides(page, (v) => { seven(v); if (more) v.headline = more; });
  const base = await review(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(base);
  await expect(tabs(page).getByRole("link")).toHaveCount(8);
  expect(await over(page), "all in sight").toBeLessThanOrEqual(0);
  // wherever the names have just room, no tab that is opened, and no mark, turns them into numbers or back
  let named = 900, not = 2400;
  const at = async (width: number) => { await page.setViewportSize({ width, height: 900 }); await page.waitForTimeout(60); return numbered(page); };
  expect([await at(named), await at(not)]).toEqual([true, false]);
  while (not - named > 1) { const mid = (named + not) >> 1; if (await at(mid)) named = mid; else not = mid; }
  for (const [width, many] of [[not, false], [named, true]] as const) {
    await at(width);
    for (let i = 0; i < 8; i++) {
      await tabs(page).getByRole("link").nth(i).click();
      await expect(tabs(page).getByRole("link").nth(i)).toHaveAttribute("aria-current", "page");
      expect(await numbered(page), `${width}, tab ${i}`).toBe(many);
      expect(await over(page), `${width}, tab ${i}`).toBeLessThanOrEqual(0);
    }
  }
  await at(not);                                                                  // a newer explanation takes none of the room
  await page.goto(`${base}/b/2`);
  await button(page.locator(".sl-topic.open"), "Comment").click();
  await page.locator(".sl-topic.open .gd-box textarea").fill("Which");
  more = "Told in other words";
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByRole("button", { name: "Show it" })).toBeVisible();
  expect(await numbered(page)).toBe(false);
  await next(page).click();
  await page.waitForTimeout(100);
  expect(await numbered(page)).toBe(false);
  await at(named);
  await expect.poll(() => numbered(page)).toBe(true);
  expect(await over(page)).toBeLessThanOrEqual(0);
  const were = await lefts(page);
  await button(page.locator(".sl-topic.open"), "Comment").click();
  await page.locator(".sl-topic.open .gd-box textarea").fill("Which");
  await expect(tabs(page).locator("[aria-current] .sl-mark")).toHaveAttribute("title", /not sent/);
  expect(await lefts(page), "a number that gets its first dot").toEqual(were);
});

test("tabs whose names stopped fitting while one wrote become numbers when the writing ends, and not under the click that ends it", async ({ page }) => {
  await slides(page, (v) => { seven(v); v.batches.forEach((b, i) => { b.key = `slide-${String(i).padStart(20, "0")}`; }); });     // as one that takes comments
  const base = await review(page, "ana"), box = page.locator(".sl-topic.open .gd-box textarea");
  const write = async () => {
    await page.setViewportSize({ width: 1600, height: 900 });
    await page.goto(`${base}/b/2`);
    await expect.poll(() => numbered(page)).toBe(false);
    await page.locator(".sl-topic.open .sl-btn").filter({ hasText: /^Comment$/ }).click();       // where a draft may stand already
    await box.fill("Which");
    await page.setViewportSize({ width: 1000, height: 900 });
    await page.waitForTimeout(400);
    expect([await numbered(page), await over(page) > 0]).toEqual([false, true]);
  };
  await write();
  await page.keyboard.press("Tab");                                               // with the keyboard, on to the next button
  await expect.poll(() => numbered(page)).toBe(true);
  expect(await over(page)).toBeLessThanOrEqual(0);

  await write();                                                                  // with a click on a tab, however long it takes
  const third = tabs(page).getByRole("link").nth(3), at = (await third.boundingBox())!, were = await lefts(page);
  await page.mouse.move(at.x + at.width / 2, at.y + at.height / 2);
  await page.mouse.down();
  await expect(box).not.toBeFocused();
  await page.waitForTimeout(400);
  expect(await lefts(page)).toEqual(were);
  await page.mouse.up();
  await expect(third).toHaveAttribute("aria-current", "page");
  await expect.poll(() => numbered(page)).toBe(true);

  await write();                                                                  // and by sending it
  await box.press("Control+Enter");
  await expect(box).toHaveCount(0);
  await expect.poll(() => numbered(page)).toBe(true);
});

for (const size of SIZES)
  test(`a newer explanation is offered without moving anything, at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    let more = "";
    await slides(page, (v) => { if (more) v.headline = more; });
    const base = await review(page);
    await page.goto(`${base}/b/1`);
    await expect(next(page)).toBeVisible();
    const at = () => page.locator(".sl-next, .sl-back, .sl-left h1, .sl-slide").evaluateAll((all) => all.map((e) => { const b = e.getBoundingClientRect(); return [b.x, b.y, b.width, b.height]; })), were = await at();
    more = "Told in other words";
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    const show = page.getByRole("button", { name: "Show it" });
    await expect(show).toBeInViewport({ ratio: 1 });
    expect(await at()).toEqual(were);
    await expect(page.locator(".gd-state [role=status]")).toHaveAttribute("title", /explanation/);
    await expect(page.getByRole("button", { name: /^Review menu/ })).toBeInViewport({ ratio: 1 });
    const open = tabs(page).locator("[aria-current]");
    await expect(open).toBeInViewport({ ratio: size.width < 500 ? 0.4 : 1 });
    expect(await fits(page)).toEqual([]);
    await show.click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(new RegExp(`${more}$`));
  });

test("the button of the comments leads back to the issues, and what a comment was on is said once", async ({ page }) => {
  const base = await review(page), { batches } = await (await page.request.get(api(base, "/slides"))).json();
  await say(page, base, "batch", { key: `slide-${"0".repeat(20)}`, title: batches[0].solution.title, text: `The solution: ${batches[0].solution.title}` }, "Of an older one.");
  await page.goto(base);
  await toList(page).click();
  await expect(toList(page)).toHaveText("Back to the issues");
  await expect(panel(page).locator(".cm-about")).toHaveText(`on the batch “${batches[0].solution.title}”, the solution`);
  await toList(page).click();
  await expect(page.getByRole("heading", { name: "What was wrong or needed" })).toBeVisible();
});

test("on a phone the map's links are high enough for a finger, and Reply stands beside its box", async ({ page }) => {
  await page.setViewportSize(SIZES[2]);
  const base = await review(page);
  await say(page, base, "line", on(18), "Why two?");
  await page.goto(base);
  const words = await toList(page).evaluate((e) => { const r = document.createRange(); r.selectNodeContents(e); const t = r.getBoundingClientRect(), b = e.getBoundingClientRect(); return Math.abs(t.top + t.bottom - b.top - b.bottom) / 2; });
  expect(words).toBeLessThan(3);
  await button(page, "Show the map").click();
  const links = page.locator(".sl-sys a");
  await expect(links.first()).toBeVisible();
  for (const b of await links.evaluateAll((all) => all.map((a) => a.getBoundingClientRect().height))) expect(b).toBeGreaterThanOrEqual(40);
  expect(await fits(page)).toEqual([]);
  await page.goto(`${base}/b/1#solution`);
  await button(page, "Code").click();
  await expect(code(page)).toBeVisible();
  await button(thread(page, "Why two?"), "Reply").click();
  const box = await thread(page, "Why two?").getByPlaceholder("Reply…").boundingBox(), send = await button(thread(page, "Why two?"), "Reply").boundingBox();
  expect(send!.x).toBeGreaterThan(box!.x + box!.width - 1);
  expect(send!.y).toBeLessThan(box!.y + box!.height);
});
