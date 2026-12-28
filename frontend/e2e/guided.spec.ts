import { type BrowserContext, expect, type Locator, type Page, type Route } from "@playwright/test";
import { expectNamed, GUIDED, login, openAiUsage, reviewMenu, sideways, storyLink, test } from "./helpers";

/** A review with AI opens as a guided read (spec 2026-12-24-guided-read §3, §5), here by the fake model: what each chapter says is
 * backend/tests/scripted_llm.py's. */

test.use({ baseURL: GUIDED, viewport: { width: 1280, height: 900 } });
// the long page, which reviews opened on before the slides (e2e/slides.spec.ts), until it goes: src/guided/old.ts
async function long(context: BrowserContext): Promise<BrowserContext> {
  await context.addInitScript(() => localStorage.setItem("ct.guided.old", "true"));
  return context;
}
test.beforeEach(async ({ context }) => { await long(context); });

const HEADLINE = "Sending over 64 bytes to the UART now fails, and the failure is counted";
const TITLES = ["Long writes are refused and counted", "The logger gets a level", "The UART struct grows, and registers become unsigned",
  "The engine steps by 3, not 2"];
const headline = (page: Page) => page.getByRole("heading", { level: 1, name: HEADLINE });
const chapter = (page: Page, n: number) => page.getByRole("region", { name: new RegExp(`^${n}\\. `) });
const fold = (at: Locator, name: string | RegExp) => at.locator("summary", { hasText: name }).first();
const files = (page: Page) => page.getByRole("region", { name: "Changed files" });
const line = (page: Page) => page.locator(".gd-state");
const FILE = `?${new URLSearchParams({ file: "//fixture/service/logger.c", cl: "104" })}`;
const logger = (page: Page) => page.getByRole("region", { name: "service/logger.c in CL 104" });
/** The reader comes back to the window from another. */
const refocus = (page: Page) => page.evaluate(() => window.dispatchEvent(new Event("focus")));

/** Starts a comment on the changed line of uart.c; its box. */
async function draft(page: Page): Promise<Locator> {
  await page.locator(".bd-ln.a", { hasText: "return -2;" }).first().click();
  const box = page.locator(".bd-thread").getByPlaceholder("Leave a comment…");
  await box.fill("Why two?");
  return box;
}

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
async function says(page: Page, base: string, guided: { state: string; why?: string; read: boolean; kept?: boolean }) {
  const now = { why: "", scenes: "none", kept: false, ...guided };
  await page.route(`**/api${base.replace("/r/", "/reviews/")}`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: { ...j, guided: { ...now } } });
  });
  return now;
}

/** Serves the review's read with `edit` applied, whole each time: the server knows only of its own. */
async function readWith(page: Page, edit: (view: any) => void) {
  await page.route("**/api/reviews/*/guided", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const { "if-none-match": _, ...headers } = route.request().headers();
    const res = await route.fetch({ headers }), j = await res.json();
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

test("a batch tells its issue, then its solution; what was only missing before is a need", async ({ page }) => {
  await page.goto(await readReview(page));
  const [one, two] = [chapter(page, 1), chapter(page, 2)];
  await expect(one.locator(".gd-told .ai-text").first()).toContainText("The issue: Every write looked like a successuart_send pushed out every byte");
  await expect(one.locator(".gd-told .ai-text").nth(1)).toContainText("The solution: Long writes are refused and counted");
  await expect(two.locator(".gd-told")).toContainText("The need: No log level");
  await expect(two.locator(".gd-told")).not.toContainText("The issue");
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
  await expect(fold(one, "1 more place, which uses the same changed code in another way")).toBeVisible();
  await expect(one.locator(".gd-snip h4", { hasText: "logger_status" })).toHaveCount(0);
});

test("lines are drawn again for what a fold holds, and none into a shut one", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {
    const s = v.chapters[0].groups[0].sets[0];
    s.places.push(s.places[0], s.places[1]);
  });
  await page.goto(base);
  const pair = chapter(page, 1).locator(".gd-pair").first(), more = fold(pair, "2 more like this"), lines = pair.locator("svg .to");
  await expect(lines).toHaveCount(3);
  await more.click();
  await expect(lines).toHaveCount(5);
  await more.click();
  await expect(lines).toHaveCount(3);
});

test("places nothing was said about fold under the changed code", async ({ page }) => {
  await page.goto(await readReview(page));
  const two = chapter(page, 2), code = two.locator(".gd-pair").first();
  await expect(code.locator(".gd-snip")).toHaveCount(1);                                 // the changed code alone
  await expect(code.locator("mark", { hasText: "int level" })).toBeVisible();
  const places = fold(code, "5 places use it; nothing was said about them");
  expect((await places.boundingBox())!.y).toBeGreaterThan((await code.locator(".gd-snip").boundingBox())!.y);
  await places.click();
  await expect(code.locator(".gd-snip")).toHaveCount(6);
  await expect(fold(two, "2 places that use lg->level = 2")).toBeVisible();
});

test("a chapter without a reason says so once, after what changed; one with a reason starts with it", async ({ page }) => {
  const base = await readReview(page), list = page.getByRole("region", { name: "Five changelists, in four batches" });
  await page.goto(base);
  await expect(list).toContainText("No changelist says why it was made.");
  await expect(list).not.toContainText("No reason given");
  const one = page.locator("#batch-1");
  await expect(one.getByRole("heading", { name: "Why this change exists" })).toHaveCount(0);
  const text = await one.innerText();
  expect(text.indexOf("No reason given. Worth asking the author:")).toBeGreaterThan(text.indexOf("The solution: "));
  await expect(one.locator(".ai-text", { hasText: "No reason given." })).toHaveCount(0);        // the code says that, not a model
  await expect(one.locator(".ai-text", { hasText: "Worth asking the author" })).toHaveCount(0);
  await expect(one.locator(".ai-text", { hasText: /^Written by AI\. What made you change the uart now/ })).toBeVisible();
  expect(text.indexOf("No reason given.")).toBeLessThan(text.indexOf("Follow the change"));

  await readWith(page, (v) => {
    v.why = "";
    v.batches.forEach((b: any, i: number) => { b.why = i ? "No reason given." : "Why: A customer reported a hang."; });
    v.chapters[0].why.reasons = [{ kind: "trigger", told: "What triggered it", text: "A customer reported a hang.", quote: "a hang", cl: 101, source: "description" }];
  });
  await page.goto("/");
  await page.goto(base);
  await expect(list.getByText("No reason given.")).toHaveCount(3);
  const why = one.getByRole("heading", { name: "Why this change exists" });
  await expect(why).toBeVisible();
  expect((await why.boundingBox())!.y).toBeLessThan((await one.getByText("The issue: ").boundingBox())!.y);
});

test("a batch's row says its side effect and leads to the place, or to its questions", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base);
  const rows = page.locator(".gd-batches > li"), risk = rows.first().getByRole("link", { name: /^Side effect/ });
  await expect(risk).toHaveText("Side effect. A refused write now makes the program exit with an error.");
  await expect(rows.nth(1).locator(".risk")).toHaveCount(0);
  await expect(rows.first()).not.toContainText("more");
  await risk.click();
  await expect(page).toHaveURL(new RegExp(`${base}/b/1#place-3$`));
  const place = page.locator("#batch-1-place-3");
  await expect(place).toContainText("main");
  await expect(place.getByRole("heading")).toBeFocused();
  await expect(place).toBeInViewport({ ratio: 1 });

  await readWith(page, (v) => {
    v.batches[0].risk.more = 2;
    v.batches[1].risk = { kind: "question", text: "1 question to settle", at: "question-1", more: 0 };
    v.chapters[1].questions = [{ ...v.chapters[0].questions[0], text: "And this?" }];
  });
  await page.goto("/");
  await page.goto(base);
  await expect(rows.first()).toContainText("with an error. and 2 more");
  await rows.nth(1).getByRole("link", { name: "1 question to settle" }).click();
  await expect(page.locator("#batch-2-question-1")).toBeFocused();
  await expect(page.locator("#batch-2-question-1")).toBeInViewport();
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
  const box = await draft(page);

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

  const other = await (await long(await browser.newContext({ baseURL: GUIDED }))).newPage();
  await login(other, "guest");
  await says(other, base, { state: "failed", why: "the model didn't answer", read: false });
  await other.goto(base);
  await expect(line(other)).toHaveText("The explanation failed.");                       // the server's words are the owner's
  await expect(other.getByRole("button", { name: /Try again|Re-run/ })).toHaveCount(0);
  await other.unrouteAll({ behavior: "ignoreErrors" });
  await other.context().close();
});

test("a failed retry keeps the read there is, with the reason for its owner", async ({ page }) => {
  const base = await readReview(page);
  await says(page, base, { state: "ready", why: "the model didn't answer", read: true, kept: true });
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
  const rid = base.slice(3), get = async (what: string) => (await page.request.get(`/api/reviews/${rid}/${what}`)).json();
  const sid = (await get("stories")).stories[0].id, fid = (await get("findings"))[0].id;
  for (const old of ["?view=graph", "#map", "#checks", "/i/files", `/s/${sid}`, `/f/${fid}`, "/cl/101", "/walk/W1",
                     "?file=//fixture/driver/uart.c"]) {
    await page.goto("/");                                  // a change of the hash alone would load nothing
    await page.goto(base + old);
    await expect(page.locator(".ws-rail"), old).toBeVisible();
    await expect(page.locator(".gd-page, .ch-page"), old).toHaveCount(0);
  }
});

for (const state of ["off", "old"]) {
  test(`the read stays on the screen when the review turns "${state}"`, async ({ page }) => {
    const base = await readReview(page), now = await says(page, base, { state: "making", read: true });
    await page.goto(base);
    await expect(headline(page)).toBeVisible();
    Object.assign(now, { state, read: false });
    await expect(line(page)).toContainText("No new explanation is being written. This is the one from before.");
    await expect(headline(page)).toBeVisible();
    await page.getByRole("link", { name: `Batch 2: Written by AI: ${TITLES[1]}` }).click();
    await expect(page.locator("#batch-2-title")).toBeFocused();
    await page.getByRole("link", { name: "Explore all code" }).click();
    await expect(page.locator(".ws-rail")).toBeVisible();
    await expect(page.locator(".ws-guided")).toHaveCount(0);                             // there is nothing to go back to
  });

  test(`the changes and a draft stay when the review turns "${state}"`, async ({ page }) => {
    const base = await readReview(page), now = await says(page, base, { state: "making", read: false });
    await page.goto(base);
    const box = await draft(page);
    Object.assign(now, { state, read: false });
    await expect(line(page)).toContainText("No explanation is being written any more.");
    await expect(box).toHaveValue("Why two?");
    await expect(page.locator(".ws-rail")).toHaveCount(0);
    await files(page).getByRole("link", { name: "service/logger.c" }).first().click();
    await expect(page.getByRole("region", { name: "service/logger.c in CL 103" })).toBeVisible();
  });
}

test("a run without AI meanwhile takes neither the read nor a draft", async ({ page }) => {
  const base = await readReview(page), now = await says(page, base, { state: "making", read: false });
  let mode = "full";
  await page.route(`**/api${base.replace("/r/", "/reviews/")}`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: { ...j, mode, guided: { ...now } } });
  });
  await page.goto(base);
  const box = await draft(page);
  mode = "changes";
  Object.assign(now, { state: "off" });
  await expect(line(page)).toContainText("No explanation is being written any more.");
  await expect(box).toHaveValue("Why two?");
});

test("an address of a file opens the changes at it, with the read above: shared, reloaded or gone back to", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base + FILE);
  const here = async () => {
    await expect(logger(page)).toBeVisible();
    await expect(line(page)).toContainText("The explanation is ready.");
    await expect(page.locator(".gd-page")).toHaveCount(0);
  };
  await here();
  await page.reload();
  await here();
  await page.getByRole("link", { name: "Explore all code" }).click();
  await expect(page.locator(".ws-rail")).toBeVisible();
  await page.goBack();
  await here();
  await line(page).getByRole("button", { name: "Show it" }).click();
  await expect(headline(page)).toBeFocused();
  await expect(page).toHaveURL(new RegExp(`${base}$`));
});

test("the read leads to the changes and back", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base);
  await page.locator(".gd-bar").getByRole("link", { name: "Changes" }).click();
  await expect(page).toHaveURL(new RegExp(`${base}/changes$`));
  await expect(files(page)).toBeVisible();
  await page.goBack();
  await expect(headline(page)).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".gd-bar").getByRole("link", { name: "Changes" })).toBeHidden();
  await (await reviewMenu(page)).getByRole("menuitem", { name: "Changes" }).click();
  await expect(files(page)).toBeVisible();
  await line(page).getByRole("button", { name: "Show it" }).click();
  await expect(headline(page)).toBeFocused();
});

test("a read that can't be loaded leaves the changes to work with", async ({ page }) => {
  const base = await readReview(page);
  let down = true;
  await page.route("**/api/reviews/*/guided", (r) => (down ? r.fulfill({ status: 500, json: { detail: "the disk is full" } }) : r.fallback()));
  await page.goto(base);
  await expect(line(page)).toContainText("The explanation could not be loaded: the disk is full");
  await expect(files(page).getByRole("link").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Explore all code" })).toBeVisible();
  const box = await draft(page);
  down = false;
  await line(page).getByRole("button", { name: "Retry" }).click();
  await expect(line(page)).toContainText("The explanation is ready.");
  await expect(box).toHaveValue("Why two?");
  await line(page).getByRole("button", { name: "Show it" }).click();
  await expect(headline(page)).toBeFocused();
});

test("a try that ends before the next look is noticed", async ({ page }) => {
  const base = await readReview(page), now = await says(page, base, { state: "ready", why: "no answer", read: true, kept: true });
  let title = HEADLINE;
  await readWith(page, (v) => { v.headline = title; });
  await page.route("**/api/reviews/*/guided", async (r) => {
    if (r.request().method() !== "POST") return r.fallback();
    title = "Another headline";
    Object.assign(now, { why: "", kept: false });
    await r.fulfill({ status: 202, json: { ...now, state: "making" } });
  });
  await page.goto(base);
  await line(page).getByRole("button", { name: "Try again" }).click();
  await expect(line(page)).toContainText("A new explanation is ready.");
  await expect(headline(page)).toBeVisible();
});

test("coming back to the window fetches the read again only when something changed, and draws nothing else", async ({ page }) => {
  const base = await readReview(page), got: number[] = [];
  page.on("response", (r) => { if (r.url().endsWith(`${api(base, "/guided")}`) && r.request().method() === "GET") got.push(r.status()); });
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  expect(got).toEqual([200]);
  /** What was drawn in the next second and a half. */
  const drawn = () => page.evaluate(() => new Promise<string[]>((done) => {
    const all: string[] = [];
    const seen = new MutationObserver((some) => all.push(...some.map((m) => `${m.type} of ${(m.target as Element).className ?? m.target.nodeName}`)));
    seen.observe(document.querySelector("main")!, { subtree: true, childList: true, characterData: true });
    setTimeout(() => { seen.disconnect(); done(all); }, 1500);
  }));
  await expect.poll(drawn).toEqual([]);                    // the page is all there
  const after = drawn();
  await refocus(page);
  await expect.poll(() => got).toEqual([200, 304]);
  expect(await after).toEqual([]);

  const { unjudged } = await readOf(page, base);
  expect(unjudged.length).toBeGreaterThan(0);
  expect((await page.request.patch(api(base, `/findings/${unjudged[0].finding}`), { data: { state: "ack" } })).ok()).toBe(true);
  await refocus(page);
  await expect.poll(() => got).toEqual([200, 304, 200]);
  await expect(end(page)).not.toContainText(unjudged[0].text);
  await refocus(page);
  await expect.poll(() => got).toEqual([200, 304, 200, 304]);
});

test("a new read that says the same is told, until the reader goes on", async ({ page }) => {
  const base = await readReview(page), now = await says(page, base, { state: "making", read: true });
  await page.goto(base);
  await expect(line(page)).toContainText("A new explanation is being written.");
  now.state = "ready";
  await expect(line(page)).toHaveText("A new explanation was made. It says the same as this one.");
  await page.getByRole("link", { name: `Batch 2: Written by AI: ${TITLES[1]}` }).click();
  await expect(line(page)).toHaveText("");
});

test("a window that is come back to offers a read made meanwhile, and keeps a draft", async ({ page }) => {
  const base = await readReview(page), now = await says(page, base, { state: "ready", read: true });
  let title = HEADLINE;
  await readWith(page, (v) => { v.headline = title; });
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  title = "Another headline";
  await refocus(page);
  await expect(line(page)).toContainText("A new explanation is ready.");
  await expect(headline(page)).toBeVisible();

  Object.assign(now, { state: "failed", read: false });
  await page.goto("/");
  await page.goto(base);
  const box = await draft(page);
  Object.assign(now, { state: "ready", read: true });
  await refocus(page);
  await expect(line(page)).toContainText("The explanation is ready.");
  await expect(box).toHaveValue("Why two?");
});

test("Explore shows the results of a run made in another window", async ({ page }) => {
  const base = await readReview(page), address = `/api${base.replace("/r/", "/reviews/")}`;
  let run = 1;
  await page.route("**/api/reviews/*/stories", async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: { ...j, stories: j.stories.map((s: any) => ({ ...s, title: `Run ${run}: ${s.title}` })) } });
  });
  await page.goto(base);
  await page.getByRole("link", { name: "Explore all code" }).click();
  await expect(await storyLink(page, /Run 1: /)).toBeVisible();
  await page.goBack();
  await expect(headline(page)).toBeVisible();

  const other = await page.context().newPage();
  await other.goto(base);
  const ended = async () => (await (await other.request.get(address)).json()).stages.find((s: any) => s.name === "ingest").finished_at;
  const before = await ended();
  await expect.poll(() => Date.now() - Date.parse(before)).toBeGreaterThan(1500);        // its times are in seconds
  await (await reviewMenu(other)).getByRole("menuitem", { name: "Re-run", exact: true }).click();
  await expect.poll(async () => {
    const j = await (await other.request.get(address)).json(), at = await ended();
    return !!at && at !== before && j.guided.state === "ready" && ["done", "degraded"].includes(j.review.status);
  }, { timeout: 90_000 }).toBe(true);
  await other.close();

  run = 2;
  const asked: string[] = [];
  page.on("request", (r) => { const m = /\/reviews\/\d+\/(stories|findings|names|reading|overview)$/.exec(new URL(r.url()).pathname); if (m) asked.push(m[1]); });
  await refocus(page);
  await page.getByRole("link", { name: "Explore all code" }).click();
  await expect(await storyLink(page, /Run 2: /)).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect(asked.sort()).toEqual(["findings", "names", "overview", "reading", "stories"]);
});

for (const [state, text] of [["waiting", "The explanation is being written."], ["making", "The explanation is being written."],
                             ["failed", "The explanation failed: no answer."], ["off", "No explanation is being written any more."]]) {
  test(`the changes say "${state}" once there is no read any more, though one was loaded`, async ({ page }) => {
    const base = await readReview(page), now = await says(page, base, { state: "ready", read: true });
    await page.goto(`${base}/changes`);
    await expect(line(page)).toContainText("The explanation is ready.");
    Object.assign(now, { state, why: state === "failed" ? "no answer" : "", read: false });
    await refocus(page);
    await expect(line(page).getByRole("status")).toHaveText(text);
    await expect(line(page).getByRole("button", { name: "Show it" })).toHaveCount(0);
    await expect(line(page).getByRole("button", { name: "Try again" })).toHaveCount(state === "failed" ? 1 : 0);
  });
}

test("a guest is told that another try failed, without the server's words", async ({ page, browser }) => {
  const base = await readReview(page), other = await (await long(await browser.newContext({ baseURL: GUIDED }))).newPage();
  await login(other, "guest");
  const now = await says(other, base, { state: "making", read: true });
  await other.goto(base);
  await expect(line(other)).toContainText("A new explanation is being written.");
  Object.assign(now, { state: "ready", kept: true });
  await expect(line(other)).toHaveText("A new explanation couldn't be written. This is the one from before.");
  await other.unrouteAll({ behavior: "ignoreErrors" });
  await other.context().close();
});

test("the read come back to from the changes isn't replaced by a newer one", async ({ page }) => {
  const base = await readReview(page);
  let title = HEADLINE;
  await readWith(page, (v) => { v.headline = title; });
  await page.goto(base);
  await page.locator(".gd-bar").getByRole("link", { name: "Changes" }).click();
  await page.reload();
  await expect(line(page)).toContainText("The explanation is ready.");
  await page.goBack();
  await expect(headline(page)).toContainText(HEADLINE);
  title = "Another headline";
  await refocus(page);
  await expect(line(page)).toContainText("A new explanation is ready.");
  await expect(headline(page)).toContainText(HEADLINE);
});

test("the changes of a review without AI stay when a read is there at the next look", async ({ page }) => {
  const base = await readReview(page);
  let mode = "changes";
  await page.route(`**/api${base.replace("/r/", "/reviews/")}`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: mode === "full" ? j : { ...j, mode, guided: { state: "off", why: "", scenes: "none", read: false } } });
  });
  await page.goto(base);
  const box = await draft(page);
  mode = "full";
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(line(page)).toContainText("The explanation is ready.");
  await expect(box).toHaveValue("Why two?");
});

test("the changed code stays beside the places it reaches while they scroll by", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => { const s = v.chapters[0].groups[0].sets[0]; s.places = [...s.places, ...s.places]; s.shown = 6; });
  await page.goto(base);
  const pair = chapter(page, 1).locator(".gd-pair").first(), last = pair.locator(".gd-right .gd-snip").last(), code = pair.locator(".gd-left mark").first();
  await last.scrollIntoViewIfNeeded();
  await expect(code).toBeInViewport();
  await expect.poll(() => pair.evaluate((el) => {          // the line still starts at the code, wherever that is now
    const o = el.getBoundingClientRect(), mark = [...el.querySelectorAll(".gd-left mark")].at(-1)!.getBoundingClientRect();
    return [...el.querySelectorAll<SVGPathElement>("svg .to")].some((p) => Math.abs(p.getPointAtLength(0).y - (mark.top + mark.height / 2 - o.top)) <= 1);
  })).toBe(true);
  await page.setViewportSize({ width: 1280, height: 400 });                              // it doesn't fit: it scrolls with the page
  await expect.poll(() => pair.locator(".gd-left").evaluate((e) => getComputedStyle(e).position)).toBe("static");
});

test("a batch that isn't there is said not to be", async ({ page }) => {
  const base = await readReview(page);
  for (const n of [99, 0]) {
    await page.goto(`${base}/b/${n}`);
    await expect(headline(page)).toBeVisible();
    await expect(page.getByText(`There is no batch ${n} here.`)).toBeVisible();
  }
});

test("a place says it is unchanged only where its lines are, and reach isn't told as harm", async ({ page }) => {
  await page.goto(await readReview(page));
  const flush = chapter(page, 1).locator(".gd-snip", { has: page.getByRole("heading", { name: "logger_flush" }) });
  await expect(flush).toContainText("lines with ~ are changed in batch 2");
  await expect(flush).not.toContainText("unchanged");
  const color = (sel: string) => page.locator(sel).first().evaluate((e) => getComputedStyle(e).color);
  expect(await color(".gd-batches .reach b")).toBe(await color(".gd h1"));
});

test("on a phone the links to batches can be hit", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(await readReview(page));
  const links = page.locator(".gd-systems .lands a");
  await expect(links).not.toHaveCount(0);
  for (const b of await links.evaluateAll((els) => els.map((e) => e.getBoundingClientRect().toJSON()))) {
    expect(b.width).toBeGreaterThanOrEqual(40);
    expect(b.height).toBeGreaterThanOrEqual(40);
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
      await page.route(/\/file\?/, async (r) => {           // the server has no file of that name
        const url = new URL(r.request().url());
        if (url.searchParams.get("path")?.includes(long)) url.searchParams.set("path", "//fixture/service/logger.c");
        await r.fulfill({ response: await r.fetch({ url: url.href }) });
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
    Object.assign(c, { n: 1, key: "one", source: "none", issue: null, solution: null, groups: [], also: [], questions: [], to_check: [], unknown: [],
      untested: null, why: { reasons: [], disputes: [], open: [], asked_more: 0 } });
    Object.assign(v, { chapters: [c], batches: [{ ...v.batches[3], n: 1, why: "" }], systems: [], passes: [], count: "One batch", notes: [], checklist: [], unjudged: [] });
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

// ------------------------------------------------------------------ settling, commenting, and keeping track of reading (§5.3, §5.4)
const QUESTION = "Should one long log line make the whole program exit with an error?";
const settle = (page: Page, n = 1) => chapter(page, n).getByRole("region", { name: "To settle" });
const end = (page: Page) => page.getByRole("region", { name: "Still open" });
/** A line of code by its number after the change, in the first place that shows it. */
/** The fold of the end's smaller checks. */
const less = (page: Page) => end(page).locator("summary");
const codeLine = (at: Locator, path: string, no: number) => at.locator(`.gd-line[data-key="${path}|new|${no}"]`).first();
const thread = (at: Page | Locator, text: string) => at.locator(".thread", { hasText: text });
/** Writes in the one comment box that is open and sends it. */
async function send(at: Locator, body: string) {
  await at.getByPlaceholder("Leave a comment…").fill(body);
  await at.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread(at, body).first()).toBeVisible();
}
const api = (base: string, rest = "") => `/api${base.replace("/r/", "/reviews/")}${rest}`;
const readOf = async (page: Page, base: string) => (await page.request.get(api(base, "/guided"))).json();
const markAll = (page: Page, base: string, keys: string[]) => page.request.post(api(base, "/checks/marks"), { data: { keys } });
/** What the fake Swarm was sent about this review. */
const sent = async (page: Page, base: string): Promise<string[]> =>
  (await (await page.request.get("http://127.0.0.1:8797/api/v9/comments")).json()).comments.map((c: any) => c.body).filter((b: string) => b.endsWith(base));
const summary = (page: Page) => page.getByRole("group", { name: "Summary for Swarm review #7" });
const say = async (page: Page, base: string, kind: string, anchor: object, body: string) =>
  (await (await page.request.post(`/api${base.replace("/r/", "/reviews/")}/comments`, { data: { body, anchor_kind: kind, anchor } })).json()).id as number;

test("Looks right settles a question here and in Explore, and a mark made there settles it here", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base);
  const ask = settle(page).getByRole("listitem");
  await ask.getByRole("button", { name: /^Looks right/ }).click();
  await expect(ask).toContainText(/Looks right · demo · /);
  const keys = (await (await page.request.get(`/api${base.replace("/r/", "/reviews/")}/guided`)).json()).chapters[0].questions[0].checks;
  const reading = await (await page.request.get(`/api${base.replace("/r/", "/reviews/")}/reading`)).json();
  expect(Object.keys(reading.marks)).toEqual(keys);
  await ask.getByRole("button", { name: /^Reopen/ }).click();
  await expect(ask.getByRole("button", { name: /^Looks right/ })).toBeFocused();

  const row = page.locator("#batch-3-also-2");
  await expect(row).toContainText("uart_init");
  await page.getByRole("link", { name: "Explore all code" }).click();
  await expect(page.locator(".ws-rail, .ws-outline").first()).toBeVisible();
  const res = await page.request.post(`/api${base.replace("/r/", "/reviews/")}/checks/marks`, { data: { keys: ["caller|driver/uart.c|uart_init|hal_write"] } });
  expect(res.ok()).toBe(true);
  await page.goBack();
  await refocus(page);
  await expect(row).toContainText(/Looks right · demo · /);
  await row.getByRole("button", { name: /^Reopen/ }).click();
  await expect(row.getByRole("button", { name: /^Looks right/ })).toBeVisible();
});

test("a question that rests on no check has no Looks right, and a mark the server refuses says so", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => v.chapters[0].questions.push({ at: "question-2", text: "Is 64 enough?", checks: [], about: [], cites: null }));
  await page.goto(base);
  const two = settle(page).getByRole("listitem").nth(1);
  await expect(two.getByRole("button")).toHaveText(["Ask the author", "Raise a problem"]);
  await page.route("**/checks/marks", (r) => (r.request().method() === "POST" ? r.fulfill({ status: 500, body: "{}" }) : r.fallback()));
  await settle(page).getByRole("button", { name: /^Looks right/ }).click();
  await expect(settle(page).getByRole("alert")).toBeVisible();
  await expect(settle(page).getByRole("button", { name: /^Looks right/ })).toBeVisible();
});

test("any line takes a comment: unchanged code, in a fold, and with the keyboard", async ({ page }) => {
  await page.goto(await readReview(page));
  const one = chapter(page, 1), line = one.locator('.gd-right .gd-line[data-key^="app/main.c|"]').first();
  await line.click();
  await expect(one.getByPlaceholder("Leave a comment…")).toBeFocused();
  await page.keyboard.press("Escape");                       // nothing in it: gone, and the focus is on the line
  await expect(one.getByPlaceholder("Leave a comment…")).toHaveCount(0);
  await expect(line.locator("[data-line]")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(one.getByPlaceholder("Leave a comment…")).toBeFocused();
  await send(one, "Who reads the exit code?");
  await page.reload();
  await expect(thread(one, "Who reads the exit code?").first()).toBeVisible();

  await fold(one, "All changes in this batch").click();
  const deep = one.locator(".gd-changes .gd-line").first();
  await deep.click();
  await expect(page.getByPlaceholder("Leave a comment…")).toHaveCount(1);              // where it was pressed, though the line stands above too
  await send(one.locator(".gd-changes"), "In the fold");
});

test("a line two changelists wrote is commented on in the later one, and shows on its diff", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base);
  const two = chapter(page, 2);
  await fold(two, "All changes in this batch").click();
  const line = page.locator('.gd-line[data-key="service/logger.c|new|7"]:visible').first();
  await expect(line).toContainText("lg->level = 2;");
  await line.click();
  await send(page.locator(".gd"), "Why 2 now?");
  const [c] = await (await page.request.get(`/api${base.replace("/r/", "/reviews/")}/comments`)).json();
  expect(c).toMatchObject({ anchor_kind: "line", anchor: { path: "//fixture/service/logger.c", cl: 105, side: "new", line: 7 } });
  const at = (cl: string) => page.goto(`${base}?${new URLSearchParams({ file: "//fixture/service/logger.c", cl })}`);
  await at("105");
  await expect(thread(page.locator(".bd-thread"), "Why 2 now?")).toBeVisible();
  await at("103");
  await expect(page.locator(".ch-file")).toBeVisible();
  await expect(thread(page, "Why 2 now?")).toHaveCount(0);
});

test("the author is asked at the line a question cites, else on the batch, and a resolved answer offers Looks right", async ({ page }) => {
  const base = await readReview(page);
  let cites: object | null = null;
  await readWith(page, (v) => { v.chapters[0].questions[0].cites = cites; });
  await page.goto(base);
  const one = chapter(page, 1), box = page.getByPlaceholder("Leave a comment…");
  await settle(page).getByRole("button", { name: "Ask the author" }).click();
  await expect(box).toBeFocused();
  await expect(box).toHaveValue(QUESTION);
  await settle(page).getByRole("button", { name: "Raise a problem" }).click();                     // nothing was written yet
  await expect(box).toHaveValue(`${QUESTION}\n\nProblem: `);
  await send(settle(page), "Is it on the batch?");
  await expect(settle(page).getByRole("button", { name: "Raise a problem" })).toBeFocused();      // what opened it

  cites = { path: "driver/uart.c", side: "after", line: 18 };
  await page.reload();
  await settle(page).getByRole("button", { name: "Ask the author" }).click();
  const at = one.locator(".gd-pair .gd-thread");                                                   // the line itself
  await expect(box).toBeFocused();
  await expect(box).toHaveValue(QUESTION);
  await send(settle(page), "Is it at the line?");
  await expect(settle(page).getByRole("link", { name: "uart.c, line 18" })).toBeVisible();
  await thread(at, "Is it at the line?").getByRole("button", { name: "Resolve" }).click();
  await expect(at.getByRole("button", { name: /^Looks right/ })).toBeVisible();
  await expect(settle(page).getByRole("button", { name: /^Looks right/ })).toBeVisible();       // offered, not pressed
  await at.getByRole("button", { name: /^Looks right/ }).click();
  await expect(settle(page)).toContainText(/Looks right · demo · /);
});

test("the author can be asked why, where no reason is given and where one is", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => { v.chapters[2].why.reasons = [{ kind: "trigger", told: "What set it off", text: "", quote: "a crash in the field", cl: 102, source: "description" }]; });
  await page.goto(base);
  const first = page.locator(".gd-chap").filter({ has: page.locator(".gd-noreason") }).first();
  await first.locator(".gd-noreason").getByRole("button", { name: "Ask the author" }).click();
  await send(first.locator(".gd-noreason"), "What made you change it?");
  const why = page.getByRole("region", { name: "Why this change exists" }).first();
  await why.getByRole("button", { name: "Ask the author" }).first().click();
  await expect(why.getByPlaceholder("Leave a comment…")).toBeFocused();
});

test("after another read, comments on what is gone are listed at the end, on the changes and in Explore", async ({ page }) => {
  const base = await readReview(page), key = `guided-read-${"0a".repeat(10)}`;
  await say(page, base, "batch", { key, title: "An older batch", text: "Is `n` right?" }, "On a batch");
  await say(page, base, "scene", { key, act: "now", step: 1, text: "The write is refused." }, "On a drawing");
  await say(page, base, "line", { path: "//fixture/app/main.c", side: "new", line: 900, text: "int gone;" }, "On a line");
  await page.goto(base);
  const other = page.getByRole("region", { name: "Comments on other things" });
  await expect(other.locator(".cm-about")).toHaveText(["on the batch “An older batch”: “Is `n` right?”", "On an earlier drawing: “The write is refused.”",
    "on main.c:900, “int gone;”"]);
  await page.goto(`${base}/changes`);
  for (const t of ["on the batch “An older batch”: “Is `n` right?”", "On an earlier drawing: “The write is refused.”"])
    await expect(page.locator(".cm-about", { hasText: t })).toBeVisible();
  await page.goto(`${base}/explore`);
  await page.locator("summary, button", { hasText: "Discussion · 2 comments, 1 on stories and code" }).first().click();
  await expect(page.locator(".cm-about", { hasText: "On an earlier drawing" })).toBeVisible();
  await expect(page.locator(".cm-about", { hasText: "An older batch" })).toBeVisible();
});

test("Mark as read is the reader's own, and goes to the next batch they haven't read", async ({ page, browser }) => {
  const base = await readReview(page);
  await page.goto(base);
  await chapter(page, 2).getByRole("button", { name: "Mark as read" }).click();
  await expect(page.locator("#batch-3-title")).toBeFocused();
  await expect(page.locator(".gd-bar")).toContainText("1 of 4 batches read");
  await page.goto(base);
  await chapter(page, 1).getByRole("button", { name: "Mark as read" }).click();
  await expect(page.locator("#batch-3-title")).toBeFocused();                                   // 2 is read
  await expect(page.locator(".gd-batches > li").first()).toContainText("Read");
  const other = await (await long(await browser.newContext({ baseURL: GUIDED }))).newPage();
  await login(other, "guest");
  await other.goto(base);
  await expect(other.locator(".gd-bar")).toContainText("0 of 4 batches read");
  await other.context().close();
  await chapter(page, 3).getByRole("button", { name: "Mark as read" }).click();
  await expect(page.locator("#batch-4-title")).toBeFocused();
  await chapter(page, 4).getByRole("button", { name: "Mark as read" }).click();
  await expect(end(page).getByText("You've read all 4 batches.")).toBeFocused();
  await chapter(page, 4).getByRole("button", { name: "Mark as unread" }).click();
  await expect(page.locator(".gd-bar")).toContainText("3 of 4 batches read");
});

/** The demo's changed headers that many files include: findings without a check, which Explore settles. */
async function headersSeen(page: Page, base: string) {
  const found = (await (await page.request.get(api(base, "/findings"))).json()).filter((f: any) => f.kind === "header_fanout");
  for (const f of found) expect((await page.request.patch(api(base, `/findings/${f.id}`), { data: { state: "ack" } })).ok()).toBe(true);
}

test("the end lists what is open, each a link to it, and says when nothing is", async ({ page }) => {
  const base = await readReview(page);
  await headersSeen(page, base);
  await page.goto(base);
  await expect(end(page).getByRole("heading")).toHaveText([/^Still open: \d+ things$/, "Side effects and unclear places", "Questions"]);
  await end(page).getByRole("link", { name: QUESTION }).click();
  await expect(page.locator("#batch-1-question-1")).toBeInViewport();
  await less(page).click();
  await expect(end(page).getByRole("heading")).toHaveText([/^Still open/, "Side effects and unclear places", "Questions", "Also affected", "Other checks"]);
  await end(page).getByRole("link", { name: /^uart_init calls hal_write/ }).click();
  await expect(page.locator("#batch-3-also-2")).toBeInViewport();

  // a comment inside rows that are shut: its link opens them
  const v = await (await page.request.get(`/api${base.replace("/r/", "/reviews/")}/guided`)).json(), row = v.chapters[3].changes[0].hunks[0].rows[0];
  const id = await say(page, base, "line", { path: v.files[v.chapters[3].changes[0].path].depot, side: row.new ? "new" : "old", line: row.new ?? row.old }, "Look here");
  await page.goto(base);
  await end(page).getByRole("link", { name: /Look here/ }).click();
  await expect(page).toHaveURL(new RegExp(`/b/4#comment-${id}$`));
  await expect(thread(chapter(page, 4), "Look here").first()).toBeInViewport();
  await page.goto("/");
  await page.goto(`${base}/b/2#comment-${id}`);              // the address opens it too, also one from a read with other batches
  await expect(thread(chapter(page, 4), "Look here").first()).toBeInViewport();

  await markAll(page, base, v.checklist.flatMap((r: any) => r.checks));
  await page.request.patch(`/api/comments/${id}`, { data: { resolved: true } });
  await refocus(page);
  await expect(page.getByText("Nothing is left open.")).toBeVisible();
  await expect(end(page)).toHaveCount(0);
});

test("with every question and Also affected row settled the side effect is still listed, on the page and in the text for Swarm", async ({ page }) => {
  const base = await readReview(page);
  await headersSeen(page, base);
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  for (const n of [1, 3])
    for (const at of await chapter(page, n).locator(`[id^="batch-${n}-question-"], [id^="batch-${n}-also-"]`).all()) {
      await at.getByRole("button", { name: /^Looks right/ }).click();
      await expect(at).toContainText(/Looks right · demo · /);
    }
  await expect(page.getByText("Nothing is left open.")).toHaveCount(0);
  await less(page).click();
  await expect(end(page).getByRole("heading")).toHaveText(["Still open: 3 things", "Side effects and unclear places", "Other checks"]);
  const reading = await (await page.request.get(api(base, "/reading"))).json();
  const open = reading.causes.filter((c: any) => c.places.some((k: string) => !reading.marks[k])).length;                 // what Explore counts
  expect(open).toBe(3);
  await expect(end(page).getByRole("listitem")).toHaveCount(open);
  await page.getByRole("button", { name: "Post summary link" }).click();
  await expect(summary(page)).toContainText("Still open:\n- Side effect: A refused write now makes the program exit with an error.");
  await summary(page).getByRole("button", { name: "Cancel" }).click();

  await end(page).getByRole("link", { name: /Side effect\. A refused write/ }).click();
  const place = page.locator("#batch-1-place-3");
  await expect(place).toBeInViewport();
  await place.getByRole("button", { name: /^Looks right/ }).click();
  await end(page).getByRole("link", { name: /Ignores it\./ }).click();
  await page.locator("#batch-1-place-2").getByRole("button", { name: /^Looks right/ }).click();
  await expect(page.getByText("Nothing is left open.")).toHaveCount(0);
  await end(page).getByRole("link", { name: /^Nothing in the code ties/ }).click();
  await expect(page.locator("#batch-4-unknown-1")).toBeInViewport();
  await page.locator("#batch-4-unknown-1").getByRole("button", { name: /^Looks right/ }).click();
  await expect(page.getByText("Nothing is left open.")).toBeVisible();
});

test("the owner reads the summary before it is sent, what is sent is what was shown, and a second one is asked for", async ({ page, browser }) => {
  const base = await readReview(page);
  await page.goto(base);
  const start = page.getByRole("button", { name: "Post summary link" }), box = summary(page), text = box.locator("pre");
  await expect(start).toHaveCount(1);                        // one Swarm review for the two changelists
  await start.click();
  await expect(text).toContainText(HEADLINE);
  await expect(text).toContainText(base);
  await box.getByRole("button", { name: "Cancel" }).click();
  await expect(box).toHaveCount(0);
  await expect(page.locator(".gd-post").getByRole("alert")).toHaveCount(0);
  await expect(start).toBeFocused();
  expect(await sent(page, base)).toEqual([]);

  await start.click();
  const first = await text.innerText();
  await markAll(page, base, ["caller|driver/uart.c|uart_init|hal_write"]);                       // somebody settles one meanwhile
  await box.getByRole("button", { name: "Post", exact: true }).click();
  await expect(box).toContainText("It has changed since you read it.");
  await expect(text).not.toHaveText(first);
  expect(await sent(page, base)).toEqual([]);
  const now = await text.innerText();
  await box.getByRole("button", { name: "Post", exact: true }).click();
  await expect(page.getByText("Summary link posted to Swarm")).toBeVisible();
  expect(await sent(page, base)).toEqual([now]);

  await start.click();
  await expect(box).toContainText("A summary was already posted there. Post again?");
  await box.getByRole("button", { name: "Cancel" }).click();
  await start.click();
  await box.getByRole("button", { name: "Post again" }).click();
  await expect.poll(() => sent(page, base)).toEqual([now, now]);
  const guest = await (await long(await browser.newContext({ baseURL: GUIDED }))).newPage();
  await login(guest, "guest");
  await guest.goto(base);
  await expect(headline(guest)).toBeVisible();
  await expect(guest.getByRole("button", { name: "Post summary link" })).toHaveCount(0);
  await guest.context().close();
});

test("the summary's box names the Swarm review the server names, and the new one when that changes", async ({ page }) => {
  const base = await readReview(page), posts: any[] = [];
  let now = { text: "The text.", swarm: 55, url: "http://swarm.invalid/55", posted: false };
  await page.route("**/swarm/summary", (r) => r.fulfill({ json: now }));
  await page.route("**/swarm/post", (r) => {                 // never reaches a Swarm
    posts.push(r.request().postDataJSON());
    return posts.length === 1 ? r.fulfill({ status: 409, json: { detail: "it changed", ...(now = { ...now, swarm: 99, url: "http://swarm.invalid/99" }) } })
      : r.fulfill({ json: { comment_id: "1" } });
  });
  await page.goto(base);
  await page.getByRole("button", { name: "Post summary link" }).click();
  const box = (n: number) => page.getByRole("group", { name: `Summary for Swarm review #${n}` });
  await expect(box(55).getByRole("link", { name: "Swarm review #55" })).toHaveAttribute("href", "http://swarm.invalid/55");
  await box(55).getByRole("button", { name: "Post", exact: true }).click();
  await expect(box(99).getByRole("link", { name: "Swarm review #99" })).toHaveAttribute("href", "http://swarm.invalid/99");
  await expect(box(99)).toContainText("It now goes to another Swarm review.");
  await expect(page.getByText("Summary link posted to Swarm")).toHaveCount(0);
  await box(99).getByRole("button", { name: "Post", exact: true }).click();
  await expect(page.getByText("Summary link posted to Swarm")).toBeVisible();
  expect(posts.map((p) => p.swarm)).toEqual([55, 99]);
});

for (const at of ["opened", "posted"])
  test(`the button goes when the summary is ${at} after the changelist lost its Swarm review`, async ({ page }) => {
    const base = await readReview(page);
    let lost = false;
    await page.route(`**${api(base)}`, async (r) => {
      const res = await r.fetch(), body = await res.json();
      if (lost) body.cls = body.cls.map((c: object) => ({ ...c, swarm: null }));
      await r.fulfill({ response: res, json: body });
    });
    const gone = (r: Route) => lost ? r.fulfill({ status: 409, json: { detail: "CL has no Swarm review" } }) : r.continue();
    await page.route("**/swarm/summary", gone);
    await page.route("**/swarm/post", gone);
    await page.goto(base);
    const start = page.getByRole("button", { name: "Post summary link" });
    await expect(start).toBeVisible();
    if (at === "posted") {
      await start.click();
      await expect(summary(page)).toBeVisible();
    }
    lost = true;
    await (at === "posted" ? summary(page).getByRole("button", { name: "Post", exact: true }) : start).click();
    await expect(start).toHaveCount(0);
    await expect(summary(page)).toHaveCount(0);
    await expect(page.locator(".gd-post").getByRole("alert")).toHaveText("CL has no Swarm review");        // why, where the button was
    await expect(headline(page)).toBeVisible();
    lost = false;
    await page.goto(`${base}/cl/101`);
    await expect(start).toBeVisible();
    lost = true;
    await start.click();
    await expect(start).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Swarm", exact: true }).getByRole("alert")).toHaveText("CL has no Swarm review");
  });

test("the end lists what Explore counts by default, and the two findings no model has judged", async ({ page }) => {
  const base = await readReview(page), rows = (await readOf(page, base)).checklist as any[];
  await headersSeen(page, base);
  await page.goto(`${base}/explore`);
  await expect(page.locator(".ws-progress")).toContainText("5 checks open");                   // Explore's own words
  const judged = Object.fromEntries((await (await page.request.get(api(base, "/findings"))).json()).map((f: any) => [f.id, f.verdict]));
  const reading = await (await page.request.get(api(base, "/reading"))).json(), keys = new Set(rows.flatMap((r) => r.checks));
  const hidden = reading.checks.filter((k: any) => k.kind === "confirm" && keys.has(k.key));
  expect(hidden.map((k: any) => [k.function, judged[k.finding]])).toEqual([["uart_send", null], ["hal_write", null]]);
  await page.goto(base);
  await end(page).locator("summary").click();
  await expect(end(page).getByRole("listitem")).toHaveCount(5 + hidden.length);
});

for (const [what, edit] of [["moved by one", (t: string) => `int early;\n${t}`], ["is gone", (t: string) => t.replace(/^.*return -2;\n/m, "")]] as const)
  test(`a draft on the changes whose line ${what} is listed with what it was written about, under no other line`, async ({ page }) => {
    const base = await readReview(page), at = `${base}?${new URLSearchParams({ file: "//fixture/driver/uart.c", cl: "101" })}`;
    let changed = false;
    await page.route(/\/api\/reviews\/\d+\/file\?/, async (r) => {
      const res = await r.fetch(), j = await res.json();
      if (changed) for (const p of j.per_cl) p.after = edit(p.after);
      await r.fulfill({ response: res, json: j });
    });
    await page.goto(at);
    await draft(page);
    changed = true;
    await page.reload();
    const kept = page.getByRole("region", { name: "Comments you haven't sent" }), box = kept.getByPlaceholder("Leave a comment…");
    await expect(box).toHaveValue("Why two?");
    await expect(kept).toContainText("Written about: “return -2;”");
    await expect(page.locator(".bd-thread")).toHaveCount(0);
    await box.fill("");
    await box.fill("Why minus two?");                        // cleared and typed on: still there
    await kept.getByRole("button", { name: "Comment", exact: true }).click();
    await expect(kept).toHaveCount(0);
    const [c] = await (await page.request.get(api(base, "/comments"))).json();
    expect(c).toMatchObject({ body: "Why minus two?", anchor: { path: "//fixture/driver/uart.c", cl: 101, side: "new", line: 18, text: "        return -2;" } });
    changed = false;                                         // the line is back: the comment is on it
    await page.reload();
    await expect(thread(page.locator(".bd-thread"), "Why minus two?")).toBeVisible();
    await expect(page.locator(".bd-thread")).not.toContainText("Written about");
  });

test("a draft on a file the review no longer has is still on the changes, and can be given up", async ({ page }) => {
  const base = await readReview(page), at = `${base}?${new URLSearchParams({ file: "//fixture/driver/uart.c", cl: "101" })}`;
  let gone = false;
  await page.route(/\/api\/reviews\/\d+\/files$/, async (r) => {
    const res = await r.fetch(), j = await res.json();
    await r.fulfill({ response: res, json: gone ? j.filter((f: any) => !f.depot.endsWith("uart.c")) : j });
  });
  await page.goto(at);
  await draft(page);
  gone = true;
  await page.goto(`${base}/changes`);
  const kept = page.getByRole("region", { name: "Comments you haven't sent" });
  await expect(kept.getByPlaceholder("Leave a comment…")).toHaveValue("Why two?");
  await expect(kept).toContainText("Written about: “return -2;”");
  await kept.getByRole("button", { name: "Discard" }).click();
  await expect(kept).toHaveCount(0);
});

test("a kept draft that is cleared and typed on keeps its box, and what is typed", async ({ page }) => {
  const base = await readReview(page);
  let key = "";
  await readWith(page, (v) => {
    v.chapters[0].questions[0].cites = null;             // about no line, so what is said of it goes to the batch
    if (key) v.chapters[0].key = key;
  });
  await page.goto(base);
  await settle(page).getByRole("button", { name: "Ask the author" }).click();
  await page.getByPlaceholder("Leave a comment…").fill("Mine");
  key = `guided-read-${"0c".repeat(10)}`;
  await page.reload();
  const box = page.getByRole("region", { name: "Comments you haven't sent" }).getByPlaceholder("Leave a comment…");
  await box.click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.press("Delete");
  await page.keyboard.type("Better words");
  await expect(box).toHaveValue("Better words");
  await page.reload();
  await expect(box).toHaveValue("Better words");
});

test("a finding no model has judged and no batch holds is listed at the end, and open until Explore settles it", async ({ page, browser }) => {
  const base = await readReview(page), all = (await readOf(page, base)).unjudged as any[];
  expect(all.map((f) => f.checks)).toEqual([[], [], []]);
  await page.goto(base);
  const list = page.getByRole("region", { name: "Not judged" }), first = list.getByRole("listitem").first();
  await expect(list.getByRole("listitem")).toHaveCount(3);
  await expect(first).toContainText(all[0].text);
  await end(page).getByRole("link", { name: all[0].text }).click();
  await expect(page.locator("#batch-0-unjudged-1")).toBeFocused();
  await expect(first).toBeInViewport({ ratio: 1 });
  await page.reload();
  await expect(page.locator("#batch-0-unjudged-1")).toBeInViewport();

  const guest = await (await long(await browser.newContext({ baseURL: GUIDED }))).newPage();        // only the owner can settle it
  await login(guest, "guest");
  await guest.goto(base);
  await expect(guest.getByRole("region", { name: "Not judged" }).getByRole("link", { name: "See it in Explore" })).toHaveCount(3);
  await guest.context().close();

  await first.getByRole("link", { name: "Settle it in Explore" }).click();
  await page.getByRole("button", { name: "mark acknowledged" }).first().click();
  await expect(page.locator(".state-ack").first()).toBeVisible();
  await page.goBack();
  await expect(first).toContainText("Acknowledged");
  await expect(first.getByRole("link", { name: "See it in Explore" })).toBeVisible();
  await expect(end(page).getByRole("link", { name: all[0].text })).toHaveCount(0);
});

test("rows alike are one line at the end, and one press settles them all", async ({ page }) => {
  const base = await readReview(page), said = "6 places call `log_init` and were not updated for its new signature.";
  const keys = [...new Set((await readOf(page, base)).checklist.flatMap((r: any) => r.checks))].slice(0, 6) as string[];
  expect(keys).toHaveLength(6);
  await readWith(page, (v) => {
    v.chapters[1].also = [{ label: "Caller not updated", shown: 3, at: "also-group-1", text: said,
      rows: keys.map((check, i) => ({ at: `also-${i + 1}`, check, text: `Row ${i + 1}`, path: "a.c", line: i + 1 })) }];
    v.checklist = [{ n: 2, at: "also-group-1", kind: "also", verdict: null, asks: "", text: said, path: "", line: null, checks: keys }];
  });
  await markAll(page, base, [keys[0]]);
  await page.goto(base);
  const row = end(page).getByRole("listitem").filter({ hasText: "6 places call log_init" });
  await end(page).getByText("1 check: 1 also affected").click();
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("(1 of 6 checked)");
  await row.getByRole("link").click();
  const group = page.locator("#batch-2-also-group-1");
  await expect(group).toBeFocused();
  await expect(group).toBeInViewport({ ratio: 1 });
  await group.getByRole("button", { name: /^Looks right \(the other 5\)/ }).click();
  await expect(group).toContainText("Looks right · demo · ");
  await expect(row).toHaveCount(0);
  await expect(page.locator("#batch-2-also-2").getByRole("button", { name: /^Reopen/ })).toBeVisible();
  expect(Object.keys(await (await page.request.get(api(base, "/checks/marks"))).json()).sort()).toEqual([...keys].sort());
  await group.getByRole("button", { name: /^Reopen/ }).click();
  await expect(group.getByRole("button", { name: /^Looks right \(all 6\)/ })).toBeVisible();
});

test("a question asked in an earlier batch is a link to it, and what was left out is in a fold", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {
    const [, two, three] = v.chapters;
    two.why = { reasons: [], disputes: [], open: [{ text: "No reason given.", asked: [], asked_in: [1] }], asked_more: 0 };
    three.why = { reasons: [{ kind: "problem", told: "What went wrong", text: "It lost lines.", quote: "lost lines", cl: 103, source: "description" }],
      disputes: [], open: [{ text: "Not said: who noticed.", asked: [], asked_in: [1] }], asked_more: 0 };
    two.left_out = ["12 or more places that write `ptr`", "3 places that use an `error` of another type"];
  });
  await page.goto(base);
  for (const n of [2, 3]) {
    await expect(chapter(page, n)).toContainText("Asked in batch 1");
    await expect(chapter(page, n).getByRole("button", { name: "Ask the author" })).toHaveCount(await settle(page, n).getByRole("button", { name: "Ask the author" }).count());
  }
  const two = chapter(page, 2), item = two.getByText("12 or more places that write ptr");
  await expect(item).toBeHidden();
  await fold(two, "What the AI wasn't shown when it wrote this").click();
  await expect(item).toBeVisible();
  await two.getByRole("link", { name: "batch 1" }).first().click();
  await expect(page.locator("#batch-1")).toBeInViewport();
});

for (const width of [390, 1280]) {
  test(`at ${width} px parts of the code without an arrow between them don't touch`, async ({ page }) => {
    const base = await readReview(page);
    await readWith(page, (v) => {
      v.systems = ["One", "Two", "Three", "Four", "Five"].map((name) => ({ name, does: "It does one thing.", batches: [] }));
      v.passes = [{ src: "One", dst: "Two", text: "a value" }];
    });
    await page.setViewportSize({ width, height: 900 });
    await page.goto(base);
    const box = page.locator(".gd-systems .box");
    await expect(box).toHaveCount(5);
    const at = await box.evaluateAll((all) => all.map((b) => b.getBoundingClientRect()).map((b) => [b.top, b.bottom]));
    for (let i = 1; i < at.length; i++) expect(at[i][0] - at[i - 1][1]).toBeGreaterThanOrEqual(12);
  });
}

test("a comment on why a change exists stays listed when the next read asks about it, also a resolved one", async ({ page }) => {
  const base = await readReview(page);
  let asked: object[] = [];
  await readWith(page, (v) => {
    v.chapters[0].why = { reasons: [{ kind: "trigger", told: "What set it off", text: "", quote: "a crash in the field", cl: 101, source: "description" }],
      disputes: [], open: asked, asked_more: 0 };
  });
  await page.goto(base);
  const why = page.getByRole("region", { name: "Why this change exists" }).first();
  await why.getByRole("button", { name: "Ask the author" }).click();
  await send(why, "Which crash?");
  asked = [{ text: "It doesn't say when.", asked: [{ text: "When did it happen?", ai: true }], asked_in: [] }];
  await page.reload();
  const foot = page.locator("#batch-1 .gd-foot");
  await expect(foot.locator(".cm-about")).toHaveText("on “Why this change exists”");
  await expect(thread(foot, "Which crash?")).toBeVisible();
  await thread(foot, "Which crash?").getByRole("button", { name: "Resolve" }).click();
  await page.reload();
  await expect(thread(foot, "Which crash?")).toBeVisible();
});

test("two messages the code contradicts are asked about apart, each in its own words", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {
    v.chapters[0].why.disputes = ["one", "two"].map((n, i) => ({ at: `dispute-${i + 1}`, quote: `Message ${n}`, text: `The code does ${n}.`, asks: "Is the message still right?", code: [] }));
  });
  await page.goto(base);
  const [one, two] = ["one", "two"].map((n) => page.locator("#batch-1 .gd-ask").filter({ hasText: `Message ${n}` }));
  await two.getByRole("button", { name: "Ask the author" }).click();
  await expect(two.getByPlaceholder("Leave a comment…")).toHaveValue("The code does two.");
  await expect(one.getByPlaceholder("Leave a comment…")).toHaveCount(0);
  await send(two, "Is two still so?");
  await expect(one.locator(".thread")).toHaveCount(0);
});

test("the AI usage counts the explanation's calls apart from the analysis's", async ({ page }) => {
  await page.goto(await readReview(page));
  await expect(await openAiUsage(page)).toContainText(/The explanation: [1-9]\d* of 40 calls in the review's last run\./);
});

test("a message the code contradicts is open: in the list of batches and at the end, until what was asked is resolved", async ({ page }) => {
  const base = await readReview(page), says = "The code does another thing.", asks = "Is the message still right?";
  await readWith(page, (v) => {
    const [code] = v.chapters[0].groups[0].code, [row] = code.rows;                        // as long as a real one was: higher than the window
    const rows = Array.from({ length: 90 }, (_, i) => ({ ...row, old: null, new: i + 1, mark: "add", marks: [], text: `line ${i + 1}` }));
    v.chapters[0].why.disputes = [{ at: "dispute-1", quote: "It does one thing", text: says, asks, code: [{ ...code, rows }] }];
    v.batches[0].disputed = "dispute-1";
    v.unjudged = [];
    v.checklist = [{ n: 1, at: "dispute-1", kind: "question", verdict: null, asks, text: says, path: "", line: null, checks: [] }];
  });
  await page.goto(base);
  const first = page.locator(".gd-batches > li").first(), ask = page.locator("#batch-1-dispute-1");
  await expect(first).toContainText("Side effect.");         // it says both
  await first.getByRole("link", { name: asks }).click();
  await expect(ask).toBeFocused();
  await expect(ask.getByText(says)).toBeInViewport();      // not the middle of its code

  await expect(end(page).getByRole("heading")).toHaveText(["Still open: 1 thing", "Questions"]);
  const entry = end(page).getByRole("listitem");
  await entry.getByRole("link", { name: `${asks} ${says}` }).click();
  await expect(page).toHaveURL(new RegExp(`${base}/b/1#dispute-1$`));
  await expect(ask.getByText(says)).toBeInViewport();
  await entry.getByRole("button", { name: "Ask the author" }).click();
  await expect(entry.getByPlaceholder("Leave a comment…")).toHaveValue(says);
  await entry.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(entry).toContainText("Asked, waiting for an answer");
  await expect(end(page).getByRole("heading", { name: "Still open: 1 thing" })).toBeVisible();              // the comment is no second one
  await ask.getByRole("button", { name: "Resolve" }).click();
  await expect(page.getByText("Nothing is left open.")).toBeVisible();
});

test("Looks right names everybody who marked a check, says how many are done, and whose marks Reopen takes", async ({ page, browser }) => {
  const base = await readReview(page), keys = (await readOf(page, base)).checklist.flatMap((r: any) => r.checks).slice(0, 3) as string[];
  await readWith(page, (v) => { v.chapters[0].questions[0].checks = keys; });
  const other = await (await long(await browser.newContext({ baseURL: GUIDED }))).newPage();
  await login(other, "guest");
  await markAll(other, base, [keys[0]]);
  await page.goto(base);
  const ask = settle(page).getByRole("listitem");
  await expect(ask).toContainText("1 of 3 checked");
  await ask.getByRole("button", { name: /^Looks right/ }).click();
  await expect(ask).toContainText(/Looks right · guest, demo · /);
  await expect(ask.getByRole("button", { name: /^Reopen/ })).toHaveText("Reopen, also for guest");
  await other.context().close();
});

test("the author is asked at the place a change does harm, and the page says it waits for an answer", async ({ page }) => {
  const base = await readReview(page), told = (await readOf(page, base)).checklist[0].text as string;
  await page.goto(base);
  const place = page.locator("#batch-1-place-3"), box = page.getByPlaceholder("Leave a comment…");
  await expect(page.locator("#batch-1-place-1, #batch-1-place-2").getByRole("button", { name: "Ask the author" })).toHaveCount(0);
  await place.getByRole("button", { name: "Ask the author" }).click();
  const at = place.locator(".gd-say");
  await expect(at.getByPlaceholder("Leave a comment…")).toBeFocused();
  await expect(box).toHaveValue(`${told} Is that meant?`);
  await expect(at).toContainText("The author sees it when they open this review.");
  await send(at, "Is the exit meant?");
  await expect(place.locator(".gd-say")).toContainText("Asked, waiting for an answer");
  await expect(place.getByRole("button", { name: /^Looks right/ })).toBeVisible();
  await expect(end(page).getByRole("link", { name: /Side effect\./ })).toBeVisible();
  await place.locator(".gd-say").getByRole("button", { name: /^Looks right/ }).click();
  await expect(place.locator(".gd-say")).toContainText(/Looks right · demo · /);
  await expect(place.locator(".gd-say")).not.toContainText("waiting for an answer");
  await expect(end(page).getByRole("link", { name: /demo: Is the exit meant\?/ })).toBeVisible();        // still unresolved

  const ask = settle(page).getByRole("listitem");
  await ask.getByRole("button", { name: "Ask the author" }).click();
  await send(page.locator("#batch-1"), "Is one line meant?");
  await expect(ask.locator(".gd-asks").first()).toContainText("Asked, waiting for an answer");
  await ask.getByRole("button", { name: /^Looks right/ }).click();
  await expect(ask).toContainText(/Looks right · demo · /);
  await expect(ask).not.toContainText("waiting for an answer");
});

for (const width of [390, 1280])
  test(`at ${width} px how much is read stays in sight, and covers nothing that is linked to`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    const base = await readReview(page), bar = page.locator(".gd-bar"), read = bar.getByText("0 of 4 batches read");
    await page.goto(base);
    await expect(read).toBeInViewport({ ratio: 1 });
    await end(page).getByRole("link", { name: QUESTION }).click();
    await expect(page.locator("#batch-1-question-1")).toBeInViewport();
    await expect(read).toBeInViewport({ ratio: 1 });
    await page.goto(`${base}/b/3`);
    await expect(page.locator("#batch-3-title")).toBeFocused();
    await expect(read).toBeInViewport({ ratio: 1 });
    const below = (await bar.boundingBox())!;
    expect((await page.locator("#batch-3-title").boundingBox())!.y).toBeGreaterThanOrEqual(below.y + below.height);
    expect(await page.evaluate(() => document.scrollingElement!.scrollTop), "the app's header isn't pushed out").toBe(0);
    await expect(page.locator(".topbar")).toBeInViewport({ ratio: 1 });
  });

test("on a phone the bar is as high before what was read is known, and covers no title once it is", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const base = await readReview(page), bar = page.locator(".gd-bar"), title = page.locator("#batch-3-title");
  let come = () => { /* set below */ };
  const wait = new Promise<void>((go) => { come = go; });
  await page.route(/\/ticks$/, async (r) => { await wait; await r.fallback(); });
  await page.goto(`${base}/b/3`);
  await expect(title).toBeFocused();
  await expect(bar.getByRole("link", { name: /batches read/ })).toHaveCount(0);
  const before = (await bar.boundingBox())!.height;
  come();
  await expect(bar.getByRole("link", { name: "0 of 4 batches read" })).toBeVisible();
  const now = (await bar.boundingBox())!;
  expect(now.height).toBe(before);
  expect((await title.boundingBox())!.y).toBeGreaterThanOrEqual(now.y + now.height);
});

test("a comment whose line says something else now says what it was written about on the changes", async ({ page }) => {
  const base = await readReview(page), at = { path: "//fixture/service/logger.c", cl: 105, side: "new", line: 7 };
  await say(page, base, "line", { ...at, text: "lg->level = 9;" }, "Why nine?");
  await page.goto(`${base}?${new URLSearchParams({ file: at.path, cl: "105" })}`);
  const box = page.locator(".bd-thread");
  await expect(thread(box, "Why nine?")).toBeVisible();
  await expect(box).toContainText("Written about: “lg->level = 9;”");
  await box.getByPlaceholder("Start another thread…").fill("And this one?");
  await box.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread(box, "And this one?")).toBeVisible();
  await expect(box.getByText("Written about:")).toHaveCount(1);
});

test("a comment being written on the changes stays over other files, other pages and a reload", async ({ page }) => {
  const base = await readReview(page), box = page.locator(".bd-thread").getByPlaceholder("Leave a comment…");
  const at = (cl: string) => `${base}?${new URLSearchParams({ file: "//fixture/driver/uart.c", cl })}`;
  await page.goto(at("101"));
  await draft(page);
  await files(page).getByRole("link", { name: /logger\.c/ }).first().click();
  await expect(box).toHaveCount(0);
  await page.goBack();
  await expect(box).toHaveValue("Why two?");
  await expect(box).not.toBeFocused();
  await page.reload();
  await expect(box).toHaveValue("Why two?");
  await page.getByRole("link", { name: "Explore all code" }).click();
  await expect(page.locator(".ch-page")).toHaveCount(0);
  await page.goBack();
  await box.fill("");
  await box.fill("Why minus two?");                          // cleared and typed on: still there
  await page.locator(".bd-thread").getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread(page.locator(".bd-thread"), "Why minus two?")).toBeVisible();
  await page.reload();
  await expect(page.locator(".ch-file")).toBeVisible();
  await expect(page.locator(".bd-thread textarea").first()).toHaveValue("");
});

test("a draft stays: folds, the changes, Explore, a reload and a new read", async ({ page }) => {
  const base = await readReview(page), now = await says(page, base, { state: "ready", read: true });
  let text = "";
  await readWith(page, (v) => { if (text) v.chapters[0].solution.what = text; });
  await page.goto(base);
  const one = chapter(page, 1), box = page.getByPlaceholder("Leave a comment…");
  await one.locator('.gd-right .gd-line[data-key^="app/main.c|"]').first().click();
  await box.fill("Half a thought");
  await fold(one, "All changes in this batch").click();
  await refocus(page);
  await page.locator(".gd-bar").getByRole("link", { name: "Changes" }).click();
  await expect(page.locator(".ch-page")).toBeVisible();
  await page.goBack();
  await expect(box).toHaveValue("Half a thought");
  await page.getByRole("link", { name: "Explore all code" }).click();
  await expect(headline(page)).toHaveCount(0);
  await page.goBack();
  await expect(box).toHaveValue("Half a thought");
  await page.reload();
  await expect(box).toHaveValue("Half a thought");

  await settle(page).getByRole("button", { name: "Ask the author" }).click();                      // on the batch, whose words then change
  await box.last().fill("Another thought");
  now.state = "making";
  await refocus(page);
  await expect(line(page)).toContainText("being written");
  await expect(box).toHaveCount(2);
  text = "It says something else.";
  now.state = "ready";
  await line(page).getByRole("button", { name: "Show it" }).click({ timeout: 30_000 });
  await expect(one).toContainText(text);
  await expect(box).toHaveCount(2);
  await expect(one.locator('.gd-right').getByPlaceholder("Leave a comment…").first()).toHaveValue("Half a thought");
});

test("a draft on what a new read no longer has is kept at the end, and can be given up", async ({ page }) => {
  const base = await readReview(page);
  let key = "";
  await readWith(page, (v) => {
    v.chapters[0].questions[0].cites = null;             // about no line, so what is said of it goes to the batch
    if (key) v.chapters[0].key = key;
  });
  await page.goto(base);
  await settle(page).getByRole("button", { name: "Ask the author" }).click();
  await page.getByPlaceholder("Leave a comment…").fill("Mine");
  key = `guided-read-${"0b".repeat(10)}`;
  await page.reload();
  const kept = page.getByRole("region", { name: "Comments you haven't sent" });
  await expect(kept.getByPlaceholder("Leave a comment…")).toHaveValue("Mine");
  await expect(kept).toContainText(QUESTION);
  await kept.getByRole("button", { name: "Discard" }).click();
  await expect(kept).toHaveCount(0);
});

test("on a phone everything pressed is large enough, and a comment stays in view of its line", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(await readReview(page));
  await settle(page).getByRole("button", { name: "Ask the author" }).click();
  await chapter(page, 1).locator(".gd-pair .gd-line").first().click();
  await expect(page.getByPlaceholder("Leave a comment…")).toHaveCount(2);
  const small = await page.locator(".gd").evaluate((el) => [...el.querySelectorAll<HTMLElement>("button, summary, .gd-end a, .gd-asks a")]
    .filter((b) => b.checkVisibility()).map((b) => [b.textContent!.slice(0, 40), Math.round(b.getBoundingClientRect().height)] as const).filter(([, h]) => h < 44));
  expect(small).toEqual([]);
  expect(await sideways(page)).toBe(0);
  const b = (await page.locator(".gd-pair .gd-thread").first().boundingBox())!;
  expect(b.x).toBeGreaterThanOrEqual(0);
  expect(b.x + b.width).toBeLessThanOrEqual(390);
});

/** How far the page is scrolled. */
const scrolled = (page: Page) => page.locator(".gd-page").evaluate((el) => Math.round(el.scrollTop));
/** Lines of uart.c that nobody changed, from line `from` on. */
const plain = (n: number, from = 100) => Array.from({ length: n }, (_, i) => ({ old: from + i, new: from + i, text: `x = ${from + i};`, mark: "", cl: null, marks: [] }));

test("lines folded in a box of code open, in its middle, at its end and with the keyboard, and the focus goes to them", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {
    const code = v.chapters[0].groups[0].code[0];
    code.rows = [...code.rows, ...plain(30)];
    const n = code.rows.length;
    code.folds = [{ first: n - 28, last: n - 22, text: "6 more lines" }, { first: n - 18, last: n - 12, text: "6 lines like these" }, { first: n - 5, last: n, text: "5 last lines" }];
  });
  await page.goto(base);
  const code = chapter(page, 1).locator(".gd-left .gd-code").first(), at = (no: number) => code.locator(`[data-line="driver/uart.c|new|${no}"]`);
  await expect(at(102)).toHaveCount(0);
  await code.getByRole("button", { name: "6 more lines" }).click();
  await expect(at(102)).toBeVisible();
  await expect(at(107)).toBeVisible();
  await expect(at(102)).toBeFocused();
  await expect(code.getByRole("button", { name: "6 more lines" })).toHaveCount(0);
  await expect(code.getByRole("button", { name: "6 lines like these" })).toBeVisible();          // the others stay as they are
  await code.getByRole("button", { name: "6 lines like these" }).focus();
  await page.keyboard.press("Enter");
  await expect(at(112)).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(at(113)).toBeFocused();
  await code.getByRole("button", { name: "5 last lines" }).click();
  await expect(at(129)).toBeVisible();
  await expect(at(125)).toBeFocused();
});

test("the box for a question opens under its button, says which line it goes on, and what was asked stands there", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => { v.chapters[0].questions[0].cites = { path: "driver/uart.c", side: "after", line: 18 }; });
  await page.goto(base);
  const ask = page.locator("#batch-1-question-1"), box = page.getByPlaceholder("Leave a comment…");
  const press = ask.getByRole("button", { name: "Ask the author" });
  await press.evaluate((el) => el.scrollIntoView({ block: "center" }));
  const was = await scrolled(page);
  await press.click();
  await expect(ask.getByPlaceholder("Leave a comment…")).toBeFocused();
  await expect(box).toHaveCount(1);
  expect(await scrolled(page)).toBe(was);
  await expect(ask.locator(".gd-box")).toContainText("Posted as a comment on uart.c, line 18. The author sees it when they open this review.");
  await send(ask, "Is it at the line?");
  await expect(ask).toContainText("Asked, waiting for an answer");
  await expect(press).toBeFocused();
  expect(await scrolled(page)).toBe(was);
  const [c] = await (await page.request.get(api(base, "/comments"))).json();
  expect(c).toMatchObject({ anchor_kind: "line", anchor: { path: "//fixture/driver/uart.c", line: 18, question: QUESTION } });
  await expect(thread(chapter(page, 1).locator(".gd-pair .gd-thread"), "Is it at the line?")).toBeVisible();        // and at its line

  await ask.getByRole("link", { name: "uart.c, line 18" }).click();
  const line = page.locator('#batch-1 .gd-left [data-line="driver/uart.c|new|18"]');
  await expect(line).toBeFocused();
  await expect(line).toBeInViewport();
  await page.goBack();
  await end(page).getByRole("link", { name: QUESTION }).click();
  await expect(ask).toBeInViewport();
});

test("the author is asked from a side effect and from the end, each under the button that was pressed", async ({ page }) => {
  const base = await readReview(page);
  await page.goto(base);
  const place = page.locator("#batch-1-place-3"), box = page.getByPlaceholder("Leave a comment…");
  const entry = (text: string | RegExp) => end(page).getByRole("listitem").filter({ hasText: text });
  await place.getByRole("button", { name: "Ask the author" }).click();
  await expect(place.locator(".gd-say").getByPlaceholder("Leave a comment…")).toBeFocused();
  await expect(place.locator(".gd-say")).toContainText(/Posted as a comment on main\.c, line \d+\./);
  await place.locator(".gd-say").getByRole("button", { name: "Cancel" }).click();
  await expect(place.getByRole("button", { name: "Ask the author" })).toBeFocused();

  const wrong = entry(/Side effect\./), press = wrong.getByRole("button", { name: "Ask the author" });
  await press.evaluate((el) => el.scrollIntoView({ block: "center" }));
  const was = await scrolled(page);
  await press.click();
  await expect(wrong.getByPlaceholder("Leave a comment…")).toBeFocused();
  await expect(box).toHaveCount(1);
  expect(await scrolled(page)).toBe(was);
  await wrong.getByPlaceholder("Leave a comment…").fill("Is the exit meant?");
  await wrong.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(wrong).toContainText("Asked, waiting for an answer");
  await expect(thread(place.locator(".gd-say"), "Is the exit meant?")).toBeVisible();
  await expect(end(page).getByRole("heading", { name: "Comments awaiting an answer" })).toHaveCount(0);     // it stands at its entry
  await expect(end(page).getByText("Is the exit meant?")).toHaveCount(0);
  await wrong.getByRole("link", { name: "See the comment" }).click();
  await expect(thread(place.locator(".gd-say"), "Is the exit meant?")).toBeInViewport();
  await place.locator(".gd-say").getByRole("button", { name: /^Looks right/ }).click();
  await expect(end(page).getByRole("link", { name: /demo: Is the exit meant\?/ })).toBeVisible();           // the place is settled, this isn't
});

test("a mark that only the guided read has is still there after a visit to Explore", async ({ page }) => {
  const base = await readReview(page), key = "guided-place-0a0a", place = page.locator("#batch-1-place-1");
  let marked = false;
  await readWith(page, (v) => Object.assign(v.chapters[0].groups[0].sets[0].places[0], { verdict: "unclear", checks: [key] }));
  await page.route("**/checks/marks", async (r) => {         // the server's answer, and the mark of a place no check of the analysis stands for
    if (r.request().method() === "POST") { marked = true; return r.fulfill({ json: {} }); }
    const res = await r.fetch(), mine = { [key]: { key, user: "demo", at: "2026-01-01T00:00:00Z", source_line: "", changed: false } };
    return r.fulfill({ response: res, json: { ...(await res.json()), ...(marked ? mine : {}) } });
  });
  await page.goto(base);
  await place.getByRole("button", { name: /^Looks right/ }).click();
  await expect(place).toContainText(/Looks right · demo · /);
  const read = page.waitForResponse((r) => r.url().endsWith("/reading"));
  await page.getByRole("link", { name: "Explore all code" }).click();
  await read;
  await expect(page.locator(".ws-rail, .ws-outline").first()).toBeVisible();
  await page.goBack();
  await expect(place).toContainText(/Looks right · demo · /);
  await page.waitForTimeout(500);
  await expect(place).toContainText(/Looks right · demo · /);
});

test("what another window does to a finding shows here without a word, and nothing scrolls", async ({ page }) => {
  const base = await readReview(page), [f] = (await readOf(page, base)).unjudged;
  await page.goto(base);
  const row = page.getByRole("region", { name: "Not judged" }).getByRole("listitem").first();
  await page.locator("#batch-1-question-1").evaluate((el) => el.scrollIntoView({ block: "center" }));
  const was = await scrolled(page);
  expect((await page.request.patch(api(base, `/findings/${f.finding}`), { data: { state: "ack" } })).ok()).toBe(true);
  await refocus(page);
  await expect(row).toContainText("Acknowledged");
  await expect(line(page)).toHaveText("");
  expect(await scrolled(page)).toBe(was);

  await row.getByRole("link", { name: "See it in Explore" }).click();        // Explore loads the findings; then another window has it open again
  await expect(page.locator(".state-ack").first()).toBeVisible();
  await page.goBack();
  await expect(row).toContainText("Acknowledged");
  await page.request.patch(api(base, `/findings/${f.finding}`), { data: { state: "open" } });
  await refocus(page);
  await expect(row).not.toContainText("Acknowledged");
});

test("the end is a list to work through: how many, in which batch, the smaller checks in one fold", async ({ page }) => {
  const base = await readReview(page), list = (await readOf(page, base)).checklist as any[];
  await page.goto(base);
  const of = (kind: string) => list.filter((r) => r.kind === kind).length;
  await expect(end(page).getByRole("heading", { level: 2 })).toHaveText(`Still open: ${list.length} things`);
  await expect(end(page).getByRole("listitem").filter({ hasText: QUESTION })).toContainText("Batch 1");
  await expect(end(page).getByRole("heading", { name: "Also affected" })).toBeHidden();
  const more = fold(end(page), `${of("also") + of("other")} more: ${of("also")} also affected, ${of("other")} other check`);
  await more.click();
  await expect(end(page).getByRole("heading", { name: "Also affected" })).toBeVisible();
  await expect(end(page).getByRole("listitem").filter({ hasText: "uart_init calls hal_write" })).toContainText("Batch 3");
  for (const n of [1, 2, 3, 4]) await chapter(page, n).getByRole("button", { name: "Mark as read" }).click();
  await expect(page.getByText(`You've read all 4 batches. ${list.length} things are still open.`)).toBeFocused();
  await expect(page.getByText("Nothing is left open.")).toHaveCount(0);
});

test("how much is read leads to the list of batches, and the numbers are explained once", async ({ page }) => {
  await page.goto(await readReview(page));
  const hint = page.getByText("The same number marks a change and the code that meets it.");
  await expect(hint).toHaveCount(1);
  await expect(hint).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(hint).toBeVisible();
  await page.locator("#batch-3-title").evaluate((el) => el.scrollIntoView());
  await page.locator(".gd-bar").getByRole("link", { name: "0 of 4 batches read" }).click();
  await expect(page.locator("#gd-batches")).toBeFocused();
  await expect(page.locator("#gd-batches")).toBeInViewport();
});

test("what the AI wasn't shown is called that, and rows that say one thing are one line with a fold", async ({ page }) => {
  const base = await readReview(page), said = "29 places read fields that `send` now writes; some may read another object's.";
  await readWith(page, (v) => {
    v.chapters[1].left_out = ["12 more callers of `send`"];
    v.chapters[1].also = [{ label: "Reader", shown: 1, at: "", text: "", rows: [{ at: "also-1", check: "k0", text: "Odd one", path: "a.c", line: 1 }] },
      { label: "Reader", shown: 0, at: "also-group-2", text: said, rows: [...Array(29).keys()].map((i) => ({ at: `also-${i + 2}`, check: `k${i + 1}`, text: `Row ${i}`, path: "a.c", line: i })) }];
  });
  await page.goto(base);
  const two = chapter(page, 2);
  await expect(two.getByText("Written without seeing everything")).toHaveCount(0);
  await fold(two, "What the AI wasn't shown when it wrote this").click();
  await expect(two.getByText("12 more callers of send")).toBeVisible();
  await expect(two.getByRole("heading", { name: "Reader" })).toHaveCount(1);
  await expect(two.getByText("Odd one")).toBeVisible();
  await expect(two.getByRole("listitem").filter({ hasText: "Row 5" })).toHaveCount(0);
  await fold(two, "Show all 29").click();
  await expect(two.getByRole("listitem").filter({ hasText: "Row 28" })).toBeVisible();
});

for (const theme of ["light", "dark"])
  test(`a line's number and sign stay while the code scrolls sideways, ${theme}`, async ({ page }) => {
    await page.addInitScript((t) => localStorage.setItem("ct.theme", JSON.stringify(t)), theme);
    const base = await readReview(page);
    await readWith(page, (v) => { for (const r of v.chapters[0].groups[0].code[0].rows) r.text += ` /* ${"long ".repeat(60)}*/`; });
    await page.goto(base);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    const code = chapter(page, 1).locator(".gd-left .gd-code").first();
    const seen = () => code.evaluate((el) => {
      const left = el.getBoundingClientRect().left;
      return [...el.querySelectorAll<HTMLElement>(".gd-line")].map((l) => {
        const no = l.querySelector<HTMLElement>(".no")!, sg = l.querySelector<HTMLElement>(".sg")!, a = no.getBoundingClientRect(), b = sg.getBoundingClientRect();
        const top = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
        return [Math.round(a.left - left), Math.round(b.left - a.right), top === sg, getComputedStyle(no).backgroundColor, getComputedStyle(sg).backgroundColor].join();
      });
    });
    await code.scrollIntoViewIfNeeded();
    const was = await seen();
    expect(was.join(" ")).not.toContain("rgba(0, 0, 0, 0)");                 // the code passes under them
    await code.evaluate((el) => { el.scrollLeft = 300; });
    expect(await code.evaluate((el) => el.scrollLeft)).toBe(300);
    expect(await seen()).toEqual(was);
    expect(new Set(await code.locator(".gd-line").evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().height)))).size).toBe(1);   // changed or not, a row is as high
  });

test("all changes in a batch is a diff: what is around a change, in which function, stacked or side by side", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {                              // batch 4 has some of the lines of uart.c
    const [one, , , four] = v.chapters, f = one.changes.find((x: any) => x.path === "driver/uart.c");
    four.changes.push({ path: f.path, hunks: f.hunks.splice(1), also: [1] });
  });
  await page.goto(base);
  const one = chapter(page, 1), all = one.locator(".gd-changes"), at = (no: number) => all.locator(`[data-line="driver/uart.c|new|${no}"]`);
  await fold(one, "All changes in this batch").click();
  await expect(all.locator(".gd-head")).toHaveText(["uart_send · CL 101"]);
  await expect(at(11)).toBeVisible();                        // three lines around each change, and the rest folded
  await expect(at(10)).toHaveCount(0);
  await expect(at(17).locator("..")).toHaveClass(/ a/);
  await expect(at(22).locator("..")).toHaveClass(/ o/);        // another batch's
  await expect(all.locator(".gd-line.d")).toHaveCount(1);
  await all.getByRole("button", { name: "Show all 10 hidden lines" }).click();
  await expect(at(1)).toBeFocused();
  await expect(at(10)).toBeVisible();

  const four = chapter(page, 4).locator(".gd-changes .gd-snip").filter({ hasText: "cpp/engine.cpp" }), top = four.locator('[data-line="cpp/engine.cpp|new|1"]');
  await fold(chapter(page, 4), "All changes in this batch").click();
  await four.getByRole("button", { name: /^Show all \d+ hidden lines$/ }).first().click();
  await top.click();                                         // unchanged, and only this diff has it
  await send(four, "What is set here?");
  await page.reload();
  await end(page).getByRole("link", { name: /What is set here\?/ }).click();
  await expect(thread(four, "What is set here?")).toBeInViewport();
  await expect(top).toBeVisible();

  await fold(one, "All changes in this batch").click();
  await one.locator(".gd-pair .gd-line").first().click();      // a line this diff has too
  await send(one.locator(".gd-pair"), "And here?");
  await all.getByRole("button", { name: "Side by side" }).click();
  const two = all.locator(".gd-two", { has: page.locator(".gd-line.d") }).first();
  await expect(two.locator(".gd-line.d")).toContainText("for (i = 0; i < len; i++)");
  await expect(two.locator(".gd-line.a")).toContainText("struct Stats *st");
  await expect(thread(all, "And here?")).toBeVisible();
  await two.locator(".gd-line.d").click();
  await send(all, "Why not this loop?");
  const said = await (await page.request.get(api(base, "/comments"))).json();
  expect(said.at(-1).anchor).toMatchObject({ path: "//fixture/driver/uart.c", cl: 101, side: "old", line: 14 });
  await page.locator(".gd-bar").getByRole("link", { name: "Changes" }).click();
  await expect(page.locator(".ch-page").getByRole("button", { name: "Side by side" })).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await page.locator(".ch-page").getByRole("button", { name: "Stacked" }).click();
  await page.goto(base);
  await fold(one, "All changes in this batch").click();
  await expect(all.locator(".gd-two")).toHaveCount(0);
  await expect(thread(all, "Why not this loop?")).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await all.getByRole("button", { name: "Side by side" }).click();
  await expect(all.locator(".gd-two")).not.toHaveCount(0);
  expect(await all.locator(".gd-code").evaluateAll((els) => els.map((el) => el.scrollWidth - el.clientWidth))).toEqual([0]);
  expect(await sideways(page)).toBe(0);
});

test("without the file's text all changes are the changed lines, each stretch with its changelist", async ({ page }) => {
  await page.route("**/api/reviews/*/file?*", (r) => r.fulfill({ status: 404, body: "{}" }));
  await page.goto(await readReview(page));
  const one = chapter(page, 1), all = one.locator(".gd-changes"), asked = page.waitForResponse(/\/file\?/);
  await fold(one, "All changes in this batch").click();
  await asked;
  await expect(all.locator(".gd-head")).toHaveText(["uart_send · CL 101", "uart_send · CL 101"]);
  await expect(all.locator(".gd-line")).toHaveCount(10);
  await expect(all.locator(".bd-gap")).toHaveCount(0);
  await all.getByRole("button", { name: "Side by side" }).click();
  await expect(all.locator(".gd-two")).toHaveCount(9);
});

test("what another batch removed stands in a batch's diff as another batch's, in both layouts", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {                              // the old loop of uart.c goes to batch 4
    const [one, , , four] = v.chapters, f = one.changes.find((x: any) => x.path === "driver/uart.c"), [first] = f.hunks;
    const theirs = first.rows.filter((r: any) => r.mark === "del");
    f.hunks[0] = { ...first, rows: first.rows.filter((r: any) => r.mark !== "del") };
    four.changes.push({ path: f.path, hunks: [{ ...first, rows: theirs }], also: [1] });
  });
  await page.goto(base);
  const one = chapter(page, 1), all = one.locator(".gd-changes"), gone = all.locator('.gd-line[data-key="driver/uart.c|old|14"]');
  await fold(one, "All changes in this batch").click();
  await expect(gone).toHaveClass(/ o/);
  await expect(gone).toContainText("for (i = 0; i < len; i++)");
  await expect(gone.locator(".no")).toHaveText("14");
  await expect(gone.locator(".sg")).toHaveText("~−");
  await expect(gone.locator(".vh")).toHaveText("changed in another batch, removed:");
  await expect(all.locator(".gd-line.d")).toHaveCount(0);
  await gone.click();
  await send(all, "Why did this go?");
  const said = await (await page.request.get(api(base, "/comments"))).json();
  expect(said.at(-1).anchor).toMatchObject({ cl: 101, side: "old", line: 14 });
  await all.getByRole("button", { name: "Side by side" }).click();
  const pair = all.locator(".gd-two", { has: page.locator('[data-key="driver/uart.c|old|14"]') });
  await expect(pair.locator(":scope > :first-child")).toHaveAttribute("data-key", "driver/uart.c|old|14");
  await expect(pair.locator(":scope > :last-child")).toHaveClass(/ a/);
  await expect(gone.locator(".sg")).toHaveText("~");         // on the left, where all is as it was before
});

test("a second question about the same words goes in its own box, not in a reply", async ({ page }) => {
  await page.goto(await readReview(page));
  const q = page.locator("#batch-1-question-1"), box = q.getByPlaceholder("Leave a comment…");
  await q.getByRole("button", { name: "Ask the author" }).click();
  await q.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(q.locator(".thread")).toBeVisible();
  await q.getByRole("button", { name: "Ask the author" }).click();
  await expect(box).toBeFocused();
  await q.getByRole("button", { name: "Raise a problem" }).click();
  await expect(box).toBeFocused();
  await page.keyboard.type("this is one");
  await expect(box).toHaveValue(/this is one$/);
  await expect(q.getByPlaceholder("Reply…")).toHaveValue("");
});

test("more of a long file goes on at its next line, past a fold", async ({ page }) => {
  const base = await readReview(page), after = Array.from({ length: 1200 }, (_, i) => `int v${i + 1};`), mine = (n: number) => n <= 397 || n === 1000;
  const add = (n: number) => ({ old: null, new: n, text: after[n - 1], mark: "add", cl: 101, marks: [] });
  await readWith(page, (v) => {
    const f = v.chapters[0].changes.find((x: any) => x.path === "driver/uart.c"), [h] = f.hunks;
    f.hunks = [{ ...h, rows: Array.from({ length: 397 }, (_, i) => add(i + 1)) }, { ...h, rows: [add(1000)] }];
    v.chapters[0].changes = [f];
  });
  await page.route(/\/file\?/, async (r) => {
    const res = await r.fetch(), text = (lines: string[]) => lines.join("\n") + "\n";
    await r.fulfill({ response: res, json: { ...(await res.json()), before: text(after.filter((_, i) => !mine(i + 1))), after: text(after) } });
  });
  await page.goto(base);
  const one = chapter(page, 1), all = one.locator(".gd-changes");
  await fold(one, "All changes in this batch").click();
  await all.locator(".gd-file > summary").click();
  const more = all.getByRole("button", { name: /^Show \d+ more of/ });
  await expect(all.locator('[data-line="driver/uart.c|new|400"]')).toBeVisible();
  await more.press("Enter");
  await expect(all.locator('[data-line="driver/uart.c|new|997"]')).toBeFocused();
});

test("a last fold is there when exactly as many lines are drawn as may be", async ({ page }) => {
  const base = await readReview(page), after = Array.from({ length: 1200 }, (_, i) => `int v${i + 1};`), mine = (n: number) => n <= 397;
  const add = (n: number) => ({ old: null, new: n, text: after[n - 1], mark: "add", cl: 101, marks: [] });
  await readWith(page, (v) => {
    const f = v.chapters[0].changes.find((x: any) => x.path === "driver/uart.c"), [h] = f.hunks;
    f.hunks = [{ ...h, rows: Array.from({ length: 397 }, (_, i) => add(i + 1)) }];
    v.chapters[0].changes = [f];
  });
  await page.route(/\/file\?/, async (r) => {
    const res = await r.fetch(), text = (lines: string[]) => lines.join("\n") + "\n";
    await r.fulfill({ response: res, json: { ...(await res.json()), before: text(after.filter((_, i) => !mine(i + 1))), after: text(after) } });
  });
  await page.goto(base);
  const one = chapter(page, 1), all = one.locator(".gd-changes");
  await fold(one, "All changes in this batch").click();
  await all.locator(".gd-file > summary").click();
  await expect(all.locator('[data-line="driver/uart.c|new|400"]')).toBeVisible();          // 397 and 3 lines round them
  await expect(all.locator('[data-line="driver/uart.c|new|401"]')).toHaveCount(0);
  await expect(all.getByText("800 lines hidden")).toBeVisible();
});

test("checks that aren't alike are not said to be", async ({ page }) => {
  const base = await readReview(page);
  await readWith(page, (v) => {
    const row = (i: number) => ({ at: `also-${20 + i}`, check: `k${i}`, text: `\`f${i}\` does its own thing`, path: "z.c", line: i + 1 });
    v.chapters[1].also = [{ label: "To check", rows: Array.from({ length: 12 }, (_, i) => row(i)), shown: 8, at: "", text: "" }];
  });
  await page.goto(base);
  await fold(chapter(page, 2), "4 more places").click();
  await expect(chapter(page, 2).getByText("does its own thing")).toHaveCount(12);
  await expect(chapter(page, 2).getByText("more like this")).toHaveCount(0);
});
