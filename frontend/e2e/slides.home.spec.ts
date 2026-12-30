import { type Browser, expect, type Page } from "@playwright/test";
import { GUIDED, login, reviewMenu, storyLink } from "./helpers";
import { forget, next, review, SHORTS, SLIDES, slides, STOPS, tabs, test, topic } from "./slides.helpers";

/** Which page a review with AI opens on, while its explanation is made, fails, or is made again: its slides, or its changes, and never another
 * under its reader. And what the changes keep of what is said (spec 2026-12-24-guided-read §3, for the slides of 2026-12-27-issue-then-solution). */

test.use({ baseURL: GUIDED, viewport: { width: 1280, height: 900 } });
test.afterEach(async ({ page }) => { await page.unrouteAll({ behavior: "ignoreErrors" }); await forget(page); });           // what the tests share is as it was

const HEADLINE = "Sending over 64 bytes to the UART now fails, and the failure is counted";
const headline = (page: Page) => page.getByRole("heading", { level: 1, name: HEADLINE });
const files = (page: Page) => page.getByRole("region", { name: "Changed files" });
const line = (page: Page) => page.locator(".gd-state");
const thread = (at: Page | ReturnType<Page["locator"]>, text: string) => at.locator(".thread", { hasText: text });
const FILE = `?${new URLSearchParams({ file: "//fixture/service/logger.c", cl: "104" })}`, UART = `?${new URLSearchParams({ file: "//fixture/driver/uart.c", cl: "101" })}`;
const logger = (page: Page) => page.getByRole("region", { name: "service/logger.c in CL 104" });
const api = (base: string, rest = "") => `/api${base.replace("/r/", "/reviews/")}${rest}`;
/** The reader comes back to the window from another. */
const refocus = (page: Page) => page.evaluate(() => window.dispatchEvent(new Event("focus")));
/** To the changes, or to all code, by the menu. */
const goTo = async (page: Page, name: string) => (await reviewMenu(page)).getByRole("menuitem", { name }).click();
/** A page of somebody who doesn't own the review. */
async function guest(browser: Browser): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: GUIDED })).newPage();
  await login(page, "guest");
  return page;
}
const say = async (page: Page, base: string, kind: string, anchor: object, body: string) =>
  (await (await page.request.post(api(base, "/comments"), { data: { body, anchor_kind: kind, anchor } })).json()).id as number;

/** Starts a comment on the changed line of uart.c on the Changes page; its box. */
async function draft(page: Page) {
  await page.locator(".bd-ln.a", { hasText: "return -2;" }).first().click();
  const box = page.locator(".bd-thread").getByPlaceholder("Leave a comment…");
  await box.fill("Why two?");
  return box;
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

/** A review for one test alone. `design_context` can ask the fake model for less. */
async function another(page: Page, design_context = ""): Promise<string> {
  await login(page);
  const made = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context } });
  expect(made.ok()).toBe(true);
  const { id } = await made.json();
  await expect.poll(async () => (await (await page.request.get(`/api/reviews/${id}`)).json()).guided, { timeout: 90_000 })
    .toMatchObject({ state: "ready", read: true });
  return `/r/${id}`;
}

test("while the explanation is written the page is the changes, and never swaps under its reader", async ({ page }) => {
  const base = await review(page), now = await says(page, base, { state: "making", read: false });
  await page.goto(base);
  await expect(line(page).getByRole("status")).toHaveText("The explanation is being written.");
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
  const base = await review(page), now = await says(page, base, { state: "making", read: true });
  let title = HEADLINE;
  await slides(page, (v) => { v.headline = title; });
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  await expect(line(page).getByRole("status")).toHaveText("A new explanation is being written. This one stays until you open the new one.");
  title = "Another headline";
  Object.assign(now, { state: "ready" });
  await expect(line(page)).toContainText("A new explanation is ready.");
  await expect(headline(page)).toBeVisible();
  await line(page).getByRole("button", { name: "Show it" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Written by AI: Another headline");
});

test("an explanation that failed says why, and only the owner can try again", async ({ page, browser }) => {
  const base = await review(page);
  await says(page, base, { state: "failed", why: "the model didn't answer", read: false });
  await page.goto(base);
  await expect(line(page)).toContainText("The explanation failed: the model didn't answer.");
  await expect(files(page).getByRole("link").first()).toBeVisible();
  await page.route("**/api/reviews/*/guided", (r) => r.fulfill({ status: 409, json: { detail: "the review is running" } }));
  await line(page).getByRole("button", { name: "Try again" }).click();
  await expect(line(page).getByRole("alert")).toContainText("the review is running");

  const other = await guest(browser);
  await says(other, base, { state: "failed", why: "the model didn't answer", read: false });
  await other.goto(base);
  await expect(line(other).getByRole("status")).toHaveText("The explanation failed.");                       // the server's words are the owner's
  await expect(other.getByRole("button", { name: /Try again|Re-run/ })).toHaveCount(0);
  await other.unrouteAll({ behavior: "ignoreErrors" });
  await other.context().close();
});

test("a failed retry keeps the read there is, with the reason for its owner", async ({ page }) => {
  const base = await review(page);
  await says(page, base, { state: "ready", why: "the model didn't answer", read: true, kept: true });
  await page.goto(base);
  await expect(headline(page)).toBeVisible();
  await expect(line(page)).toContainText("A new explanation couldn't be written: the model didn't answer. This is the one from before.");
  await expect(line(page).getByRole("button", { name: "Try again" })).toBeVisible();
});

test("a review from before guided reads opens as it always did", async ({ page }) => {
  const base = await review(page);
  await says(page, base, { state: "old", read: false });
  await page.goto(base);
  await expect(page.locator(".ws-rail")).toBeVisible();
  await expect(page.locator(".sl-page, .ch-page, .ws-guided")).toHaveCount(0);
});

test("the explanation and Explore link to each other, and old links open what they opened", async ({ page }) => {
  const base = await review(page);
  await page.goto(base);
  await goTo(page, "Explore all code");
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
    await expect(page.locator(".sl-page, .ch-page"), old).toHaveCount(0);
  }
});

for (const state of ["off", "old"]) {
  test(`the read stays on the screen when the review turns "${state}"`, async ({ page }) => {
    const base = await review(page), now = await says(page, base, { state: "making", read: true });
    await page.goto(base);
    await expect(headline(page)).toBeVisible();
    Object.assign(now, { state, read: false });
    await expect(line(page)).toContainText("No new explanation is being written. This is the one from before.");
    await expect(headline(page)).toBeVisible();
    await tabs(page).getByRole("link", { name: SHORTS[1] }).click();
    await expect(topic(page)).toHaveText(STOPS[2][0]);
    await goTo(page, "Explore all code");
    await expect(page.locator(".ws-rail")).toBeVisible();
    await expect(page.locator(".ws-guided")).toHaveCount(0);                             // there is nothing to go back to
  });

  test(`the changes and a draft stay when the review turns "${state}"`, async ({ page }) => {
    const base = await review(page), now = await says(page, base, { state: "making", read: false });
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
  const base = await review(page), now = await says(page, base, { state: "making", read: false });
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
  const base = await review(page);
  await page.goto(base + FILE);
  const here = async () => {
    await expect(logger(page)).toBeVisible();
    await expect(line(page)).toContainText("The explanation is ready.");
    await expect(page.locator(".sl-page")).toHaveCount(0);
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
  const base = await review(page);
  await page.goto(base);
  await goTo(page, "Changes");
  await expect(page).toHaveURL(new RegExp(`${base}/changes$`));
  await expect(files(page)).toBeVisible();
  await page.goBack();
  await expect(headline(page)).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await (await reviewMenu(page)).getByRole("menuitem", { name: "Changes" }).click();
  await expect(files(page)).toBeVisible();
  await line(page).getByRole("button", { name: "Show it" }).click();
  await expect(headline(page)).toBeFocused();
});

test("a read that can't be loaded leaves the changes to work with", async ({ page }) => {
  const base = await review(page);
  let down = true;
  await page.route(SLIDES, (r) => (down ? r.fulfill({ status: 500, json: { detail: "the disk is full" } }) : r.fallback()));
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
  const base = await review(page), now = await says(page, base, { state: "ready", why: "no answer", read: true, kept: true });
  let title = HEADLINE;
  await slides(page, (v) => { v.headline = title; });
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

test("coming back to the window fetches the read again only when something changed, and draws nothing else", async ({ page, browser }) => {
  const base = await review(page), got: number[] = [];
  page.on("response", (r) => { if (SLIDES.test(r.url()) && r.request().method() === "GET") got.push(r.status()); });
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
  await expect.poll(() => got).toEqual([200, 304]);        // it asked once more when it was told what stands there
  const after = drawn();
  await refocus(page);
  await expect.poll(() => got).toEqual([200, 304, 304]);
  expect(await after).toEqual([]);

  const { batches } = await (await page.request.get(api(base, "/slides"))).json(), two = await guest(browser);
  expect((await two.request.put(api(base, `/ticks/batch/${batches[3].key}`))).ok()).toBe(true);              // what others do shows without a word
  await refocus(page);
  await expect.poll(() => got.filter((s) => s === 200).length).toBe(2);                                       // it may have been told, too, that something changed
  await expect(line(page)).toHaveText("");
  await expect(headline(page)).toBeVisible();
  await page.goto(`${base}/b/4#solution`);
  await expect(page.locator(".sl-names")).toContainText("Looks good to guest");
  await expect(page.getByRole("button", { name: "Looks good" })).toHaveCount(0);                              // which is theirs to say, not its creator's
  await expect(tabs(page).getByRole("link", { name: "reviewed" })).toHaveCount(0);
  await two.request.delete(api(base, `/ticks/batch/${batches[3].key}`));
  await two.context().close();
});

test("a new read that says the same is told, until the reader goes on", async ({ page }) => {
  const base = await review(page), now = await says(page, base, { state: "making", read: true });
  await page.goto(base);
  await expect(line(page)).toContainText("A new explanation is being written.");
  now.state = "ready";
  await expect(line(page).getByRole("status")).toHaveText("A new explanation was made. It says the same as this one.");
  await tabs(page).getByRole("link", { name: SHORTS[1] }).click();
  await expect(line(page)).toHaveText("");
});

test("a window that is come back to offers a read made meanwhile, and keeps a draft", async ({ page }) => {
  const base = await review(page), now = await says(page, base, { state: "ready", read: true });
  let title = HEADLINE;
  await slides(page, (v) => { v.headline = title; });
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
  const base = await another(page), address = `/api${base.replace("/r/", "/reviews/")}`;
  let run = 1;
  await page.route("**/api/reviews/*/stories", async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: { ...j, stories: j.stories.map((s: any) => ({ ...s, title: `Run ${run}: ${s.title}` })) } });
  });
  await page.goto(base);
  await goTo(page, "Explore all code");
  await expect(await storyLink(page, /Run 1: /)).toBeVisible();
  await page.goBack();
  await expect(headline(page)).toBeVisible();

  const other = await page.context().newPage();
  await other.goto(base);
  const asked: string[] = [];                                                            // the page is told of the run, or finds it when it is come back to
  page.on("request", (r) => { const m = /\/reviews\/\d+\/(stories|findings|names|reading|overview)$/.exec(new URL(r.url()).pathname); if (m) asked.push(m[1]); });
  const ended = async () => (await (await other.request.get(address)).json()).stages.find((s: any) => s.name === "ingest").finished_at;
  const before = await ended();
  await expect.poll(() => Date.now() - Date.parse(before)).toBeGreaterThan(1500);        // its times are in seconds
  run = 2;
  await (await reviewMenu(other)).getByRole("menuitem", { name: "Re-run", exact: true }).click();
  await expect.poll(async () => {
    const j = await (await other.request.get(address)).json(), at = await ended();
    return !!at && at !== before && j.guided.state === "ready" && ["done", "degraded"].includes(j.review.status);
  }, { timeout: 90_000 }).toBe(true);
  await other.close();

  await refocus(page);
  await goTo(page, "Explore all code");
  await expect(await storyLink(page, /Run 2: /)).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect(asked.sort()).toEqual(["findings", "names", "overview", "reading", "stories"]);
});

for (const [state, text] of [["waiting", "The explanation is being written."], ["making", "The explanation is being written."],
                             ["failed", "The explanation failed: no answer."], ["off", "No explanation is being written any more."]]) {
  test(`the changes say "${state}" once there is no read any more, though one was loaded`, async ({ page }) => {
    const base = await review(page), now = await says(page, base, { state: "ready", read: true });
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
  const base = await review(page), other = await guest(browser);
  const now = await says(other, base, { state: "making", read: true });
  await other.goto(base);
  await expect(line(other)).toContainText("A new explanation is being written.");
  Object.assign(now, { state: "ready", kept: true });
  await expect(line(other).getByRole("status")).toHaveText("A new explanation couldn't be written. This is the one from before.");
  await other.unrouteAll({ behavior: "ignoreErrors" });
  await other.context().close();
});

test("the read come back to from the changes isn't replaced by a newer one", async ({ page }) => {
  const base = await review(page);
  let title = HEADLINE;
  await slides(page, (v) => { v.headline = title; });
  await page.goto(base);
  await goTo(page, "Changes");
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
  const base = await review(page);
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

for (const [what, edit] of [["moved by one", (t: string) => `int early;\n${t}`], ["is gone", (t: string) => t.replace(/^.*return -2;\n/m, "")]] as const)
  test(`a draft on the changes whose line ${what} is listed with what it was written about, under no other line`, async ({ page }) => {
    const base = await review(page), at = `${base}?${new URLSearchParams({ file: "//fixture/driver/uart.c", cl: "101" })}`;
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
  const base = await review(page), at = `${base}?${new URLSearchParams({ file: "//fixture/driver/uart.c", cl: "101" })}`;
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

test("a comment whose line says something else now says what it was written about on the changes", async ({ page }) => {
  const base = await review(page), at = { path: "//fixture/service/logger.c", cl: 105, side: "new", line: 7 };
  await say(page, base, "line", { ...at, text: "lg->level = 9;" }, "Why nine?");
  await page.goto(`${base}?${new URLSearchParams({ file: at.path, cl: "105" })}`);
  const box = page.locator(".bd-thread");
  await expect(thread(box, "Why nine?")).toBeVisible();
  await expect(box).toContainText("Written about: “lg->level = 9;”");
  await box.getByPlaceholder("Start another discussion…").fill("And this one?");
  await box.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread(box, "And this one?")).toBeVisible();
  await expect(box.getByText("Written about:")).toHaveCount(1);
});

test("a comment being written on the changes stays over other files, other pages and a reload", async ({ page }) => {
  const base = await review(page), box = page.locator(".bd-thread").getByPlaceholder("Leave a comment…");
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


test("a batch without an explanation says so and has its code, and the owner can try again", async ({ page }) => {
  const base = await another(page, "Leave the engine unexplained.");
  await page.goto(`${base}/b/4?side=reviewers`);
  await expect(page.locator(".sl-left")).toContainText("Nothing explains this batch yet. Its code is here to read.");
  await expect(page.locator(".gd-line.a, .gd-line.d")).not.toHaveCount(0);
  await expect(page.getByRole("button", { name: "Looks good" })).toHaveCount(0);                              // its creator has nothing to approve
  const asked = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith(api(base, "/guided")));
  await page.locator(".sl-bare").getByRole("button", { name: "Try again" }).click();
  await asked;
  await expect(page.getByRole("heading", { level: 1, name: SHORTS[3] })).toBeVisible();                       // the one there is stays on the screen
});

test("a line that two changelists wrote is commented on in the later one, and shows on its diff", async ({ page }) => {
  const base = await review(page);
  await page.goto(`${base}/b/2#solution`);
  const two = page.locator('.gd-line[data-key="service/logger.c|new|7"]').first();
  await expect(two).toContainText("lg->level = 2;");
  await two.click();
  await page.locator(".gd-thread textarea").fill("Why 2 now?");
  await page.locator(".gd-thread").getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread(page, "Why 2 now?")).toBeVisible();
  const [c] = await (await page.request.get(api(base, "/comments"))).json();
  expect(c).toMatchObject({ anchor_kind: "line", anchor: { path: "//fixture/service/logger.c", cl: 105, side: "new", line: 7 } });
  const at = (cl: string) => page.goto(`${base}?${new URLSearchParams({ file: "//fixture/service/logger.c", cl })}`);
  await at("105");
  await expect(thread(page.locator(".bd-thread"), "Why 2 now?")).toBeVisible();
  await at("103");
  await expect(page.locator(".ch-file")).toBeVisible();
  await expect(thread(page, "Why 2 now?")).toHaveCount(0);
});

test("comments on what an explanation no longer has are on the overview, on the changes and in Explore", async ({ page }) => {
  const base = await review(page), key = `guided-read-${"0a".repeat(10)}`;
  await say(page, base, "batch", { key, title: "An older batch", text: "Is `n` right?" }, "On a batch");
  await say(page, base, "scene", { key, act: "now", step: 1, text: "The write is refused." }, "On a drawing");
  await say(page, base, "line", { path: "//fixture/app/main.c", side: "new", line: 900, text: "int gone;" }, "On a line");
  await page.goto(`${base}#comments`);
  await expect(page.getByRole("region", { name: "Not shown in a batch" }).locator(".cm-about")).toHaveText(["on the batch “An older batch”: “Is `n` right?”",
    "On an earlier drawing: “The write is refused.”", "on main.c:900, “int gone;”"]);
  await page.goto(`${base}/changes`);
  for (const t of ["on the batch “An older batch”: “Is `n` right?”", "On an earlier drawing: “The write is refused.”"])
    await expect(page.locator(".cm-about", { hasText: t })).toBeVisible();
  await page.goto(`${base}/explore`);
  await page.locator("summary, button", { hasText: "Discussion · 2 comments, 1 on stories and code" }).first().click();
  await expect(page.locator(".cm-about", { hasText: "On an earlier drawing" })).toBeVisible();
  await expect(page.locator(".cm-about", { hasText: "An older batch" })).toBeVisible();
});

test("a draft on a slide stays: the changes, Explore, a reload, and an explanation that says the same of it", async ({ page }) => {
  const base = await review(page), now = await says(page, base, { state: "ready", read: true });
  let said = "";
  await slides(page, (v) => { if (said) v.batches[1].solution!.what = said; });
  await page.goto(`${base}/b/1#solution`);
  const box = page.locator(".gd-thread").getByPlaceholder("Leave a comment…");
  await page.locator('.gd-line[data-new="18"]').first().click();
  await box.fill("Half a thought");
  await goTo(page, "Changes");
  await expect(page.locator(".ch-page")).toBeVisible();
  await page.goBack();
  await expect(box).toHaveValue("Half a thought");
  await goTo(page, "Explore all code");
  await expect(page.locator(".ws-rail")).toBeVisible();
  await page.goBack();
  await expect(box).toHaveValue("Half a thought");
  await page.reload();
  await expect(box).toHaveValue("Half a thought");
  now.state = "making";
  await refocus(page);
  await expect(line(page)).toContainText("being written");
  await expect(box).toHaveValue("Half a thought");
  said = "It says something else.";
  now.state = "ready";
  await line(page).getByRole("button", { name: "Show it" }).click({ timeout: 30_000 });
  await next(page).click();
  await expect(box).toHaveValue("Half a thought");
});

test("a batch that isn't there is said not to be", async ({ page }) => {
  await page.goto(`${await review(page)}/b/99`);
  await expect(headline(page)).toBeVisible();
  await expect(page.getByText("There is no batch 99 here.")).toBeVisible();
});
