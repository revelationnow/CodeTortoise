/** A creator's way through a review whose model goes away (spec 2026-12-27-issue-then-solution §4 and §5): what they settle and answer counts at once and stays,
 * what was sent is never called unsent, the share dialog says what reviewers get, and sharing can be taken back. */
import { type Browser, expect, type Locator, type Page } from "@playwright/test";
import type { Point, SlidesView } from "../src/slides/types";
import { login, SCENES, seen } from "./helpers";
import { fits, slides, tabs, test, theme } from "./slides.helpers";

test.use({ baseURL: SCENES });
const TWO = [{ width: 1440, height: 900 }, { width: 390, height: 844 }], SERVICE = "http://127.0.0.1:8797";
declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.ANSWER_SHOTS;
const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
const guided = async (page: Page, base: string) => (await (await page.request.get(api(base))).json()).guided;
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
const settled = (page: Page, base: string) => expect.poll(async () => { const g = await guided(page, base); return g.read && !["waiting", "making"].includes(g.state) && g.scenes !== "making"; }, { timeout: 90_000 }).toBe(true);
let count = 0;
const names: string[] = [];
test.afterEach(async ({ request }) => { for (const name of names.splice(0)) await request.post(`${SERVICE}/back`, { data: { name } }); });

interface Draft { base: string; away: () => Promise<unknown>; back: () => Promise<unknown> }
async function draft(page: Page): Promise<Draft> {
  await login(page);
  const name = `s${Date.now()}w${test.info().workerIndex}n${count++}`, tell = (what: string) => page.request.post(`${SERVICE}/${what}`, { data: { name } });
  names.push(name);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: `Say one thing to fix and one to know. The service of ${name}.` } });
  const base = `/r/${(await res.json()).id}`;
  await settled(page, base);
  return { base, away: () => tell("away"), back: () => tell("back") };
}
async function reviewer(browser: Browser, viewport: { width: number; height: number }): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: SCENES, viewport })).newPage();
  await login(page, "ana");
  return page;
}
const card = (page: Page) => page.locator(".sl-card"), press = (page: Page, name: string) => card(page).getByRole("button", { name, exact: true }), became = (page: Page) => card(page).locator(".sl-became");
const asks = (page: Page) => page.getByRole("group", { name: "Share it as it is?" }), share = (page: Page) => page.getByRole("button", { name: "Share with reviewers" });
const reasons = async (page: Page, base: string): Promise<{ n: number; p: Point }[]> => (await view(page, base)).batches.flatMap((b) => (b.points ?? []).filter((p) => p.kind === "reason" && p.cl !== null).map((p) => ({ n: b.n, p })));
const more = (page: Page, i = 0) => page.locator(".sl-topic.open").getByRole("button", { name: "More for this answer" }).nth(i), item = (page: Page, name: string) => page.getByRole("menuitem", { name });
const quotes = (page: Page) => page.locator(".sl-topic.open blockquote");
async function shot(page: Page, name: string, size: { width: number }) {
  if (!SHOTS) return;
  for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${name}-${size.width}-${t}.png` }); }
  await theme(page, "light");
}
async function sees(l: Locator) { await expect(l).toBeInViewport({ ratio: 0.95 }); }

for (const size of TWO)
  test(`everything a creator did counts and stays while the model is away, at ${size.width}`, async ({ page, browser }) => {
    test.setTimeout(240_000);
    await page.setViewportSize(size);
    const { base, away, back } = await draft(page), was = await view(page, base), ana = await reviewer(browser, size), [one, two] = await reasons(page, base);
    await page.goto(`${base}/b/1`);
    await press(page, "I’ll fix it").click();
    await expect(became(page)).toHaveText("You’ll fix it");
    await away();

    // the first answer: its point is settled at once, and no text, point or animation goes
    await page.goto(`${base}/b/${one.n}#${one.p.key}`);
    await press(page, "Write the reason").click();
    await card(page).locator("textarea").fill("Support reported it: nearly all.");
    await press(page, "Post the reason").click();
    await expect(became(page)).toHaveText("Reason added");
    await expect(card(page).locator("blockquote")).toContainText("It stands in the issue.");
    await expect(card(page)).not.toContainText("No reason given.");
    await settled(page, base);
    await page.reload();
    await expect(became(page)).toHaveText("Reason added");
    await shot(page, "state-failed", size);
    if (size.width > 1000) await expect(page.locator(".gd-state")).toContainText("This is the one from before.");
    const now = await view(page, base);
    expect(now.headline).toBe(was.headline);
    now.batches.forEach((b, i) => {
      const old = was.batches[i];
      expect([b.key, b.solution, b.scene, b.issue?.title, b.points!.map((p) => [p.key, p.kind])]).toEqual([old.key, old.solution, old.scene, old.issue?.title, old.points!.map((p) => [p.key, p.kind])]);
    });

    // the second reaches the server, and the page is left before it hears so
    await page.route("**/reasons/*", async (r) => { if (r.request().method() === "PUT") await r.fetch(); });
    await page.goto(`${base}/b/${two.n}#${two.p.key}`);
    await press(page, "Write the reason").click();
    await card(page).locator("textarea").fill("The parts list changed.");
    await press(page, "Post the reason").click();
    await expect.poll(async () => (await (await page.request.get(api(base, "/reasons"))).json()).length).toBe(2);
    await page.reload();
    await expect(became(page)).toHaveText("Reason added");
    await page.unroute("**/reasons/*");
    // a third is only written
    const left = (await reasons(page, base)).filter(({ p }) => p.state === "open");
    await page.goto(`${base}/b/${left[0].n}#${left[0].p.key}`);
    await press(page, "Write the reason").click();
    await card(page).locator("textarea").fill("Not sure yet");
    await page.goto(base);
    await share(page).click();
    await expect(asks(page).locator("p")).toHaveText(new RegExp(`^1 reason not sent\\. ?Still open: .*${left.length} reasons? missing\\. Reviewers won’t see any of it\\. Share anyway\\?$`));
    const [first, rest] = await asks(page).locator("p > *").evaluateAll((all) => all.map((e) => e.getBoundingClientRect().toJSON() as DOMRect));
    expect(rest.top).toBeGreaterThanOrEqual(first.bottom - 1);                                // what isn't sent has a line of its own
    await sees(asks(page).locator("p"));
    expect(await fits(page)).toEqual([]);
    await shot(page, "share-open-unsent", size);
    await seen(page);
    await asks(page).getByRole("button", { name: "Share anyway" }).click();
    await expect(page.locator(".sl-shared")).toBeVisible();

    // a reviewer reads both, with what was asked, and nothing of the points
    await ana.goto(`${base}/b/${one.n}`);
    await expect(quotes(ana).first()).toContainText("Support reported it: nearly all.");
    await expect(ana.locator(".sl-topic.open .sl-asked").first()).not.toBeEmpty();
    await expect(ana.getByRole("button", { name: "More for this answer" })).toHaveCount(0);
    await shot(ana, "answer-reviewer", size);
    expect((await ana.request.post(api(base, "/comments"), { data: { body: "Is this so?", anchor_kind: "review", anchor: {}, parent_id: null } })).ok()).toBe(true);

    // the creator changes it where it stands, and takes it back, and has it again
    await page.goto(`${base}/b/${one.n}?side=reviewers`);
    const i = await quotes(page).evaluateAll((all) => all.filter((q) => q.textContent!.includes("Written by")).findIndex((q) => q.textContent!.includes("nearly all")));
    await more(page, i).click();
    await sees(item(page, "Take it back"));
    await shot(page, "answer-menu", size);
    await item(page, "Change it").click();
    const box = page.locator(".sl-topic.open .sl-words textarea");
    await expect(box).toHaveValue("Support reported it: nearly all.");
    await shot(page, "answer-change", size);
    await box.fill("Support reported it.");
    await page.getByRole("button", { name: "Post the reason" }).click();
    await expect(quotes(page).filter({ hasText: "Support reported it." })).toHaveCount(1);
    await expect(quotes(page).filter({ hasText: "nearly all" })).toHaveCount(0);
    await expect(page.locator(".gd-state")).not.toContainText("Show it");                        // it is there already
    await more(page, i).click();
    await item(page, "Take it back").click();
    await expect(quotes(page).filter({ hasText: "Support reported it." })).toHaveCount(0);
    const state = async () => (await view(page, base)).batches.flatMap((b) => b.points!).find((p) => p.key === one.p.key)!.state;
    await expect.poll(state).toBe("open");                                                     // and it is asked again
    await page.locator(".undo-note").getByRole("button", { name: "Undo" }).click();
    await expect(quotes(page).filter({ hasText: "Support reported it." })).toHaveCount(1);
    await expect.poll(state).toBe("answered");
    await page.goto(`${base}/b/${one.n}#${one.p.key}`);                                        // the same from its point
    await card(page).getByRole("button", { name: "More for this answer" }).click();
    await item(page, "Take it back").click();
    await expect(press(page, "Write the reason")).toBeVisible();

    // sharing is taken back, and what was said is there when it is shared again
    await page.goto(base);
    await page.getByRole("button", { name: /^Review menu/ }).click();
    await item(page, "Stop sharing…").click();
    const stop = page.getByRole("dialog", { name: "Stop sharing" });
    await expect(stop).toContainText("Reviewers will read “Not shared yet”. Their comments stay, and are there again when you share it again.");
    await sees(stop.locator("p"));
    await shot(page, "stop-sharing", size);
    await stop.getByRole("button", { name: "Stop sharing" }).click();
    await expect(share(page)).toBeVisible();
    await shot(page, "stopped-creator", size);
    await ana.reload();
    await expect(ana.getByRole("heading", { name: "Not shared yet" })).toBeVisible();
    await shot(ana, "stopped-reviewer", size);
    await seen(page);
    await share(page).click();
    await asks(page).getByRole("button", { name: "Share anyway" }).click();
    await expect(page.locator(".sl-shared")).toBeVisible();
    await ana.reload();
    await expect(tabs(ana)).toBeVisible();
    expect((await (await ana.request.get(api(base, "/comments"))).json()).map((c: { body: string }) => c.body)).toContain("Is this so?");

    // the model is back: one press, and all is written
    await back();
    await settled(page, base);
    expect((await page.request.post(api(base, "/guided"))).ok()).toBe(true);
    await settled(page, base);
    expect(await guided(page, base)).toMatchObject({ state: "ready", kept: false, why: "" });
    await ana.close();
  });

test("where some of a new explanation could be written, its creator reads which batch keeps its old text", async ({ page }) => {
  test.setTimeout(240_000);
  for (const size of TWO) {
    await page.setViewportSize(size);
    const { base } = await draft(page), all = await reasons(page, base), one = all[0], other = all.find(({ n }) => n !== one.n)!;
    const answer = async ({ p }: typeof one, text: string) => expect((await page.request.put(api(base, `/reasons/${p.cl}`), { data: { text, ...(p.about === "trigger" ? {} : { point: p.key }) } })).ok()).toBe(true);
    await answer(other, "A write was refused with 400 retries.");                              // the service refuses what holds these words: that batch's text alone
    await answer(one, "Support reported it.");
    await settled(page, base);
    const g = await guided(page, base);
    expect(g.why).not.toMatch(/fake|400|HTTP|\bB\d/);
    await page.goto(base);
    await expect(tabs(page)).toBeVisible();
    await shot(page, "state-partly", size);
    if (size.width < 1000) { await page.locator(".gd-short").click(); await shot(page, "state-partly-whole", size); }
    await expect(page.locator(".gd-state")).toContainText(/keeps? the explanations? (it|they) had\.(?!\.)/);
  }
});

test("a comment and an answer whose page was left while they were sent are no drafts, and one that never arrived is", async ({ page }) => {
  await page.setViewportSize(TWO[0]);
  const { base } = await draft(page), box = page.locator(".sl-comments .composer textarea").first(), url = "**/api/reviews/*/comments";
  await page.goto(`${base}#comments`);
  let arrives = true;
  await page.route(url, async (r) => { if (r.request().method() !== "POST") return r.fallback(); if (arrives) await r.fetch(); });         // the page never hears of it
  const said = async () => (await (await page.request.get(api(base, "/comments"))).json()).length;
  await box.fill("Who resends it?");
  await page.keyboard.press("Control+Enter");
  await expect.poll(said).toBe(1);
  await page.reload();
  await expect(page.locator(".sl-comments .comment")).toContainText("Who resends it?");
  await expect(page.locator(".sl-comments")).not.toContainText("Not sent yet");
  await expect(box).toHaveValue("");
  arrives = false;
  await box.fill("And who counts?");
  await page.keyboard.press("Control+Enter");
  await expect(box).toHaveJSProperty("readOnly", true);
  await page.reload();
  await expect(page.locator(".sl-comments")).toContainText("Not sent yet");
  await page.waitForTimeout(2000);                                                             // also once the list was asked for again
  await expect(page.locator(".sl-comments")).toContainText("Not sent yet");
  expect(await said()).toBe(1);
});

test("the share dialog says what applies and nothing else, and moves nothing under the reader's hand", async ({ page }) => {
  const { base } = await draft(page);
  let points = 0, bare = 0, unsure = 0;
  await slides(page, (v) => v.batches.forEach((b, i) => {
    b.points &&= b.points.slice(0, i < points ? 1 : 0);
    if (i < bare) b.issue = b.solution = null; else for (const t of [b.issue, b.solution]) if (t) t.tag ||= "t";
    if (b.scene) b.scene.by = i < unsure ? "" : "demo"; else if (i < unsure) b.scene = { ...v.batches[0].scene!, by: "" };
  }));
  const says = async (name: string, text: string, now: [number, number, number]) => {
    [points, bare, unsure] = now;
    for (const size of TWO) {
      await page.setViewportSize(size);
      await page.goto(base);
      await seen(page);
      await share(page).click();
      await expect(asks(page).locator("p")).toHaveText(text);
      await sees(asks(page).locator("p"));
      expect(await fits(page)).toEqual([]);
      await shot(page, `share-${name}`, size);
      await page.goto("/");
    }
  };
  await says("points", "Still open: 1 to fix. Reviewers won’t see any of it. Share anyway?", [1, 0, 0]);
  await says("no-explanation", "2 batches have no explanation. Share anyway?", [0, 2, 0]);
  await says("all", "Still open: 1 to fix. Reviewers won’t see any of it. 1 batch has no explanation. Share anyway?", [1, 1, 2]);
  const quiet = page.locator(".sl-unsure"), told = "Reviewers will read “Not confirmed by the creator” at 3 animations.";
  for (const size of [TWO[1], TWO[0]])
    for (const at of ["", "?side=reviewers"]) {
      await page.setViewportSize(size);
      const places = [];
      for (const n of [0, 3]) {
        [points, bare, unsure] = [0, 0, n];
        await page.goto("/");
        await page.goto(base + at);
        await seen(page);
        await share(page).scrollIntoViewIfNeeded();
        if (n) { await expect(quiet).toHaveText(told); await sees(quiet); await shot(page, `line-animations${at && "-side"}`, size); } else await expect(quiet).toHaveText("");
        expect(await fits(page)).toEqual([]);
        places.push(await share(page).boundingBox());
      }
      expect(places[1]).toEqual(places[0]);                // the line moves nothing
    }
  await share(page).click();                               // animations alone are nothing to ask about
  await expect(page.locator(".sl-shared")).toBeVisible();
  await expect(quiet).toHaveCount(0);
});

test("on a phone a tap closes the whole sentence of the bar and does nothing else, wherever it falls", async ({ page, browser }) => {
  const { base, away } = await draft(page), [one] = await reasons(page, base);
  await away();
  expect((await page.request.put(api(base, `/reasons/${one.p.cl}`), { data: { text: "Support reported it.", ...(one.p.about === "trigger" ? {} : { point: one.p.key }) } })).ok()).toBe(true);
  await settled(page, base);
  const phone = await (await browser.newContext({ baseURL: SCENES, viewport: TWO[1], hasTouch: true, isMobile: true })).newPage();
  await login(phone);
  await phone.goto(base);
  const short = phone.locator(".gd-short"), whole = phone.locator(".gd-whole");
  await short.tap();
  await expect(whole).toBeVisible();
  await phone.locator(".sl-next").tap();
  await expect(whole).toHaveCount(0);
  await phone.waitForTimeout(400);
  expect(new URL(phone.url()).pathname).toBe(base);        // it went nowhere
  await short.tap();
  await whole.tap();
  await expect(whole).toHaveCount(0);
  await phone.locator(".sl-next").tap();                   // the next tap is one of its own
  await expect(phone).toHaveURL(new RegExp(`${base}/b/`));
  await phone.context().close();
});

test("what is posted to Swarm from a draft says that its link opens for others only once the review is shared", async ({ page }) => {
  const { base } = await draft(page), says = page.getByText("You haven’t shared this review. Its link opens for others only once you do."), post = page.getByRole("button", { name: "Post review to Swarm" });
  await page.route("**/swarm/summary", (r) => r.fulfill({ json: { text: "A review", swarm: 7, url: "http://127.0.0.1:8797/reviews/7", posted: false } }));
  await page.route(new RegExp(`${api(base)}$`), async (r) => {
    const res = await r.fetch(), j = await res.json();
    j.cls[0].swarm = { id: 7, state: "needsReview", url: "http://127.0.0.1:8797/reviews/7", votes: {} };
    await r.fulfill({ response: res, json: j });
  });
  await page.goto(`${base}?side=reviewers`);
  await post.click();
  await expect(says).toBeVisible();
  expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  await page.reload();
  await post.click();
  await expect(page.getByText("This will be posted to")).toBeVisible();
  await expect(says).toHaveCount(0);
});

const holds = (page: Page, inside: string) => expect.poll(() => page.evaluate((s) => { const at = document.activeElement; return !!at && at.matches(`:is(${s}) :not(:disabled)`); }, inside)).toBe(true);

test("the keyboard stays with a reason that is posted, taken back and brought back by keys", async ({ page }) => {
  test.setTimeout(120_000);
  await page.setViewportSize(TWO[0]);
  const { base, away } = await draft(page), [one] = await reasons(page, base), undo = page.locator(".undo-note").getByRole("button", { name: "Undo" }), slide = page.locator(".sl-slide:visible");
  await page.goto(`${base}/b/${one.n}#${one.p.key}`);
  await press(page, "Write the reason").press("Enter");
  await page.keyboard.type("Support reported it.");
  await page.keyboard.press("Control+Enter");
  await expect(became(page)).toHaveText("Reason added");
  await holds(page, ".sl-card");
  await settled(page, base);
  await page.waitForTimeout(2500);                         // the new explanation is offered by now
  await holds(page, ".sl-card");
  await card(page).getByRole("button", { name: "More for this answer" }).press("Enter");
  await item(page, "Take it back").press("Enter");
  await expect(press(page, "Write the reason")).toBeFocused();
  await undo.press("Enter");
  await expect(became(page)).toHaveText("Reason added");
  await holds(page, ".sl-card");

  // the same where the answer stands; no new explanation comes between
  await settled(page, base);
  await away();
  await page.goto(`${base}/b/${one.n}?side=reviewers`);
  await more(page).press("Enter");
  await item(page, "Change it").press("Enter");
  await page.keyboard.press("End");
  await page.keyboard.type(" Twice.");
  await page.keyboard.press("Control+Enter");
  await expect(quotes(page).filter({ hasText: "Twice." })).toHaveCount(1);
  await holds(page, ".sl-topic.open");
  await more(page).press("Enter");
  await item(page, "Take it back").press("Enter");
  await expect(quotes(page).filter({ hasText: "Twice." })).toHaveCount(0);
  await expect(slide).toBeFocused();
  await undo.press("Enter");
  await expect(quotes(page).filter({ hasText: "Twice." })).toHaveCount(1);
  await holds(page, ".sl-topic.open");

  // and with what is settled by one press
  await page.goto(`${base}/b/1`);
  await press(page, "I’ll fix it").press("Enter");
  await expect(press(page, "Undo")).toBeFocused();
  await page.waitForTimeout(500);                          // a press that comes at once was meant for the button before
  await page.keyboard.press("Enter");
  await expect(press(page, "I’ll fix it")).toBeFocused();
});

test("an answer that is being taken back says so where it stands, and moves nothing", async ({ page }) => {
  test.setTimeout(120_000);
  const { base } = await draft(page), [one] = await reasons(page, base), url = "**/reasons/*", text = "Support reported it.";
  // the description says something of the same changelist, and of the same kind
  await page.route("**/slides*", async (r) => {
    const res = await r.fetch(), v = res.ok() ? (await res.json()) as SlidesView : null, issue = v?.batches.find((b) => b.n === one.n)?.issue;
    issue?.quotes.unshift({ text: "It says so there.", by: "", cl: one.p.cl!, kind: one.p.about || "trigger", about: "", question: "" });
    await (v ? r.fulfill({ response: res, json: v }) : r.fulfill({ response: res }));
  });
  const give = async () => { expect((await page.request.put(api(base, `/reasons/${one.p.cl}`), { data: { text, ...(one.p.about === "trigger" ? {} : { point: one.p.key }) } })).ok()).toBe(true); await settled(page, base); };
  for (const size of TWO) {
    await page.setViewportSize(size);
    for (const at of [`#${one.p.key}`, "?side=reviewers"]) {
      await give();
      await page.goto(`${base}/b/${one.n}${at}`);
      const mine = page.locator(".sl-card blockquote, .sl-topic.open blockquote").filter({ hasText: text });
      await expect(mine).toBeVisible();
      const was = await mine.boundingBox();
      let on = () => { /* set below */ };
      const held = new Promise<void>((r) => { on = r; });
      await page.route(url, async (r) => { if (r.request().method() === "DELETE") await held; await r.fallback(); });
      await page.getByRole("button", { name: "More for this answer" }).first().click();
      await item(page, "Take it back").click();
      await expect(mine).toContainText("Taking it back…");
      if (at.startsWith("?")) await expect(page.locator(".sl-topic.open blockquote").filter({ hasText: "It says so there." })).toContainText("From the description of CL");
      expect(await mine.boundingBox()).toEqual(was);
      await shot(page, `taking-back${at.startsWith("?") ? "-side" : ""}`, size);
      on();
      await expect(mine).toHaveCount(0);
      if (at.startsWith("?")) await expect(page.locator(".sl-slide:visible")).toBeFocused();
      await page.unroute(url);
    }
  }
});

for (const size of TWO)
  test(`a reviewer whose page is open reads that it isn't shared any more, and loses no word, at ${size.width}`, async ({ page, browser }) => {
    test.setTimeout(120_000);
    const { base } = await draft(page), ana = await reviewer(browser, size), closed = ana.getByRole("heading", { name: "Not shared yet" });
    const sharing = async (on: boolean) => expect((await page.request[on ? "post" : "delete"](api(base, "/share"))).ok()).toBe(true);
    const returns = () => ana.evaluate(() => { window.dispatchEvent(new Event("focus")); });
    await sharing(true);
    for (const at of ["/b/1", "/explore", "/changes"]) {
      await ana.goto(base + at);
      await expect(ana.locator("main")).toBeVisible();
      await ana.waitForLoadState("networkidle");
      await expect(closed).toHaveCount(0);
      await sharing(false);
      await returns();
      await expect(closed, at).toBeVisible();
      if (at === "/b/1") await shot(ana, "stopped-reviewer-open-page", size);
      await sharing(true);
      await returns();
      await expect(closed, at).toHaveCount(0);
    }
    // what they send is refused, and is there again
    const box = ana.locator(".sl-comments .composer textarea").first();
    await ana.goto(`${base}#comments`);
    await box.fill("Who resends it?");
    await sharing(false);
    await ana.keyboard.press("Control+Enter");
    await expect(closed).toBeVisible();
    await sharing(true);
    await returns();
    await expect(box).toHaveValue("Who resends it?");
    await expect(ana.locator("main")).not.toContainText("Not shared yet");
    await box.press("Control+Enter");
    await expect(ana.locator(".sl-comments .comment")).toContainText("Who resends it?");

    // the stream of a run that goes on ends
    const told = await (await ana.request.get(api(base))).json(), url = new RegExp(`${api(base)}$`);
    let opened = false;
    await ana.route(url, (r) => (opened ? r.fallback() : r.fulfill({ json: { ...told, review: { ...told.review, status: "running" } } })));
    await ana.route("**/events", async (r) => { opened = true; await sharing(false); await r.fallback(); });
    await ana.goto(base);
    await expect(closed).toBeVisible();
    await ana.context().close();
  });
