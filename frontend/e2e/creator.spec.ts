/** The creator's side of a review (spec 2026-12-27-issue-then-solution §5): what could go wrong in their change comes first, they settle it, see what
 * reviewers get, and share. The words are the fake model's (backend/tests/scripted_llm.py). */
import { type Browser, expect, type Locator, type Page } from "@playwright/test";
import type { Point, SlidesView } from "../src/slides/types";
import { GUIDED, login, seen } from "./helpers";
import { back, DESKTOP, fits, marked, next, SHORTS, SIZES, slides, tabs, test } from "./slides.helpers";

test.use({ baseURL: GUIDED, viewport: SIZES[1] });

const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
/** A review of the demo's changelists that nobody shared, with its explanation made. */
async function draft(page: Page): Promise<string> {
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "" } }), base = `/r/${(await res.json()).id}`;
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true });
  return base;
}
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
const points = async (page: Page, base: string): Promise<Point[]> => (await view(page, base)).batches.flatMap((b) => b.points ?? []);
/** Settles every point but the first `left`. */
async function settleAll(page: Page, base: string, left = 0) {
  for (const p of (await points(page, base)).slice(left)) expect((await page.request.put(api(base, `/points/${p.key}`), { data: { state: "fine", text: "" } })).ok()).toBe(true);
}
const card = (page: Page) => page.locator(".sl-card"), items = (page: Page) => page.getByRole("list", { name: "To settle in this batch" }).getByRole("button");
const rows = (page: Page) => page.locator(".sl-list ol .sl-what"), press = (page: Page, name: string | RegExp) => card(page).getByRole("button", { name, exact: typeof name === "string" });
const share = (page: Page) => page.getByRole("button", { name: "Share with reviewers" }), head = (page: Page) => page.locator("#sl-list");
const CHECK = "One long line fails the whole program", MISSING = "Missing: what triggered it";
/** What no point holds, batch by batch. */
const PLACES = ["3 to look over, 1 only to know", "1 to look over", "4 to look over", "1 to look over"].map((s) => `Other places: ${s}`);
const box = async (l: Locator) => { const b = (await l.boundingBox())!; return [b.x, b.y].map(Math.round); };
/** A page of somebody else. */
async function guest(browser: Browser, user = "ana"): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: GUIDED, viewport: SIZES[1] })).newPage();
  await login(page, user);
  return page;
}

test("the creator lands on their points: how many, the most harmful first, and Next goes through all of them, then the other places", async ({ page }) => {
  const base = await draft(page);
  await page.goto(base);
  await expect(head(page)).toHaveText("1 to check, 5 reasons missing");
  await expect(rows(page)).toHaveText([CHECK, MISSING, ...[103, 104, 105].map((n) => `CL ${n}, missing: what triggered it`), MISSING, ...PLACES]);
  await expect(page.locator(".sl-about")).toContainText("Only you see this page.");
  await expect(tabs(page).getByRole("link")).toHaveText(["Overview", ...SHORTS.map((s, i) => new RegExp(`^${["2", "3", "1", ""][i]}.*${s}`))]);
  await expect(next(page)).toHaveText(/Start with\s*Long writes refused/);
  for (const [batch, title] of [[1, CHECK], [1, MISSING], [1, PLACES[0]], ...[103, 104, 105].map((n) => [2, `CL ${n}, missing: what triggered it`]), [2, PLACES[1]], [3, MISSING],
    [3, PLACES[2]], [4, PLACES[3]]] as [number, string][]) {
    await next(page).click();
    await expect(page.locator(".sl-left h1")).toHaveText(SHORTS[batch - 1]);
    await expect(card(page).locator("header b")).toHaveText(title);
    await expect(page.locator(".sl-items [aria-current]")).toContainText(title);
  }
  await expect(next(page)).toHaveText(/Back to the overview\s*6 still open/);
  await back(page).click();
  await expect(card(page).locator("header b")).toHaveText(PLACES[2]);
  await page.goto(base);
  await expect(next(page)).toHaveText(/Continue with\s*Long writes refused/);                                  // all read: to the first that is open
});

test("each of the four kinds says what happens, whom it hurts and where, with its own buttons in one place", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => {
    const own = v.batches[0].points!;
    if (v.role === "creator") v.batches[0].points = [{ ...own[0], kind: "fix", key: "point-00000000000000000001", title: "A flush can be lost", again: true }, own[0], own[1], { ...own[0], kind: "note", key: "point-00000000000000000002", title: "The count is new", ask: "" }];
  });
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto("about:blank");
    await page.goto(`${base}/b/1`);
    await expect(card(page)).toContainText("Still there after your last change.");
    await expect(card(page)).toContainText("main returns the error count.");
    await expect(card(page)).toContainText("Any refused write makes the exit status nonzero.");
    await expect(card(page).getByRole("list", { name: "Where" }).getByRole("listitem")).toHaveText([/uart\.c:17/, /main\.c:13/]);
    const names: string[][] = [], places = new Set<string>();
    for (const kind of ["Fix", "Check", "Reason", "Note"]) {
      await expect(card(page).locator(".sl-tag")).toHaveText(kind);
      await expect(card(page).getByRole("button", { name: "Ask AI" })).toBeVisible();
      names.push(await card(page).locator(".sl-acts button").evaluateAll((all) => all.map((b) => b.getAttribute("aria-label") ?? b.textContent!)));
      places.add(JSON.stringify([await box(card(page).locator(".sl-acts button").first()), await box(next(page)), await box(back(page))]));
      expect(await fits(page), `${kind} at ${size.width}`).toEqual([]);
      await expect(page.locator(".sl-items [aria-current]")).toBeInViewport({ ratio: 0.95 });
      await next(page).click();
    }
    const both = ["I’ll fix it", "Fine as it is", "Ask AI", "More for this point"];
    expect(names).toEqual([both, both, ["Write the reason", "Nothing to add", "Ask AI"], ["Fine as it is", "Ask AI", "More for this point"]]);
    expect([...places], `at ${size.width}`).toHaveLength(1);
  }
});

test("Start, Next and Back stand where they stand for a reviewer, on both sides of a review", async ({ page }) => {
  const base = await draft(page);
  for (const size of DESKTOP) {
    await page.setViewportSize(size);
    const at: unknown[] = [];
    for (const side of ["points", "reviewers"]) {
      await page.goto("about:blank");
      await page.goto(`${base}?side=${side}`);
      at.push(await next(page).boundingBox());
      await next(page).click();
      await expect(back(page)).toBeVisible();
      at.push(await next(page).boundingBox());
    }
    at.forEach((b) => expect(b, `at ${size.width}`).toEqual(at[1]));
  }
});

test("I'll fix it and Fine as it is settle a point, a sentence can say why, and Undo takes it back once", async ({ page }) => {
  const base = await draft(page), sent: string[] = [];
  page.on("request", (r) => { if (r.url().includes("/points/")) sent.push(r.method()); });
  await page.goto(`${base}/b/1`);
  await press(page, "I’ll fix it").click();
  await expect(card(page).locator(".sl-became")).toHaveText("You’ll fix it");
  await expect(press(page, "Undo")).toBeFocused();
  await seen(page);
  await expect(items(page).first()).toContainText("You’ll fix it");
  await expect(tabs(page).getByRole("link", { name: /^1.*Long writes refused/ })).toHaveCount(1);
  await press(page, "Undo").dblclick();
  await expect(press(page, "I’ll fix it")).toBeVisible();
  expect(sent).toEqual(["PUT", "DELETE"]);

  await seen(page);
  await press(page, "Fine as it is").click();
  await expect(card(page).locator(".sl-became")).toHaveText("Fine as it is");
  await press(page, "Say why").click();
  await expect(page.getByLabel("Why is it fine?")).toBeFocused();
  await page.getByLabel("Why is it fine?").fill("It is meant to stop there.");
  await next(page).click();                                                                                // it stays while they are at another
  await expect(items(page).first()).toContainText("1 sentence not sent");
  await back(page).click();
  await expect(page.getByLabel("Why is it fine?")).toHaveValue("It is meant to stop there.");
  await press(page, "Save").click();
  await expect(card(page).locator("blockquote")).toContainText("It is meant to stop there.demo");
  await page.reload();
  await expect(card(page).locator("blockquote")).toContainText("It is meant to stop there.demo");
  const [first] = await points(page, base);
  expect([first.state, first.said]).toEqual(["fine", "It is meant to stop there."]);
  const marks = await (await page.request.get(api(base, "/checks/marks"))).json();                          // so that Explore agrees
  expect(first.checks.every((k) => marks[k]?.user === "demo")).toBe(true);
  await page.goto(base);
  await expect(head(page)).toHaveText("5 reasons missing");
  await expect(page.locator(".sl-list li.done")).toHaveText([new RegExp(`${CHECK}\\s*${SHORTS[0]}\\. Fine as it is`)]);
});

test("a reason goes into the issue word for word; the new explanation is offered and never swapped in", async ({ page }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  await next(page).click();
  await press(page, "Write the reason").click();
  const words = page.getByLabel("What made you change the uart now");
  await expect(words).toBeFocused();
  await words.fill("A customer lost log lines.");
  await page.route("**/reasons/*", (r) => r.fulfill({ status: 503, json: { detail: "Not now" } }));
  await press(page, "Post the reason").click();
  await expect(card(page).getByRole("alert")).toHaveText("Not now");
  await expect(words).toHaveValue("A customer lost log lines.");                                              // a refusal takes no word away
  await page.unroute("**/reasons/*");
  await press(page, "Post the reason").click();
  await expect(card(page).locator(".sl-became")).toHaveText("Reason added");
  await expect(card(page).locator("blockquote")).toContainText("A customer lost log lines.");
  await expect(press(page, "Change it")).toBeVisible();
  const offer = page.getByRole("button", { name: /Show it/ });
  await expect(offer).toBeVisible({ timeout: 60_000 });
  await expect(card(page).locator("header b")).toHaveText(MISSING);                                           // the page they read is still there
  await offer.click();
  await expect(head(page)).toHaveText("1 to check, 4 reasons missing");
  await page.goto(`${base}/b/1?side=reviewers`);
  await expect(page.locator(".sl-told blockquote")).toContainText("A customer lost log lines.Written by demo, on CL 101");
});

test("a sentence that is being written survives a new explanation", async ({ page }) => {
  const base = await draft(page), [, reason] = await points(page, base);
  await page.goto(`${base}/b/1#${reason.key}`);
  await press(page, "Write the reason").click();
  await page.keyboard.type("Half a sen");
  expect((await page.request.post(api(base, "/guided"))).ok()).toBe(true);
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided.state, { timeout: 60_000 }).toBe("ready");
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.keyboard.type("tence.");
  await expect(card(page).locator("textarea")).toHaveValue("Half a sentence.");
  await expect(card(page).locator("textarea")).toBeFocused();
  await page.reload();
  await expect(card(page).locator("textarea")).toHaveValue("Half a sentence.");
});

test("Ask the reviewers makes a comment of the point's line; a question to the AI on a point stays the creator's", async ({ page, browser }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  await press(page, "More for this point").click();
  await page.getByRole("menuitem", { name: "Ask the reviewers" }).click();
  await page.getByLabel("What do you want to ask?").fill("Is one long line worth an exit code?");
  await expect(card(page)).toContainText("Your comment on uart.c, line 17, for everybody in this review.");
  await press(page, "Ask the reviewers").click();
  await expect(card(page).locator(".sl-became")).toHaveText("You asked the reviewers");
  await expect(page.locator(".sl-scroll .thread")).toContainText("Is one long line worth an exit code?");
  await press(page, "Ask AI").click();
  await expect(card(page)).toContainText("Only you see the question and the answer.");
  await card(page).locator("textarea").fill("Who reads the exit code?");
  await card(page).getByRole("button", { name: "Ask", exact: true }).click();
  await expect(card(page).locator(".comment.ai")).toContainText("logger_flush drops the -2", { timeout: 30_000 });
  await page.goto(`${base}#comments`);
  await expect(page.locator(".sl-comments")).toContainText("Who reads the exit code?");
  await page.locator(".sl-comments a", { hasText: "Who reads the exit code?" }).click();
  await expect(card(page).locator(".gd-said")).toBeFocused();

  await page.request.post(api(base, "/share"));
  const ana = await guest(browser);
  await ana.goto(`${base}#comments`);
  await expect(ana.locator(".sl-comments")).toContainText("Is one long line worth an exit code?");
  await expect(ana.locator("main")).not.toContainText("Who reads the exit code?");
  await ana.context().close();
});

test("the lines of a point lead to the code beside it, also to code that the change only reaches", async ({ page }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  await expect(marked(page)).toHaveAttribute("data-key", "driver/uart.c|new|17");
  await card(page).getByRole("button", { name: "main.c:13" }).click();
  await expect(marked(page)).toHaveAttribute("data-key", "app/main.c|new|13");
  await expect(marked(page)).toBeInViewport();
  await card(page).getByRole("button", { name: "uart.c:17" }).click();
  await expect(marked(page)).toHaveAttribute("data-key", "driver/uart.c|new|17");
  await expect(marked(page)).toBeInViewport();
});

test("a group of places is settled with one press, a single one too, and Explore agrees", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => {                                                      // the checks of two batches in one group
    if (v.role !== "creator") return;
    const m = v.batches[0].more!;
    m.rows = [{ label: "Hazard", rows: m.rows.flatMap((g) => g.rows), shown: 2, at: "", text: "" }];
    m.taken_out = [{ of: "solution", text: "The count may overflow.", why: "no line shows it", instead: "The count is one byte wide." }];
    m.effects = [{ key: "effect-1", label: "main", path: "app/main.c", line: 13, verdict: "unclear", text: "The exit code may confuse a script." }];
  });
  await page.goto(`${base}/explore`);
  const open = page.locator(".ws-progress"), count = async () => Number(/(\d+) checks? open/.exec(await open.innerText())?.[1] ?? 0);
  await expect(open).toContainText(/checks? open/);
  const was = await count();
  await page.goto(`${base}/b/1#more`);
  await expect(card(page)).toContainText("Suggested by AI, confirmed by nobody");
  await expect(card(page)).toContainText("The changelist description doesn't say why the limit is 64.");
  await card(page).getByText("1 sentence of the AI taken out by its second look").click();
  await expect(card(page)).toContainText("Nobody confirmed these");
  await expect(card(page)).toContainText("Put in its place: “The count is one byte wide.”");
  await expect(card(page).getByRole("button", { name: /^Looks fine: / })).toHaveCount(4);
  await press(page, "All look fine: Something here may go wrong").click();
  await expect(card(page).getByText("Looks fine to you")).toHaveCount(3);
  await expect(card(page).locator("footer")).toHaveText("1 to look over, 1 only to know");
  await seen(page);
  await press(page, /^Reopen: logger_flush/i).click();
  await expect(card(page).locator("footer")).toHaveText("2 to look over, 1 only to know");
  const marks = Object.keys(await (await page.request.get(api(base, "/checks/marks"))).json());
  expect(marks.map((k) => k.split("|")[0]).sort()).toEqual(["hazard", "reader"]);
  await page.goto(`${base}/explore`);
  await expect.poll(count).toBe(was - 2);                                                                      // those two, and no other
  await page.request.delete(api(base, `/checks/${encodeURIComponent(marks[0])}/mark`));                     // in another window
  await page.goBack();
  await expect(card(page).locator("footer")).toHaveText("3 to look over, 1 only to know");
  await page.goto(`${base}/b/4`);
  await press(page, /^Looks fine: Nothing in the code ties/).click();                                         // what isn't known has a mark too
  await expect(card(page).locator("footer")).toHaveText("All looked over");
  await expect(tabs(page).getByRole("link", { name: /Engine steps by 3/ })).toContainText("settled");
});

test("what is settled at a point is settled in Explore, without loading the page again, and the other way round", async ({ page }) => {
  const base = await draft(page);
  const explore = async () => { await page.getByRole("button", { name: /^Review menu/ }).click(); await page.getByRole("menuitem", { name: "Explore all code" }).click(); };
  await page.goto(`${base}/explore`);                                                                         // the point's check is of a kind that Explore hides at first
  const outline = page.locator("aside.ws-outline"), hide = outline.locator("details.ws-hidden");
  await outline.getByRole("button", { name: "Checks" }).click();
  await hide.locator("summary").click();
  await hide.getByLabel("Confirm").check();
  await page.goto(`${base}/b/1`);
  await explore();
  await expect(page.locator(".ws-progress")).toBeVisible();
  const text = await page.locator(".ws-progress").innerText();
  await page.goBack();
  await press(page, "Fine as it is").click();
  await expect(card(page).locator(".sl-became")).toHaveText("Fine as it is");
  await explore();
  await expect(page.locator(".ws-progress")).not.toHaveText(text);
  await page.goBack();
  await press(page, "Undo").click();
  await expect(press(page, "Fine as it is")).toBeVisible();
  await explore();
  await expect(page.locator(".ws-progress")).toHaveText(text);
});

test("Share asks once while points are open, and then shows what reviewers get, with a way back", async ({ page, browser }) => {
  const base = await draft(page), ana = await guest(browser);
  await ana.goto(base);
  await expect(ana.getByRole("heading", { name: "Not shared" })).toBeVisible();
  await page.goto(base);
  await share(page).click();
  const asks = page.getByRole("group", { name: "Share it as it is?" });
  await expect(asks).toContainText("Still open: 1 to check, 5 reasons missing. Reviewers won’t see any of it. Share anyway?");
  await asks.getByRole("button", { name: "Not yet" }).click();
  await expect(share(page)).toBeFocused();
  expect((await (await page.request.get(api(base))).json()).review.shared_at).toBeNull();
  await seen(page);
  await share(page).click();
  await asks.getByRole("button", { name: "Share anyway" }).click();
  await expect(head(page)).toHaveText("What was wrong or needed");
  await expect(share(page)).toHaveCount(0);
  await page.getByRole("link", { name: "Your points" }).click();
  await expect(head(page)).toHaveText("1 to check, 5 reasons missing");
  await expect(share(page)).toHaveCount(0);
  await expect(page.locator(".sl-foot")).toContainText("Shared with reviewers on 2");

  const words = (await points(page, base)).flatMap((p) => [p.title, p.what, p.hit, p.ask]).filter((t) => t && t !== "No reason given.").map((t) => t.replaceAll("`", ""));
  const got: string[] = [];
  ana.on("response", async (r) => { if (r.url().includes("/api/")) got.push(await r.text().catch(() => "")); });
  await ana.reload();
  await expect(head(ana)).toHaveText("What was wrong or needed");
  await expect(ana.getByRole("link", { name: /Your points|What reviewers see/ })).toHaveCount(0);
  for (let i = 0; i < 8; i++) { await next(ana).click(); for (const w of words) await expect(ana.locator("main")).not.toContainText(w); }
  expect(got.length).toBeGreaterThan(4);
  expect(words.filter((w) => got.some((t) => t.replaceAll("`", "").includes(w)))).toEqual([]);
  await ana.goto(`${base}/b/1?side=points#more`);                                                             // an address of the creator's
  await expect(ana.locator(".sl-card")).toHaveCount(0);
  await ana.context().close();
});

test("with every point settled Share asks nothing", async ({ page }) => {
  const base = await draft(page);
  await settleAll(page, base);
  await page.goto(base);
  await expect(head(page)).toHaveText("Other places: 9 to look over, 1 only to know");
  await share(page).click();
  await expect(head(page)).toHaveText("What was wrong or needed");
  expect((await (await page.request.get(api(base))).json()).review.shared_at).not.toBeNull();
});

test("What reviewers see is what the server gives them, and says so; its creator can't approve it, and a comment made there stays", async ({ page, browser }) => {
  const base = await draft(page), asked: string[] = [];
  page.on("request", (r) => { if (/\/(slides|comments)/.test(r.url())) asked.push(new URL(r.url()).search); });
  await page.goto(`${base}/b/2`);
  await page.getByRole("link", { name: "What reviewers see" }).click();
  await expect(page.locator(".sl-topic.open")).toContainText("No log level");                                 // the same batch
  await expect(page.getByRole("link", { name: "Your points" })).toBeFocused();
  expect(asked.filter((s) => s === "?as=reviewer").length).toBeGreaterThanOrEqual(2);
  await next(page).click();
  await expect(page.locator(".sl-theirs")).toHaveText("What reviewers see");
  await expect(page.locator("main")).not.toContainText(/Looks good|Does this solve the issue/);
  const { batches } = await view(page, base);                // as somebody did before, whom the page still let
  expect((await page.request.put(api(base, `/ticks/batch/${batches[1].key}`))).ok()).toBe(true);
  await page.locator(".sl-told").getByRole("button", { name: "Comment", exact: true }).click();
  await page.locator(".sl-told textarea").fill("Levels are 1 to 3.");
  await page.locator(".sl-told form, .sl-told .composer").getByRole("button", { name: "Comment", exact: true }).click();
  await expect(page.locator(".sl-told .comment")).toContainText("Levels are 1 to 3.");
  await page.getByRole("link", { name: "Your points" }).click();
  await expect(card(page)).toBeVisible();
  await page.goto(`${base}?side=reviewers`);
  await expect(page.locator(".sl-about")).toContainText("Reviewers see this once you share it.");
  await expect(page.locator("main")).not.toContainText("reviewed");
  await share(page).click();
  await page.getByRole("button", { name: "Share anyway" }).click();
  await expect(share(page)).toHaveCount(0);
  const ana = await guest(browser);
  await ana.goto(`${base}/b/2#solution`);
  await expect(ana.locator(".sl-theirs")).toHaveCount(0);
  await expect(ana.getByRole("button", { name: "Looks good" })).toBeVisible();
  await expect(ana.locator("main")).not.toContainText("Looks good to");
  await expect(ana.locator(".sl-told .comment")).toContainText("Levels are 1 to 3.");
  await expect(head(ana)).toHaveCount(0);
  await ana.context().close();
});

test("a comment on a topic leads from the points to the side where it stands", async ({ page }) => {
  const base = await draft(page), b = (await view(page, base)).batches[0];
  const { id } = await (await page.request.post(api(base, "/comments"), { data: { body: "On the solution.", anchor_kind: "batch", anchor: { key: b.key, title: b.title, text: `The solution: ${b.solution!.title}` } } })).json();
  await page.goto(`${base}#comments`);
  await page.locator(".sl-comments a", { hasText: "On the solution." }).click();
  await expect(page.locator(".sl-topic.open")).toContainText("On the solution.");
  await page.goto("about:blank");
  await page.goto(`${base}#comment-${id}`);                                                                  // an address that says no side
  await expect(page.locator(".sl-topic.open")).toContainText("On the solution.");
});

test("without points the creator reads so in a sentence, and goes on to sharing or to what reviewers see", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => { if (v.role === "creator") for (const b of v.batches) Object.assign(b, { points: [], more: { rows: [], effects: [], unjudged: [], look: [], left_out: [], unknown: [], marked: [], taken_out: [] } }); });
  await page.goto(base);
  await expect(head(page)).toHaveText("Nothing to settle");
  await expect(page.locator(".sl-list")).toContainText("The AI found nothing to fix, to check or to ask");
  await expect(page.locator(".sl-list ol")).toHaveCount(0);
  await expect(page.locator(".sl-about")).not.toContainText("Settle these points");
  await expect(share(page)).toBeVisible();
  await page.goto(`${base}/b/1`);
  await expect(page.locator(".sl-left")).toContainText("Nothing to settle here.");
  await page.goto(base);
  await next(page).click();
  await expect(head(page)).toHaveText("What was wrong or needed");
});

test("a batch without an explanation says so on the creator's side too, with its other places and a way to try again", async ({ page }) => {
  await login(page);
  const { id } = await (await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "Leave the engine unexplained." } })).json(), base = `/r/${id}`;
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true });
  await page.goto(`${base}/b/4`);
  await expect(page.locator(".sl-left")).toContainText("Nothing explains this batch yet.");
  await expect(card(page)).toContainText("Other places: 1 to look over");
  await expect(page.locator(".gd-line.a, .gd-line.d")).not.toHaveCount(0);
  const asked = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith(api(base, "/guided")));
  await page.locator(".sl-left").getByRole("button", { name: "Try again" }).click();
  await asked;
  await expect(page.getByRole("heading", { level: 1, name: SHORTS[3] })).toBeVisible();
});

/** The review as it is while its explanation is being made: `told` is what the creator hears of that. */
async function making(page: Page, base: string, told: object, state = "making", why = "") {
  await page.route(/\/api\/reviews\/\d+$/, async (r) => {
    const res = await r.fetch(), j = await res.json();
    await r.fulfill({ response: res, json: { ...j, guided: { state, why, scenes: "none", read: false, kept: false } } });
  });
  await page.route("**/making", (r) => r.fulfill({ json: told }));
  await page.goto(base);
}
const ASKS = [{ cl: 101, about: "trigger", text: "What made you change the uart now?", said: "" }, { cl: 103, about: "noticed", text: "Who noticed it?", said: "" }];

test("while it is being made the creator sees how far it is, answers what is missing at once, or skips it, and can share", async ({ page }) => {
  const base = await draft(page), sent: unknown[] = [];
  await making(page, base, { step: "chapters", done: 1, of: 4, asks: ASKS });
  await page.route("**/reasons/*", (r) => { sent.push([new URL(r.request().url()).pathname.split("/").at(-1), r.request().postDataJSON()]); return r.fulfill({ status: 202, json: { cl: 101, kind: "trigger", about: "", text: "", by: "demo", at: "", queued: true } }); });
  const panel = page.getByRole("region", { name: "The explanation" });
  await expect(panel.getByRole("status")).toHaveText("Writing the issue and the solution of each batch: 1 of 4");
  await expect(panel.getByRole("progressbar")).toBeVisible();
  await panel.getByLabel("CL 101: What made you change the uart now?").fill("A customer lost log lines.");
  await panel.getByRole("button", { name: "Post the reason" }).click();
  await expect(panel.getByLabel("CL 103: Who noticed it?")).toBeFocused();
  expect(sent).toEqual([["101", { text: "A customer lost log lines.", about: "trigger", was: "" }]]);
  await panel.getByRole("button", { name: "Skip" }).click();
  await expect(panel.locator("textarea")).toHaveCount(0);
  expect(sent).toHaveLength(1);
  await expect(panel.getByRole("button", { name: "Share with reviewers" })).toBeVisible();
});

test("an early answer that is being written stays when the explanation is ready, and is there at its point", async ({ page }) => {
  const base = await draft(page);
  await making(page, base, { step: "reasons", done: 0, of: 0, asks: ASKS });
  const words = page.getByLabel("CL 101: What made you change the uart now?");
  await words.fill("Half a sentence");
  await page.unroute(/\/api\/reviews\/\d+$/);
  await expect(page.getByRole("button", { name: "Show it" })).toBeVisible({ timeout: 20_000 });
  await expect(words).toHaveValue("Half a sentence");
  await page.getByRole("button", { name: "Show it" }).click();
  await page.goto(`${base}/b/1#${(await points(page, base))[1].key}`);
  await expect(card(page).locator("textarea")).toHaveValue("Half a sentence");
});

test("a review whose explanation failed can be shared", async ({ page }) => {
  const base = await draft(page);
  await making(page, base, {}, "failed", "the model is away");
  await expect(page.locator(".gd-state")).toContainText("The explanation failed: the model is away.");
  await page.route(/\/slides$/, (r) => r.fulfill({ status: 404, json: { detail: "none" } }));
  await share(page).click();
  await expect(share(page)).toHaveCount(0);
  expect((await (await page.request.get(api(base))).json()).review.shared_at).not.toBeNull();
});
