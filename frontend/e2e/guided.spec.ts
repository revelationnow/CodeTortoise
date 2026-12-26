import { expect, type Locator, type Page } from "@playwright/test";
import { expectNamed, GUIDED, login, reviewMenu, sideways, test } from "./helpers";

/** A review with AI opens as a guided read (spec 2026-12-24-guided-read §3, §5), here by the fake model: what each chapter says is
 * backend/tests/scripted_llm.py's. */

test.use({ baseURL: GUIDED, viewport: { width: 1280, height: 900 } });

const HEADLINE = "Sending over 64 bytes to the UART now fails, and the failure is counted";
const TITLES = ["Long writes are refused and counted", "The logger gets a level", "The UART struct grows, and registers become unsigned",
  "The engine steps by 3, not 2"];
const headline = (page: Page) => page.getByRole("heading", { level: 1, name: HEADLINE });
const chapter = (page: Page, n: number) => page.getByRole("region", { name: new RegExp(`^${n}\\. `) });
const fold = (at: Locator, name: string | RegExp) => at.locator("summary", { hasText: name }).first();
const files = (page: Page) => page.getByRole("region", { name: "Changed files" });
const line = (page: Page) => page.locator(".gd-state");

/** The demo's changelists reviewed, with the read made; its address. `design_context` can ask the fake model for less. */
async function readReview(page: Page, design_context = ""): Promise<string> {
  await login(page);
  const made = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context } });
  expect(made.ok()).toBe(true);
  const { id } = await made.json();
  await expect.poll(async () => (await (await page.request.get(`/api/reviews/${id}`)).json()).guided, { timeout: 90_000 })
    .toMatchObject({ state: "ready", read: true });
  return `/r/${id}`;
}

/** Serves the review with this `guided`, which the test can change while the page is open. */
async function says(page: Page, base: string, guided: { state: string; why?: string; read: boolean }) {
  const now = { why: "", scenes: "none", ...guided };
  await page.route(`**/api${base.replace("/r/", "/reviews/")}`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: { ...j, guided: { ...now } } });
  });
  return now;
}

/** Serves the review's read with `edit` applied. */
async function readWith(page: Page, edit: (view: any) => void) {
  await page.route("**/api/reviews/*/guided", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const res = await route.fetch(), j = await res.json();
    edit(j);
    await route.fulfill({ response: res, json: j });
  });
}

test("a review opens on its explanation: the whole change, its batches, and a chapter for each", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Five changelists, in four batches" })).toBeVisible();
  const rows = page.locator(".gd-batches > li");
  await expect(rows).toHaveCount(4);
  for (const [i, t] of TITLES.entries()) {
    await expect(rows.nth(i).getByRole("link", { name: `Batch ${i + 1}: Written by AI: ${t}` })).toBeVisible();
    await expect(chapter(page, i + 1).getByRole("heading", { level: 2 })).toHaveText(`${i + 1}. Written by AI: ${t}`);
  }
  await expect(rows.first()).toContainText("“uart: count tx stats and report overflow”");
  await expect(rows.first()).toContainText("Reaches 4 functions");
  const map = page.getByRole("region", { name: "How this code works, and where the batches land" });
  await expect(map.locator(".box strong")).toHaveText(["app", "service", "driver", "hal"]);

  const text = await page.locator("main").innerText();
  expect(text.match(/\b[A-Z]\d+\b|\b(thread|story|stories|flow|piece)\b/gi) ?? []).toEqual([]);
  await expectNamed(page);
});

test("a changed result is followed to the code that gets it", async ({ page }) => {
  await page.goto(await readReview(page));
  const one = chapter(page, 1).getByRole("region", { name: "Follow the change to the code it reaches" });
  const pair = one.locator(".gd-pair").first(), places = pair.locator(".gd-right > .gd-snip");
  await expect(pair.locator(".gd-left mark", { hasText: "return -2" })).toHaveAttribute("data-ns", "1");
  await expect(places).toHaveCount(3);
  await expect(places.nth(0)).toContainText("Copes. This branch could not run before.");
  await expect(places.nth(1)).toContainText("Ignores it. It always sends 1 byte");
  await expect(places.nth(2)).toContainText("Side effect. A refused write now makes the program exit with an error.");
  await expect(places.nth(0).locator("mark")).toHaveText("uart_send(lg->uart, msg, len)");

  // each line ends at the edge of the place it is for, beside the marked expression, and does so again on a narrower screen
  const joined = () => pair.evaluate((el) => {
    const o = el.getBoundingClientRect();
    const ends = [...el.querySelectorAll<SVGPathElement>("svg .to")].map((p) => {
      const e = p.getPointAtLength(p.getTotalLength());
      return [Math.round(e.x + 6), Math.round(e.y)];
    });
    const marks = [...el.querySelectorAll(".gd-right mark")].map((m) => {
      const b = m.getBoundingClientRect(), s = m.closest(".gd-snip")!.getBoundingClientRect();
      return [Math.round(s.left - o.left), Math.round(b.top + b.height / 2 - o.top)];
    });
    return ends.length === 3 && marks.every((m) => ends.some((e) => Math.abs(e[0] - m[0]) <= 1 && Math.abs(e[1] - m[1]) <= 1));
  });
  await expect.poll(joined).toBe(true);
  await page.setViewportSize({ width: 1000, height: 900 });
  await expect.poll(joined).toBe(true);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(pair.locator("svg")).toHaveCount(0);
  await expect(places.nth(2).locator(".gd-from")).toContainText("*err += 1");
});

test("places alike fold, and the one that is used differently comes first", async ({ page }) => {
  await readReview(page).then((base) => page.goto(base));
  const one = chapter(page, 1);
  await expect(fold(one, "1 more, used differently")).toBeVisible();
  await expect(one.locator(".gd-snip h4", { hasText: "logger_status" })).toHaveCount(0);
  const two = chapter(page, 2).locator(".gd-pair").first(), more = fold(two, "2 more like this");
  const lines = two.locator("svg .to");
  await expect(lines).toHaveCount(3);
  await more.click();
  await expect(lines).toHaveCount(5);                      // drawn again for what the fold holds
  await more.click();
  await expect(lines).toHaveCount(3);
});

test("the places alike fold below the unlike one, however many there are", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {
    const g = v.chapters[0].groups, like = g[0].sets[0].places[1], odd = g[0].sets[0].places[2];
    g[0].sets[0].places = [odd, ...Array(27).fill(like)];
    g[0].sets[0].shown = 1;
  });
  await page.goto(base);
  const places = chapter(page, 1).locator(".gd-pair").first().locator(".gd-right").first();
  await expect(places.locator("> .gd-snip")).toHaveCount(1);
  await expect(places.locator("> .gd-snip")).toContainText("Side effect.");
  await expect(fold(places, "27 more like this")).toBeVisible();
});

test("a batch without an explanation shows its plain changes, and the owner can try again", async ({ page }) => {
  const base = await readReview(page, "Leave the engine unexplained.");
  await page.goto(base);
  const four = page.locator("#batch-4");
  await expect(four).toContainText("This batch has no explanation.");
  await expect(four.locator(".gd-changes")).toHaveAttribute("open", "");
  await expect(four.locator(".gd-line.a, .gd-line.d")).not.toHaveCount(0);
  await expect(chapter(page, 1)).toContainText("Side effect.");
  const asked = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith(`${base.slice(3)}/guided`));
  await four.getByRole("button", { name: "Try again" }).click();
  await asked;
  await expect(headline(page)).toBeVisible();              // the read there is stays on the screen
});

test("while the explanation is written the page is the changes, and never swaps under its reader", async ({ page }) => {
  const base = await readReview(page), now = await says(page, base, { state: "making", read: false });
  await page.goto(base);
  await expect(line(page)).toHaveText("The explanation is being written.");
  await expect(files(page).getByRole("link").first()).toBeVisible();
  await page.locator(".bd-ln.a", { hasText: "return -2;" }).first().click();
  const box = page.locator(".bd-thread").getByPlaceholder("Leave a comment…");
  await box.fill("Why two?");

  Object.assign(now, { state: "ready", read: true });
  await expect(line(page)).toContainText("The explanation is ready.");
  await page.waitForTimeout(2500);                         // past another look at the review: still the reader's page
  await expect(box).toHaveValue("Why two?");
  await expect(headline(page)).toHaveCount(0);
  await line(page).getByRole("button", { name: "Show it" }).click();
  await expect(headline(page)).toBeFocused();
  await expect(files(page)).toHaveCount(0);
  await expect(line(page)).toHaveText("");
});

test("a read on the screen stays while another is made, and the new one is offered", async ({ page }) => {
  const base = await readReview(page), now = await says(page, base, { state: "making", read: true });
  let title = HEADLINE;
  await readWith(page, (v) => { v.headline = title; });
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  await expect(line(page)).toHaveText("A new explanation is being written. This one stays until you open the new one.");
  title = "Another headline";
  Object.assign(now, { state: "ready" });
  await expect(line(page)).toContainText("A new explanation is ready.");
  await expect(headline(page)).toBeVisible();
  await line(page).getByRole("button", { name: "Show it" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Written by AI: Another headline");
});

test("an explanation that failed says why, and only the owner can try again", async ({ page, browser }) => {
  const base = await readReview(page);
  await says(page, base, { state: "failed", why: "the model didn't answer", read: false });
  await page.goto(base);
  await expect(line(page)).toContainText("The explanation failed: the model didn't answer.");
  await expect(files(page).getByRole("link").first()).toBeVisible();
  await page.route("**/api/reviews/*/guided", (r) => r.fulfill({ status: 409, json: { detail: "the review is running" } }));
  await line(page).getByRole("button", { name: "Try again" }).click();
  await expect(line(page).getByRole("alert")).toContainText("the review is running");

  const other = await (await browser.newContext({ baseURL: GUIDED })).newPage();
  await login(other, "guest");
  await says(other, base, { state: "failed", why: "the model didn't answer", read: false });
  await other.goto(base);
  await expect(line(other)).toContainText("The explanation failed");
  await expect(other.getByRole("button", { name: /Try again|Re-run/ })).toHaveCount(0);
  await other.unrouteAll({ behavior: "ignoreErrors" });
  await other.context().close();
});

test("a failed retry keeps the read there is, with the reason for its owner", async ({ page }) => {
  const base = await readReview(page);
  await says(page, base, { state: "ready", why: "the model didn't answer", read: true });
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  await expect(line(page)).toContainText("A new explanation couldn't be written: the model didn't answer. This is the one from before.");
  await expect(line(page).getByRole("button", { name: "Try again" })).toBeVisible();
});

test("a review from before guided reads opens as it always did", async ({ page }) => {
  const base = await readReview(page);
  await says(page, base, { state: "old", read: false });
  await page.goto(base);
  await expect(page.locator(".ws-rail")).toBeVisible();
  await expect(page.locator(".gd-page, .ch-page, .ws-guided")).toHaveCount(0);
});

test("the explanation and Explore link to each other, and old links open what they opened", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base);
  await page.getByRole("link", { name: "Explore all code" }).click();
  await expect(page).toHaveURL(new RegExp(`${base}/explore$`));
  await expect(page.locator(".ws-rail")).toBeVisible();
  await page.getByRole("link", { name: "Guided read" }).click();
  await expect(headline(page)).toBeVisible();
  await page.goBack();
  await expect(page.locator(".ws-rail")).toBeVisible();
  for (const old of ["?view=graph", "#map", "#checks", "/i/files"]) {
    await page.goto("/");                                  // a change of the hash alone would load nothing
    await page.goto(base + old);
    await expect(page.locator(".ws-rail"), old).toBeVisible();
    await expect(page.locator(".gd-page"), old).toHaveCount(0);
  }
});

test("a batch has an address, which opens the page at it", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(`${base}/b/3`);
  const title = page.locator("#batch-3-title");
  await expect(title).toBeFocused();
  await expect(title).toBeInViewport();
  await page.goto(base);
  await page.getByRole("link", { name: `Batch 2: Written by AI: ${TITLES[1]}` }).click();
  await expect(page).toHaveURL(new RegExp(`${base}/b/2$`));
  await expect(page.locator("#batch-2-title")).toBeFocused();
  await expect(page.locator("#batch-2-title")).toBeInViewport();
  await page.goBack();
  await expect(headline(page)).toBeInViewport();
});

test("the page's menu holds what is about the review only", async ({ page }) => {
  await page.goto(await readReview(page));
  const menu = await reviewMenu(page);
  await expect(menu.getByRole("menuitem", { name: /Re-run/ })).toBeVisible();
  await expect(menu.getByRole("menuitemcheckbox")).toHaveCount(0);
});

test("the whole page is reached with the keyboard", async ({ page }) => {
  await page.goto(await readReview(page));
  await expect(headline(page)).toBeVisible();
  const missed = () => page.locator("main").evaluate((m) => [...m.querySelectorAll<HTMLElement>("a, button, summary, [tabindex='0']")]
    .filter((e) => e.checkVisibility() && !e.dataset.met).map((e) => e.textContent!.slice(0, 40)));
  const lit: string[] = [];
  for (let i = 0; i < 400 && (await missed()).length; i++) {
    await page.keyboard.press("Tab");
    const at = await page.evaluate(() => {
      const e = document.activeElement as HTMLElement, s = getComputedStyle(e);
      if (!e.closest("main")) return null;
      e.dataset.met = "1";
      return { shut: e.tagName === "SUMMARY" && !(e.parentElement as HTMLDetailsElement).open, lit: s.outlineStyle !== "none", name: e.textContent! };
    });
    if (at && !at.lit) lit.push(at.name.slice(0, 40));
    if (at?.shut) await page.keyboard.press("Enter");      // what it holds has to be reached too
  }
  expect(await missed()).toEqual([]);
  expect(lit).toEqual([]);
  await expect(page.locator(".gd details:not([open])")).toHaveCount(0);
});

for (const width of [390, 1280])
  for (const theme of ["light", "dark"])
    test(`at ${width} px in the ${theme} theme nothing is wider than the screen, and nothing breaks`, async ({ page }) => {
      const broke: string[] = [];
      page.on("pageerror", (e) => broke.push(e.message));
      page.on("console", (m) => { if (m.type() === "error") broke.push(m.text()); });
      const base = await readReview(page), long = "a_name_that_goes_on_without_a_break_".repeat(8);
      broke.length = 0;                                    // signing in asks who is there, and is told: nobody yet
      await page.addInitScript((t) => localStorage.setItem("ct.theme", JSON.stringify(t)), theme);
      await page.setViewportSize({ width, height: 844 });
      await readWith(page, (v) => {
        const c = v.chapters[1], p = c.groups[0].sets[0].places[0];
        p.label = p.path = p.via = long;
        p.rows[0].text = long + long;
        v.systems[1].name = c.title = v.batches[1].title = v.batches[1].files[0] = c.changes[0].path = long;
      });
      await page.goto(base);
      await expect(headline(page)).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      expect(await sideways(page)).toBe(0);
      for (;;) {                                           // and with every row open
        const shut = page.locator(".gd details:not([open]) > summary:visible");
        if (!(await shut.count())) break;
        await shut.first().click();
      }
      expect(await sideways(page)).toBe(0);
      expect(broke).toEqual([]);
    });

test("a change of one new file has no empty headings and no broken columns", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {
    const c = v.chapters[3];
    Object.assign(c, { n: 1, key: "one", source: "none", before: null, now: null, groups: [], also: [], questions: [], to_check: [], unknown: [],
      untested: null, why: { reasons: [], disputes: [], open: [], asked_more: 0 } });
    Object.assign(v, { chapters: [c], batches: [{ ...v.batches[3], n: 1, why: "" }], systems: [], passes: [], count: "One batch", notes: [] });
  });
  await page.goto(base);
  await expect(page.locator("main").getByRole("heading")).toHaveText([`Written by AI: ${HEADLINE}`, "One batch", `1. Written by AI: ${TITLES[3]}`,
     "All changes in this batch", "cpp/engine.cpp"]);
  await expect(page.locator(".gd-line")).not.toHaveCount(0);
});

test("a character that can't be seen, and turns the code round, is spelled out", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => { v.chapters[0].groups[0].sets[0].places[0].rows[0].text = "int a;\u202e b"; });
  await page.goto(base);
  await expect(page.locator("#batch-1 .gd-right .gd-line").first()).toContainText(/202e/i);
});
