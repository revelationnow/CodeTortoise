/** What a batch has more of than a page can show at once is in order, is counted, and can all be reached: the other places, the code that the change
 * reaches, its files, and the reader's own comments. And what is pressed stays where it is. */
import { expect, type Locator, type Page } from "@playwright/test";
import type { FileRow } from "../src/guided/types";
import type { Reached, SlidesView } from "../src/slides/types";
import { GUIDED } from "./helpers";
import { animated, change, code, COMMENTS, file, fits, forget, inView, marked, next, review, slides, test } from "./slides.helpers";

const TWO = [{ width: 1440, height: 900 }, { width: 390, height: 844 }], UART = "driver/uart.c";
test.use({ baseURL: GUIDED, viewport: TWO[0] });
const card = (page: Page) => page.locator(".sl-card"), press = (page: Page, name: string | RegExp) => card(page).getByRole("button", { name, exact: typeof name === "string" });
const part = async (page: Page, name: "Explanation" | "Animation" | "Code") => { if ((page.viewportSize()!).width < 820) await page.locator(".sl-parts").getByRole("button", { name }).click(); };
const LONG_NAME = "uart_send_every_byte_of_the_buffer_to_the_line_with_retry_and_backoff_until_done";

/** A batch of seven files: one is new, one is gone, one isn't C, one is long and has two functions of one name, one has a function of 80 letters. */
const SEVEN = ["driver/uart.c", "driver/twice.c", "driver/long.c", "driver/gone.c", "driver/uart.h", "tools/flash.py", "docs/uart.md"];
const seven = (v: SlidesView) => {
  const b = v.batches[0], cl = b.changelists[0].cl;
  const rows = (n: number, text: (i: number) => string, mark: "add" | "del" = "add") => Array.from({ length: n }, (_, i) => ({ old: mark === "del" ? i + 1 : null, new: mark === "add" ? i + 1 : null, text: text(i + 1), mark, cl, marks: [] }));
  const of = (path: string, all: FileRow["hunks"][0]["rows"]): FileRow => ({ path, also: [], hunks: [{ cl, rows: all }] });
  b.files = [b.files.find((f) => f.path === SEVEN[0])!, of(SEVEN[1], rows(90, (i) => (i === 10 || i === 60 ? "int twice(int n)" : `    step(${i});`))), of(SEVEN[2], rows(30, (i) => (i === 5 ? `int ${LONG_NAME}(void)` : `    step(${i});`))),
    of(SEVEN[3], rows(12, (i) => (i === 3 ? "int gone(void)" : `    old(${i});`), "del")), of(SEVEN[4], rows(3, (i) => `#define UART_${i} ${i}`)), of(SEVEN[5], rows(8, (i) => (i === 2 ? "def flash(port):" : `    port.write(${i})`))), of(SEVEN[6], rows(4, (i) => `Line ${i}.`))];
  const has = (path: string, functions: { name: string; side: "before" | "after"; first: number; last: number }[]) => { v.files[path] = { ...(v.files[path] ?? { depot: `//fixture/${path}`, cls: [], maps: {} }), functions }; };
  has(SEVEN[1], [{ name: "twice", side: "after", first: 10, last: 30 }, { name: "twice", side: "after", first: 60, last: 80 }]);
  has(SEVEN[2], [{ name: LONG_NAME, side: "after", first: 5, last: 25 }]);
  has(SEVEN[3], [{ name: "gone", side: "before", first: 3, last: 10 }]);
  for (const p of SEVEN.slice(4)) has(p, []);
};
const list = (page: Page) => page.locator(".sl-files"), opens = (page: Page) => change(page).locator(".sl-filesb");

for (const size of TWO) test(`one control in the panel's bar lists the files and the functions that are changed, and leads there, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await slides(page, seven);
  await page.route(/\/file\?.*(twice|long|gone|uart\.h|flash|docs)/, (r) => r.fulfill({ status: 404, json: { detail: "gone" } }));
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  await expect(opens(page)).toHaveText("7 files");
  const where = await opens(page).boundingBox();
  await opens(page).click();
  await expect(list(page).locator(".sl-path")).toHaveText(SEVEN);
  await expect(list(page).locator(".sl-in")).toHaveText(["uart_send()", "twice() line 10", "twice() line 60", `${LONG_NAME}()`, "gone() old code"]);
  expect(await opens(page).boundingBox()).toEqual(where);
  expect(await fits(page)).toEqual([]);
  for (const [name, key] of [["twice() line 60", `${SEVEN[1]}|new|60`], [`${LONG_NAME}()`, `${SEVEN[2]}|new|5`], ["gone() old code", `${SEVEN[3]}|old|3`], [SEVEN[5], `${SEVEN[5]}|new|1`], [SEVEN[6], `${SEVEN[6]}|new|1`]]) {
    if (!await list(page).count()) await opens(page).click();
    await list(page).getByRole("button", { name, exact: true }).click();
    await expect(list(page)).toHaveCount(0);
    await expect(marked(page).first()).toHaveAttribute("data-key", key);
    await expect.poll(() => inView(page, "marked")).toBe(true);
    const fn = /^(\w+)\(\)/.exec(name)?.[1], head = file(page, key.split("|")[0]).locator(".sl-head");
    await expect(head.locator(".sl-fn"), "the header is that of the function that was chosen").toHaveText(fn ? `in ${fn}()` : "");
    if (!fn) continue;
    await page.waitForTimeout(600);                                                                             // the code has arrived
    const at = await code(page).evaluate((e) => e.scrollTop);
    await head.locator(".sl-whob").focus();                                                                    // the keyboard at the header moves nothing either
    await page.waitForTimeout(100);
    expect(await code(page).evaluate((e) => e.scrollTop)).toBe(at);
    await head.locator(".sl-whob").click();
    await expect(page.locator(".sl-told-who")).toContainText(`who calls ${fn}()`);
    await head.locator(".sl-whob").click();
    await expect(page.locator(".sl-told-who")).toHaveCount(0);
  }
  await opens(page).press("Enter");
  await page.keyboard.press("Escape");
  await expect(list(page)).toHaveCount(0);
  await expect(opens(page)).toBeFocused();
});

test("a batch of one file needs no list of files", async ({ page }) => {
  await slides(page, (v) => { v.batches[0].files.length = 1; });
  await page.goto(`${await review(page)}/b/1`);
  await expect(change(page).locator(".sl-bar2")).toContainText("1 file");
  await expect(opens(page)).toHaveCount(0);
});

test("Full size stands in one place in every batch, whatever its animation takes, and after it is pressed", async ({ page }) => {
  await slides(page, (v) => { animated(v); seven(v); v.batches[1].files.length = 1; });
  await page.goto(`${await review(page)}/b/1`);
  const full = change(page).getByRole("button", { name: "Full size" }), at = async () => { const b = (await full.boundingBox())!; return [b.x, b.y, b.width].map(Math.round); }, was = await at();
  for (const n of [1, 2, 3, 4]) for (const spot of ["", "#solution"]) {
    await page.goto(`${await review(page)}/b/${n}${spot}`);
    await expect(full).toBeVisible();
    expect(await at(), `batch ${n}${spot}`).toEqual(was);
  }
  await full.click();
  await expect(full).toHaveAttribute("aria-pressed", "true");
  expect(await at()).toEqual(was);
  await full.click();
  await expect(full).toHaveAttribute("aria-pressed", "false");
  expect(await at()).toEqual(was);
});

// ------------------------------------------------------------------ the code that the change reaches
const BESIDE = "driver/beside.c";
const reaches = (v: SlidesView) => {
  v.files[BESIDE] = { depot: `//fixture/${BESIDE}`, cls: [], maps: {} };
  const b = v.batches[0], r = b.reached.find((x) => x.rows.length)!;
  const one = (label: string, path: string, line: number, how: string, changed = false): Reached => ({ ...r, label, path, line, how, changed, rows: [{ ...r.rows[0], new: line, old: line, text: `    ${label}(${line});` }], folds: [] });
  b.reached = [one("far_test", "tests/far_test.c", 7, "result stored"), one("inside", UART, 40, "result stored", true), one("far", "lib/z/far.c", 5, "names it"), one("many", BESIDE, 11, "result stored"), one("many", BESIDE, 21, "result compared with ==2, and stored in a field of the device that outlives the call"),
    { ...one("many", BESIDE, 31, "names it"), rows: [] }, one("near", BESIDE, 3, "reads it")];
};
for (const size of TWO) test(`of the code that the change reaches, what is outside the change and near it comes first, and the calls of one function are one row, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await slides(page, reaches);
  await page.goto(`${await review(page)}/b/1#solution`);
  await part(page, "Code");
  const all = change(page).locator(".sl-reached"), places = all.locator(".gd-line[data-line], .gd-line[data-key]");
  await change(page).getByRole("button", { name: /^Code this change reaches\s*7 places/ }).click();
  await expect(all.locator("h3")).toHaveText([/many 3 places$/, "near", "far", "far_test", "inside"]);
  const many = all.getByRole("button", { name: /many/ });
  await expect(many).toContainText("3 places");
  await expect(many).toHaveAttribute("aria-expanded", "false");
  await expect(all).not.toContainText("many(21);");
  await many.click();
  for (const text of ["many(11);", "many(21);", "near(3);", "far(5);", "far_test(7);", "inside(40);"]) await expect(all).toContainText(text);        // all that it showed before
  await expect(places).toHaveCount(6);
  const said = all.locator('section[aria-label^="many"] .sl-place');                                    // each with its line and what it does, also the one without code
  await expect(said).toHaveText(["line 11result stored", "line 21result compared with ==2, and stored in a field of the device that outlives the call", "line 31names it"]);
  for (let i = 0; i < 3; i++) expect(await said.nth(i).evaluate((e) => [e, ...e.querySelectorAll("*")].every((x) => x.scrollWidth <= x.clientWidth + 1 || getComputedStyle(x).overflowX === "visible"))).toBe(true);      // and none is cut
  expect(await fits(page)).toEqual([]);
});

test("a comment inside a row of several places opens it", async ({ page }) => {
  await slides(page, reaches);
  await page.route(COMMENTS, async (route) => {
    const res = await route.fetch(), j = await res.json();
    j.push({ id: 9002, review_id: 1, parent_id: null, author: "ana", body: "And this call?", anchor_kind: "line", resolved: false, created_at: "2026-12-28T10:00:00", edited_at: null, ai_meta: null, anchor: { path: `//fixture/${BESIDE}`, line: 21, side: "new", text: "    many(21);" } });
    await route.fulfill({ response: res, json: j });
  });
  await page.goto(`${await review(page)}/b/1`);
  await expect(change(page).locator(".sl-reached")).toContainText("And this call?");
});

// ------------------------------------------------------------------ the other places
const more = (v: SlidesView) => {
  if (v.role !== "creator") return;
  const m = v.batches[0].more!, row = (kind: string, n: number) => Array.from({ length: n }, (_, i) => ({ at: "", check: `${kind}|${i}`, text: `${kind} at ${i}`, path: "service/logger.c", line: 10 + i }));
  Object.assign(m, { marked: [], taken_out: [], left_out: ["Two functions were too long."], look: ["whether the caller in the logger still copes with a write that is refused"], unknown: [{ at: "", text: "Nobody knows the baud rate.", checks: [] }],
    rows: [{ label: "No test touched", rows: row("untested", 9), shown: 3, at: "", text: "No test was changed with these." }, { label: "Unchanged reader", rows: row("reader", 3), shown: 3, at: "", text: "" }, { label: "Hazard", rows: row("hazard", 5), shown: 3, at: "", text: "" }],
    unjudged: [{ at: "", finding: "f1", text: "A finding", path: "service/logger.c", line: 5, checks: ["f|1"], state: "open" }],
    effects: [{ key: "e|2", label: "main", path: "app/main.c", line: 13, verdict: "unclear", text: "It may be slower." }, { key: "e|1", label: "main", path: "app/main.c", line: 14, verdict: "side_effect", text: "The program ends with an error now." }] });
};
for (const size of TWO) test(`among the other places a change of behaviour comes first, many of one kind are one row that opens, and nothing is left out, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await slides(page, more);
  await page.goto(`${await review(page)}/b/1?side=points#more`);
  const heads = card(page).locator(".sl-group h3"), marks = card(page).getByRole("button", { name: /^Looks fine: / });
  await expect(heads).toHaveText([/^Suggested by AI, confirmed by nobody \(2\)/, /^▸ Something here may go wrong \(5\)/, /^Uses a value that this change now writes \(3\)/, /^Not judged by the AI/, /^▸ No test was changed with it \(9\)/, /^Not known/, /^The AI wasn’t shown all of it/]);
  await expect(card(page).locator(".sl-group li").first()).toContainText("The program ends with an error now.");
  await expect(marks).toHaveCount(2 + 3 + 1);
  const hazards = card(page).locator(".sl-group", { hasText: "Something here may go wrong" });
  await expect(hazards).toContainText("Settles 5 places. You have opened none of them.");
  const folded = card(page).locator(".sl-group h3 button[aria-expanded=false]");
  await folded.first().click();
  await folded.first().click();
  await expect(card(page).locator(".sl-group h3 button[aria-expanded=false]")).toHaveCount(0);
  await expect(marks).toHaveCount(2 + 5 + 3 + 1 + 9);
  await expect(card(page)).toContainText("Nobody knows the baud rate.");
  const look = card(page).getByText("Look at:");                                                        // one text, and no narrow column beside another
  expect((await look.boundingBox())!.width).toBeGreaterThan(200);
  await hazards.locator("li").first().locator("div button, div a").first().click();
  await page.goto("about:blank");                                                                              // it led to Explore, or the code beside
  await page.goto(`${await review(page)}/b/1?side=points#more`);
  await expect(hazards).toContainText("Settles 5 places. You haven’t opened 4 of them.");
  expect(await fits(page)).toEqual([]);
});

for (const size of TWO) test(`one Undo takes back what "All look fine" settled, and nothing that was settled before, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  const marks = new Set(["hazard|1"]), asked: [string, string[]][] = [];
  await slides(page, (v) => { more(v); if (v.role === "creator") { const m = v.batches[0].more!; m.marked = [...marks]; m.rows.find((g) => g.label === "Hazard")!.rows[3].line = 10; } });       // two of them on one line
  await page.route(/\/checks\/(un)?marks$/, async (r) => {
    if (r.request().method() === "GET") return r.fulfill({ json: Object.fromEntries([...marks].map((k) => [k, { user: "demo", at: "2026-12-28T10:00:00" }])) });
    const { keys } = r.request().postDataJSON(), on = !/unmark/.test(r.request().url()) && r.request().method() !== "DELETE";
    asked.push([on ? "fine" : "open", [...keys].sort()]);
    for (const k of keys) if (on) marks.add(k); else marks.delete(k);
    await r.fulfill({ json: { marked: [] } });
  });
  await page.goto(`${await review(page)}/b/1?side=points#more`);
  const group = card(page).locator(".sl-group", { hasText: "Something here may go wrong" }), all = group.getByRole("button", { name: /^All look fine/ }), undo = group.getByRole("button", { name: /^Undo/ });
  await group.locator("h3 button").first().click();
  await group.locator("li").first().locator("div button, div a").first().evaluate((e) => { e.addEventListener("click", (x) => x.preventDefault()); (e as HTMLElement).click(); });
  await expect(group).toContainText("Settles 4 places. You haven’t opened 3 of them.");                         // the other one on that line isn't opened with it
  await page.waitForTimeout(500);
  await part(page, "Explanation");
  const was = (await all.boundingBox())!, first = (await group.locator("li").first().boundingBox())!.y;
  await page.mouse.dblclick(was.x + was.width / 2, was.y + was.height / 2);                                      // the second press hits no Undo
  await expect(undo).toBeVisible();
  await page.waitForTimeout(500);
  await expect(undo).toBeVisible();
  await expect(group.getByText(/^Looks fine to/)).toHaveCount(5);
  await expect(group).toContainText("4 places settled.");
  const now = (await undo.boundingBox())!;
  expect([now.y, now.x + now.width]).toEqual([was.y, was.x + was.width]);
  expect((await group.locator("li").first().boundingBox())!.y).toBe(first);
  await undo.click();
  await expect(all).toBeVisible();
  await expect(undo).toHaveCount(0);
  await expect(group.getByText(/^Looks fine to/)).toHaveCount(1);
  const four = ["hazard|0", "hazard|2", "hazard|3", "hazard|4"];
  expect(asked).toEqual([["fine", four], ["open", four]]);
  await page.waitForTimeout(700);
  await all.focus();                                                                                           // the same with the keys, whose focus stays
  await page.keyboard.press("Enter");
  await page.waitForTimeout(200);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(300);
  await expect(undo).toBeFocused();
  expect(asked).toHaveLength(3);
  expect(await fits(page)).toEqual([]);
});

/** The checks that the creator marks, kept here as the server keeps them, for a page with `groups` of other places alone. `refuse`: the server says no. */
async function marking(page: Page, groups: { label: string; text: string; keys: string[] }[]) {
  const it = { marks: new Set<string>(), asked: [] as [string, string[]][], refuse: false };
  await slides(page, (v) => {
    more(v);
    if (v.role === "creator") Object.assign(v.batches[0].more!, { marked: [...it.marks], unjudged: [], effects: [], unknown: [],
      rows: groups.map(({ label, text, keys }) => ({ label, text, at: "", shown: 3, rows: keys.map((check, i) => ({ at: "", check, text: `${check} here`, path: "service/logger.c", line: 10 + i })) })) });
  });
  await page.route(/\/checks\/(un)?marks$/, async (r) => {
    if (r.request().method() === "GET") return r.fulfill({ json: Object.fromEntries([...it.marks].map((k) => [k, { user: "demo", at: "2026-12-28T10:00:00" }])) });
    if (it.refuse) return r.fulfill({ status: 500, json: { detail: "No room." } });
    const { keys } = r.request().postDataJSON(), on = !/unmark/.test(r.request().url()) && r.request().method() !== "DELETE";
    it.asked.push([on ? "fine" : "open", [...keys].sort()]);
    for (const k of keys) if (on) it.marks.add(k); else it.marks.delete(k);
    await r.fulfill({ json: { marked: [] } });
  });
  await page.goto(`${await review(page)}/b/1?side=points#more`);
  await expect(card(page).locator(".sl-group")).toHaveCount(groups.length + 1);                                // and what the AI wasn't shown
  return it;
}
const A = ["a|0", "a|1", "a|2"], B = ["b|0", "b|1", "b|2", "b|3", "b|4"];
const undoOf = (g: Locator) => g.getByRole("button", { name: /^Undo: / }), allOf = (g: Locator) => g.getByRole("button", { name: /^All look fine/ });

for (const order of ["the first and then the second", "the second and then the first"]) test(`two groups of one name each take back their own, pressed ${order}`, async ({ page }) => {
  const it = await marking(page, [{ label: "Hazard", text: "", keys: A }, { label: "Hazard", text: "These say the same.", keys: B }]);
  const both = card(page).locator(".sl-group"), turns = [[both.nth(0), A], [both.nth(1), B]] as [Locator, string[]][];
  if (order.startsWith("the second")) turns.reverse();
  const [[one, its], [two, others]] = turns;
  await allOf(one).click();
  await expect(undoOf(one)).toBeFocused();
  await expect(one).toContainText(`${its.length} places settled.`);
  await expect(allOf(two)).toBeVisible();
  await expect(undoOf(two)).toHaveCount(0);
  await allOf(two).click();
  await expect(undoOf(two)).toBeFocused();
  await expect(two).toContainText(`${others.length} places settled.`);
  await expect(one).toContainText(`${its.length} places settled.`);
  await page.waitForTimeout(700);
  await undoOf(one).click();
  await expect(allOf(one)).toBeFocused();
  await expect(two).toContainText(`${others.length} places settled.`);
  await undoOf(two).click();
  await expect(allOf(two)).toBeVisible();
  expect(it.asked).toEqual([["fine", its], ["fine", others], ["open", its], ["open", others]]);
});

test("a group with one open place has no Undo for what another of its name settled", async ({ page }) => {
  const it = await marking(page, [{ label: "Hazard", text: "", keys: ["a|0"] }, { label: "Hazard", text: "These say the same.", keys: B }]);
  const both = card(page).locator(".sl-group");
  await allOf(both.nth(1)).click();
  await expect(undoOf(both.nth(1))).toBeVisible();
  await expect(both.nth(0).getByRole("button", { name: /^Looks fine: / })).toBeVisible();
  await expect(undoOf(both.nth(0))).toHaveCount(0);
  expect(it.asked).toEqual([["fine", B]]);
});

test("while the places of one group are on their way, another of its name can be pressed", async ({ page }) => {
  await marking(page, [{ label: "Hazard", text: "", keys: A }, { label: "Hazard", text: "These say the same.", keys: B }]);
  const both = card(page).locator(".sl-group");
  let go = () => { /* set below */ };
  const wait = new Promise<void>((done) => { go = done; });
  await page.route(/\/checks\/marks$/, async (r) => { if (r.request().method() !== "GET") await wait; await r.fallback(); });
  await allOf(both.nth(0)).click();
  await expect(allOf(both.nth(0))).toHaveAttribute("aria-disabled", "true");
  await expect(allOf(both.nth(1))).not.toHaveAttribute("aria-disabled", "true");
  go();
  await expect(undoOf(both.nth(0))).toBeVisible();
});

test("a press that is refused has no Undo, also when its places are settled in Explore later", async ({ page }) => {
  const it = await marking(page, [{ label: "Hazard", text: "", keys: A }]), group = card(page).locator(".sl-group").first();
  it.refuse = true;
  await allOf(group).click();
  await expect(card(page).getByRole("alert")).toBeVisible();
  await expect(allOf(group)).toBeVisible();
  it.refuse = false;
  for (const k of A) it.marks.add(k);                                                                          // in another window
  await page.evaluate(() => { window.dispatchEvent(new Event("focus")); });
  await expect(group.locator(".sl-fine")).toHaveCount(3);
  await expect(undoOf(group)).toHaveCount(0);
});

test("what was opened again elsewhere is no part of Undo, also when it is settled there once more", async ({ page }) => {
  const it = await marking(page, [{ label: "Hazard", text: "", keys: A }]), group = card(page).locator(".sl-group").first(), look = () => page.evaluate(() => { window.dispatchEvent(new Event("focus")); });
  await allOf(group).click();
  await expect(group).toContainText("3 places settled.");
  it.marks.delete("a|1");
  await look();
  await expect(group).toContainText("2 places settled.");
  it.marks.add("a|1");
  await look();
  await expect(group.getByText(/^Looks fine to/)).toHaveCount(3);
  await expect(group).toContainText("2 places settled.");
});

test("a place that couldn't be opened again stays in what Undo takes back", async ({ page }) => {
  const it = await marking(page, [{ label: "Hazard", text: "", keys: A }]), group = card(page).locator(".sl-group").first();
  await allOf(group).click();
  await expect(group).toContainText("3 places settled.");
  it.refuse = true;
  await group.getByRole("button", { name: /^Reopen: a\|1/ }).click();
  await expect(card(page).getByRole("alert")).toBeVisible();
  await expect(group).toContainText("3 places settled.");
  it.refuse = false;
  await group.getByRole("button", { name: /^Reopen: a\|0/ }).click();
  await expect(group).toContainText("2 places settled.");
  await undoOf(group).click();
  await expect(allOf(group)).toBeVisible();
  expect(it.asked).toEqual([["fine", A], ["open", ["a|0"]], ["open", ["a|1", "a|2"]]]);
});

// ------------------------------------------------------------------ comments
for (const size of TWO) test(`once a comment on the whole review is sent, the keyboard is at it, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await page.goto(`${await review(page)}?side=reviewers#comments`);
  const all = page.getByRole("region", { name: "On the whole review" }), box = all.locator("textarea").last(), words = `Is this ready at ${size.width}?`;
  await expect(page.locator(".sl-comments")).not.toContainText("on their way");
  await box.fill(words);
  await all.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(all.locator(".comment", { hasText: words })).toBeFocused();
  await expect(all.locator(".comment", { hasText: words })).toBeInViewport();
  await box.fill(`${words} Again.`);                                                                           // with the keys they stay in the box, and write on
  await page.keyboard.press("Control+Enter");
  await expect(all.locator(".comment", { hasText: "Again." })).toBeVisible();
  await expect(box).toBeFocused();
  await expect(box).toHaveValue("");
  await forget(page);
});

test("the button that sends a comment on the whole review stays where it is while it is written", async ({ page }) => {
  for (const side of ["?side=points", "?side=reviewers"]) {
    await page.goto(`${await review(page)}${side}#comments`);
    await expect(page.locator(".sl-comments")).not.toContainText("on their way");
    const all = page.getByRole("region", { name: "On the whole review" }), box = all.getByRole("textbox"), send = all.getByRole("button", { name: /^(Send|Comment|Post)/ }).first(), was = await box.boundingBox(), high = (await send.boundingBox())!.y;
    await box.fill("Is this ready?");
    await page.waitForTimeout(200);
    expect(await box.boundingBox(), side).toEqual(was);
    expect((await send.boundingBox())!.y, side).toBe(high);
    await expect(page.getByRole("region", { name: "Not sent yet" })).toHaveCount(0);
    await box.fill("");
  }
});

for (const size of TWO) test(`the solution says how many comments the reader has made on lines of the batch, and leads to each, at ${size.width}`, async ({ page }) => {
  await page.setViewportSize(size);
  await slides(page, seven);
  await page.route(/\/file\?.*(twice|long|gone|uart\.h|flash|docs)/, (r) => r.fulfill({ status: 404, json: { detail: "gone" } }));
  const base = await review(page);
  await page.route(COMMENTS, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const res = await route.fetch(), j = await res.json(), c = (id: number, author: string, path: string, line: number, text: string) => ({ id, review_id: 1, parent_id: null, author, body: `Said ${id}`, anchor_kind: "line", resolved: false, created_at: "2026-12-28T10:00:00", edited_at: null, ai_meta: null, anchor: { path: `//fixture/${path}`, line, side: "new", text } });
    await route.fulfill({ response: res, json: [...j, c(9101, "demo", SEVEN[5], 3, "    port.write(3)"), c(9102, "demo", SEVEN[2], 9, "    step(9);"), c(9103, "ana", SEVEN[2], 11, "    step(11);")] });
  });
  await page.goto(`${base}/b/1?side=reviewers#solution`);
  const mine = page.locator(".sl-topic.open").getByRole("button", { name: "Your 2 comments" });
  await expect(mine).toBeVisible();
  await expect(page.locator(".sl-topic.open").getByRole("button", { name: "Looks good" })).toBeVisible();
  const seen: (string | null)[] = [];
  for (let i = 0; i < 2; i++) {
    await part(page, "Explanation");
    await mine.click();
    await expect(code(page)).toBeVisible();
    await expect.poll(() => inView(page, "marked")).toBe(true);
    seen.push(await marked(page).first().getAttribute("data-key"));
  }
  expect(seen.sort()).toEqual([`${SEVEN[2]}|new|9`, `${SEVEN[5]}|new|3`]);
  expect(await fits(page)).toEqual([]);
  await expect(file(page, SEVEN[2])).toContainText("Said 9102");
});

// ------------------------------------------------------------------ what the creator answers
const states: Record<string, "open" | "fine"> = {};
const reason = (v: SlidesView) => {
  if (v.role !== "creator") return;
  const b = v.batches[0], p = b.points!.find((x) => x.kind === "reason")!;
  b.points = [{ ...p, key: `point-${"c".repeat(20)}` }, { ...p, key: `point-${"d".repeat(20)}`, kind: "check", lines: b.points!.find((x) => x.lines.length)!.lines, title: "The message says 64", about: "", what: "The message says “at most 64 bytes”.", hit: "The code refuses 64 bytes already.", ask: "Is “at most 64 bytes” still right?" }];
  for (const p of b.points) Object.assign(p, { state: states[p.key] ?? "open", by: states[p.key] ? "demo" : "" });
};
test("a missing reason has a second answer, and a message that the code contradicts is answered like a check", async ({ page }) => {
  await slides(page, reason);
  await page.goto(`${await review(page)}/b/1?side=points`);
  await expect(card(page).locator("footer .sl-acts > button").first()).toHaveText("Write the reason");
  const asked: unknown[] = [];
  await page.route("**/points/point-*", async (r) => { asked.push([r.request().method(), r.request().postDataJSON()]); const key = r.request().url().split("/").pop()!; states[key] = r.request().method() === "PUT" ? "fine" : "open"; await r.fulfill({ json: { key, state: states[key], by: "demo", said: "", again: false, comment: null } }); });
  await press(page, "Nothing to add").click();
  await expect(card(page).locator(".sl-became")).toHaveText("Nothing to add");
  await expect(page.locator(".sl-items li").first()).toContainText("Nothing to add");
  await expect(card(page)).not.toContainText("Say why");
  await press(page, "Undo").click();
  await expect(press(page, "Nothing to add")).toBeVisible();
  expect(asked).toEqual([["PUT", { state: "fine", text: "" }], ["DELETE", null]]);
  await next(page).click();
  await expect(card(page).locator(".sl-tag")).toHaveText("Check");
  await expect(card(page)).toContainText("The message says “at most 64 bytes”.");
  await expect(card(page)).toContainText("The code refuses 64 bytes already.");
  await expect(press(page, "I’ll fix it")).toBeVisible();
  await expect(press(page, "Fine as it is")).toBeVisible();
  await expect(press(page, "Write the reason")).toHaveCount(0);
  await press(page, "More for this point").click();
  await expect(page.getByRole("menuitem")).toHaveText(["Write an answer", "Ask the reviewers"]);
  await page.getByRole("menuitem", { name: "Write an answer" }).click();
  await expect(card(page).getByRole("textbox")).toBeFocused();
});

test("a point that is answered has one ⋯, with all that is rarely wanted of it", async ({ page }) => {
  let kind: "check" | "reason" = "check";
  await slides(page, (v) => { const p = v.role === "creator" && v.batches[0].points?.[0]; if (p) Object.assign(p, { kind, state: "answered", by: "demo", said: "It is 64 now.", cl: v.batches[0].changelists[0].cl, ask: "Is that still right?" }); });
  const base = await review(page);
  for (const [of, name, items] of [["check", "More for this point", ["Ask the reviewers", "Take it back"]], ["reason", "More for this answer", ["Take it back"]]] as const) {
    kind = of;
    await page.goto("about:blank");
    await page.goto(`${base}/b/1?side=points`);
    const acts = card(page).locator(".sl-acts");
    await expect(acts.getByRole("button", { name: "Change it" })).toBeVisible();
    await expect(acts.getByRole("button", { name: /^More/ })).toHaveCount(1);
    await acts.getByRole("button", { name, exact: true }).click();
    await expect(page.getByRole("menuitem")).toHaveText([...items]);
  }
});

// ------------------------------------------------------------------ a phone's overview and menu
test("on a phone every row of the overview names its batch, and says beside it what became of the point", async ({ page }) => {
  await page.setViewportSize(TWO[1]);
  await slides(page, (v) => { for (const b of v.batches) for (const p of b.points ?? []) if (p.kind === "check") Object.assign(p, { state: "fine", by: "demo" }); });
  await page.goto(`${await review(page)}?side=points`);
  const rows = page.locator(".sl-list ol li"), shorts = ["Long writes refused", "Logger level", "UART struct grows", "Engine steps by 3"];
  await expect(rows.first()).toBeVisible();
  const all = await rows.count();
  expect(all).toBeGreaterThan(4);
  for (let i = 0; i < all; i++) { await expect(rows.nth(i).locator("small")).toBeVisible(); await expect(rows.nth(i).locator("small")).toHaveText(new RegExp(shorts.join("|"))); }
  await expect(rows.locator("small", { hasText: "Fine as it is" })).toContainText("Long writes refused");
  expect(await fits(page)).toEqual([]);
});

test("on a phone the button of the menu stays where it is when the menu is open", async ({ page }) => {
  await page.setViewportSize(TWO[1]);
  for (const where of ["", "/b/1"]) {
    await page.goto(`${await review(page)}${where}`);
    await expect(next(page)).toBeVisible();
    await page.waitForTimeout(500);                                                                             // what the bar says of the review comes late
    const menu = page.getByRole("button", { name: "Menu", exact: true }), was = await menu.boundingBox(), head = await page.locator(".sl-tabs").boundingBox();
    await menu.click();
    await expect(page.locator(".topbar nav")).toBeVisible();
    expect(await menu.boundingBox()).toEqual(was);
    expect(await page.locator(".sl-tabs").boundingBox()).toEqual(head);
    await expect(page.locator(".topbar nav").getByRole("link", { name: "Reviews" })).toBeInViewport();
    await menu.click();
    await expect(page.locator(".topbar nav")).toBeHidden();
  }
});

test("on a phone a tap elsewhere, Escape and going on shut the menu, and so they do the menus behind a ⋯", async ({ browser }) => {
  const page = await (await browser.newContext({ baseURL: GUIDED, viewport: TWO[1], hasTouch: true, isMobile: true })).newPage();
  await page.goto(`${await review(page)}/b/1`);
  await expect(next(page)).toBeVisible();
  const menu = page.getByRole("button", { name: "Menu", exact: true }), nav = page.locator(".topbar nav"), rest = page.getByRole("button", { name: /^Review menu/ }), list = page.getByRole("menu"), address = page.url();
  for (const [button, open] of [[menu, nav], [rest, list]] as const) {
    await button.tap();
    await expect(open).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(open).toBeHidden();
    await expect(button).toBeFocused();
    await button.tap();
    await expect(open).toBeVisible();
    await page.touchscreen.tap(195, 600);
    await expect(open).toBeHidden();
    await button.tap();
    await expect(open).toBeVisible();
    await button.tap();
    await expect(open).toBeHidden();
  }
  expect(page.url()).toBe(address);
  await menu.tap();
  await page.evaluate(() => (document.activeElement as HTMLElement).blur());
  await page.keyboard.press("ArrowRight");                                                                     // on, by the keys
  await expect(page).not.toHaveURL(address);
  await expect(nav).toBeHidden();
  await menu.tap();
  await nav.getByRole("link", { name: "Reviews" }).tap();                                                       // what is in it still leads there
  await expect(page).toHaveURL(/\/$/);
  await expect(nav).toBeHidden();
  await page.context().close();
});
