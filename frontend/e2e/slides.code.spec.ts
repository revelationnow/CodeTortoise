import { expect, type Page } from "@playwright/test";
import type { CodeRow } from "../src/guided/types";
import { GUIDED, test } from "./helpers";
import { change, code, file, fits, forget, next, review, SIZES, slides } from "./slides.helpers";

/** The code of a slide as a diff that is talked about (spec 2026-12-27-issue-then-solution §3), where a file is long, shared by batches, or can't be had. */

test.use({ baseURL: GUIDED, viewport: SIZES[0] });
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); await forget(page); });           // what the tests share is as it was
const UART = "driver/uart.c", at = (page: Page, no: number) => file(page, UART).locator(`[data-line="${UART}|new|${no}"]`);

test("a line's box is opened and shut with the keyboard, and the lines are gone through with the arrows", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1#solution`);
  const row = page.locator('.gd-line[data-new="18"]').first(), box = page.locator(".gd-thread .gd-box textarea");
  await row.click();
  await expect(box).toBeFocused();
  await page.keyboard.press("Escape");                                             // nothing in it: gone, and the focus is on the line
  await expect(box).toHaveCount(0);
  await expect(row.locator("[data-line]")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(at(page, 19)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(box).toBeFocused();
});

test("everything on a slide and on the overview is reached with the keyboard, and shows that it is", async ({ page }) => {
  const base = await review(page);
  for (const address of ["", "#comments", "/b/1#solution"]) {
    await page.goto("about:blank");
    await page.goto(base + address);
    await expect(next(page)).toBeVisible();
    await page.waitForLoadState("networkidle");
    const missed = () => page.locator("main").evaluate((m) => [...m.querySelectorAll<HTMLElement>("a, button:enabled, textarea, [tabindex='0']")]
      .filter((e) => e.checkVisibility() && !e.dataset.met).map((e) => (e.ariaLabel || e.textContent!).slice(0, 40)));
    const dark: string[] = [];
    for (let i = 0; i < 120 && (await missed()).length; i++) {
      await page.keyboard.press("Tab");
      const now = await page.evaluate(() => {
        const e = document.activeElement as HTMLElement, s = getComputedStyle(e);
        if (!e.closest("main")) return null;
        e.dataset.met = "1";
        return { lit: s.outlineStyle !== "none" || s.boxShadow !== "none", name: e.ariaLabel || e.textContent! };
      });
      if (now && !now.lit) dark.push(now.name.slice(0, 40));
    }
    expect(await missed(), address).toEqual([]);
    expect(dark, address).toEqual([]);
  }
});

test("a character that can't be seen, and turns the code round, is spelled out", async ({ page }) => {
  await slides(page, (v) => { v.batches[0].files[0].hunks[0].rows[0].text = "int a;\u202e b"; v.batches[0].solution!.title = "Reads\u202e well"; });
  await page.goto(`${await review(page)}/b/1#solution`);
  await expect(change(page)).toContainText("int a;‹U+202E› b");
  await expect(page.locator(".sl-topic.open")).toContainText("Reads‹U+202E› well");
  await expect(next(page)).toBeVisible();
});

test("lines folded in the code that the change reaches open, and the focus goes to them", async ({ page }) => {
  const plain = (n: number): CodeRow[] => Array.from({ length: n }, (_, i) => ({ old: 100 + i, new: 100 + i, text: `x = ${100 + i};`, mark: "", cl: null, marks: [] }));
  await slides(page, (v) => {
    const r = v.batches[0].reached[0];
    v.batches[0].reached = [{ ...r, path: "z/far.c", rows: plain(30), folds: [{ first: 2, last: 8, text: "6 more lines" }, { first: 25, last: 30, text: "5 last lines" }] }];
  });
  await page.goto(`${await review(page)}/b/1`);
  await change(page).getByRole("button", { name: /^Code this change reaches/ }).click();
  const far = (no: number) => change(page).locator(`[data-line="z/far.c|new|${no}"]`);
  await expect(far(102)).toHaveCount(0);
  await change(page).getByRole("button", { name: "6 more lines" }).focus();
  await page.keyboard.press("Enter");
  await expect(far(102)).toBeFocused();
  await expect(far(107)).toBeVisible();
  await change(page).getByRole("button", { name: "5 last lines" }).click();
  await expect(far(125)).toBeFocused();
});

test("without the file's text the code is the changed lines, each stretch with its changelist", async ({ page }) => {
  await page.route("**/api/reviews/*/file?*", (r) => r.fulfill({ status: 404, body: "{}" }));
  const asked = page.waitForResponse(/\/file\?/);
  await page.goto(`${await review(page)}/b/1#solution`);
  await asked;
  const uart = file(page, UART);
  await expect(uart.locator(".gd-line")).toHaveCount(10);
  await expect(uart.locator(".sl-gap")).toHaveCount(0);
  await page.getByRole("button", { name: "Side by side" }).click();
  await expect(uart.locator(".gd-two")).toHaveCount(9);
  expect(await fits(page)).toEqual([]);
});

test("what another batch removed stands in a batch's code as not of this batch, in both layouts", async ({ page }) => {
  await slides(page, (v) => {                                                      // the old loop of uart.c goes to batch 4
    const f = v.batches[0].files.find((x) => x.path === UART)!, [first] = f.hunks, theirs = first.rows.filter((r) => r.mark === "del");
    f.hunks[0] = { ...first, rows: first.rows.filter((r) => r.mark !== "del") };
    v.batches[3].files.push({ path: UART, hunks: [{ ...first, rows: theirs }], also: [1] });
  });
  const base = await review(page);
  await page.goto(`${base}/b/1#solution`);
  const uart = file(page, UART), gone = uart.locator(`.gd-line[data-key="${UART}|old|14"]`);
  await expect(gone).toHaveClass(/ o/);
  await expect(gone).toContainText("for (i = 0; i < len; i++)");
  await expect(gone.locator(".sg")).toHaveText("~−");
  await expect(gone.locator(".vh")).toHaveText("changed, but not in this batch, removed:");
  await expect(uart.locator(".gd-line.d")).toHaveCount(0);
  await gone.click();
  await page.locator(".gd-thread textarea").fill("Why did this go?");
  await page.locator(".gd-thread").getByRole("button", { name: "Comment", exact: true }).click();
  await expect(uart.locator(".thread")).toContainText("Why did this go?");
  const said = await (await page.request.get(`/api${base.replace("/r/", "/reviews/")}/comments`)).json();
  expect(said.at(-1).anchor).toMatchObject({ cl: 101, side: "old", line: 14 });
  await page.getByRole("button", { name: "Side by side" }).click();
  const pair = uart.locator(".gd-two", { has: page.locator(`[data-key="${UART}|old|14"]`) });
  await expect(pair.locator(":scope > :first-child")).toHaveAttribute("data-key", `${UART}|old|14`);
  await expect(pair.locator(":scope > :last-child")).toHaveClass(/ a/);
  await expect(gone.locator(".sg")).toHaveText("~");                               // on the left, where all is as it was before
  await expect(uart.locator(".thread")).toContainText("Why did this go?");
});

test("folded lines that another batch changed aren't called unchanged", async ({ page }) => {
  await slides(page, (v) => {                                                      // the last line that uart.c gains is batch 4's, the others stay batch 1's
    const f = v.batches[0].files.find((x) => x.path === UART)!, [first] = f.hunks, last = first.rows.filter((r) => r.mark === "add").at(-1)!;
    f.hunks[0] = { ...first, rows: first.rows.filter((r) => r !== last) };
    v.batches[3].files.push({ path: UART, hunks: [{ ...first, rows: [last] }], also: [1] });
  });
  const base = await review(page);
  for (const how of ["one column", "Side by side"]) {
    await page.goto("about:blank");
    await page.goto(`${base}/b/4`);
    const uart = file(page, UART), gap = uart.locator(".sl-gap").first(), others = uart.locator(".gd-line.o:not([aria-hidden])");
    if (how === "Side by side") await page.getByRole("button", { name: how }).click();
    await expect(gap).toContainText("changed in another batch");
    const [, all, theirs] = /^(\d+) lines, (\d+) changed in another batch, then uart_send\(\)/.exec(await gap.innerText())!.map(Number), before = await others.count();
    expect(theirs).toBeGreaterThan(2);
    expect(all).toBeGreaterThan(theirs);
    await expect(uart.locator(".sl-gap").last()).toContainText(/^\d+ unchanged lines?/);
    await gap.getByRole("button", { name: `Show all ${all} lines` }).click();
    await expect(others).toHaveCount(before + theirs);
  }
});

test("more of a file of many thousand changed lines goes on at its next line", async ({ page }) => {
  const after = Array.from({ length: 4600 }, (_, i) => `int v${i + 1};`), text = (lines: string[]) => `${lines.join("\n")}\n`;
  await slides(page, (v) => {
    const b = v.batches[0], f = b.files.find((x) => x.path === UART)!, [h] = f.hunks;
    f.hunks = [{ ...h, rows: after.slice(0, 4500).map((t, i) => ({ old: null, new: i + 1, text: t, mark: "add", cl: 101, marks: [] })) }];
    Object.assign(b, { files: [f], reached: [] });
    for (const t of [b.issue!, b.solution!]) t.lines = [];
  });
  await page.route(/\/file\?/, async (r) => {
    const res = await r.fetch();
    await r.fulfill({ response: res, json: { ...(await res.json()), before: text(after.slice(4500)), after: text(after) } });
  });
  await page.goto(`${await review(page)}/b/1#solution`);
  await expect(at(page, 4000)).toBeAttached({ timeout: 20_000 });
  await expect(at(page, 4001)).toHaveCount(0);
  await change(page).getByRole("button", { name: /^Show \d+ more of/ }).press("Enter");
  await expect(at(page, 4001)).toBeFocused();
  await expect(change(page).getByText("97 unchanged lines")).toBeAttached();        // and three round the last change
  expect(await code(page).evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
});
