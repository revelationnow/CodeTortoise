/** The creator has the issue or the solution of a batch written again, and what of it a reviewer gets (spec 2026-12-27-issue-then-solution §5). The strong
 * model is a fake one, which gives a text its creator's wish for a title, and refuses it when the wish says "untrue" (backend/tests/scripted_llm.py). */
import { type Browser, expect, type Page } from "@playwright/test";
import type { Point, SlidesView } from "../src/slides/types";
import { login, SCENES, seen } from "./helpers";
import { fits, moment, next, play, slides, tabs, test, theme } from "./slides.helpers";

test.use({ baseURL: SCENES, viewport: { width: 1280, height: 720 } });
const FOUR = [{ width: 1280, height: 720 }, { width: 1440, height: 900 }, { width: 390, height: 844 }, { width: 390, height: 760 }];
declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.TEXT_SHOTS;                      // a folder for a picture of every state
const ISSUE = "Every write looked like a success", SOLUTION = "Long writes are refused and counted";
const WRITING = "Writing it again. You can go on meanwhile.", READY = "A new text is ready.", KEEP = `${READY} Reviewers keep this one until you press Show it.`;
const UNTRUE = "The code shown says otherwise, so this text stays.", SPENT = "This review has used its AI calls for changing animations and texts.";

const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
async function draft(page: Page, share = false): Promise<string> {
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "" } }), base = `/r/${(await res.json()).id}`;
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true, scenes: "ready" });
  if (share) expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  return base;
}
async function reviewer(browser: Browser, user = "ana"): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: SCENES, viewport: { width: 1280, height: 720 } })).newPage();
  await login(page, user);
  return page;
}
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
/** The open card, its title, the creator's line in it and its buttons. */
const card = (page: Page) => page.locator(".sl-topic.open"), title = (page: Page) => card(page).locator("> button b"), line = (page: Page) => card(page).locator(".sl-anew p[role=status]");
const button = (page: Page, name: string) => card(page).getByRole("button", { name, exact: true }), dots = (page: Page) => button(page, "More for this text");
const more = async (page: Page, name: string) => { await dots(page).click(); await card(page).getByRole("menuitem", { name, exact: true }).click(); };
async function again(page: Page, words: string) {
  await more(page, "Write it again…");
  await card(page).getByRole("textbox").fill(words);
  await button(page, "Write it again").click();
}
const onIssue = async (page: Page, base: string, side = "?side=reviewers") => { await page.goto(`${base}/b/1${side}`); await expect(title(page)).toHaveText(/./); await seen(page); };
const onPhone = (page: Page, part: string) => page.locator(".sl-parts button").filter({ hasText: part }).click();
/** What has the keys: "slide", or the control by its name. */
const holds = (page: Page) => page.evaluate(() => { const el = document.activeElement!; return el.matches(".sl-slide") ? "slide" : el.getAttribute("aria-label") || el.textContent!.slice(0, 40) || el.tagName; });
const back = (page: Page) => page.evaluate(() => { window.dispatchEvent(new Event("focus")); });

test("a text is written again as its creator asks, comes when they want it, and can be taken back", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser), asked: string[] = [];
  await onIssue(ana, base, "");
  await expect(dots(ana)).toHaveCount(0);
  await button(ana, "Comment").click();
  await ana.keyboard.type("Half a comment");
  ana.on("request", (r) => asked.push(new URL(r.url()).pathname));
  await onIssue(page, base);
  await expect(card(page).locator(".sl-anew")).toHaveCount(0);
  await expect(page.locator(".sl-others", { has: page.getByRole("button", { name: "More for this text" }) })).toHaveCount(1);
  await more(page, "Write it again…");
  await expect(card(page).getByText("What is wrong with this text?")).toBeVisible();
  await expect(button(page, "Write it again")).toBeDisabled();
  await expect(card(page).getByRole("textbox")).toBeFocused();
  const long = `${"Say it. ".repeat(38)}Say no more.`;      // 316 characters
  await card(page).getByRole("textbox").fill(long);        // nothing is cut without a word
  await expect(card(page).getByRole("textbox")).toHaveValue(long);
  await expect(button(page, "Write it again")).toBeDisabled();
  await expect(card(page).locator(".sl-words small")).toHaveText("Too long to send. Take out 16 characters.");
  await card(page).getByRole("textbox").fill(long.slice(16));
  await expect(button(page, "Write it again")).toBeEnabled();
  await expect(card(page).locator(".sl-words small")).toHaveText("One sentence. This text stays until you show the new one.");
  await card(page).getByRole("textbox").fill("");
  await page.keyboard.type("Say it slowly");
  await button(page, "Write it again").click();
  await expect(line(page)).toHaveText(WRITING);
  await dots(page).click();                                // a correction by hand needs no model
  await expect(card(page).getByRole("menuitem")).toHaveText(["Edit the text…"]);
  await page.keyboard.press("Escape");
  await expect(line(page)).toHaveText(KEEP, { timeout: 30_000 });
  await expect(title(page)).toHaveText(ISSUE);
  await page.reload();                                     // it waits on the server
  await expect(line(page)).toHaveText(KEEP);
  await back(ana);
  await ana.waitForTimeout(500);
  await expect(title(ana)).toHaveText(ISSUE);
  await expect(ana.locator(".gd-state.offer")).toHaveCount(0);
  await seen(page);
  await button(page, "Show it").click();
  await expect(title(page)).toHaveText("Say it slowly");
  await expect(card(page).locator(".sl-anew")).toHaveCount(0);
  await expect.poll(() => holds(page)).toBe("slide");

  await back(ana);                                         // who reads and writes there, and is moved by nothing
  await expect(ana.locator(".gd-state.offer > span")).toHaveText("The explanation of Long writes refused has changed.");
  await expect(title(ana)).toHaveText(ISSUE);
  await expect(ana.locator(".gd-state.offer button")).toHaveText("Explanation Update");
  await ana.locator(".gd-state.offer button").click();
  await expect(title(ana)).toHaveText("Say it slowly");
  await expect(card(ana).getByRole("textbox")).toHaveValue("Half a comment");
  await card(ana).locator(".gd-box").getByRole("button", { name: "Comment", exact: true }).click();
  await expect(card(ana).locator(".gd-said")).toContainText("Half a comment");
  await expect(ana).toHaveURL(/\/b\/1$/);
  expect(asked.filter((p) => /scenes|texts/.test(p))).toEqual([]);

  await more(page, "Undo");
  await expect(title(page)).toHaveText(ISSUE);
  await onIssue(ana, base, "");
  await expect(title(ana)).toHaveText(ISSUE);
  await expect(card(ana).locator(".gd-said")).toContainText("Half a comment");               // which stays with the text it is on
  const { batches: [{ issue }] } = await view(ana, base);
  for (const [how, to, data] of [["get", "/scenes", undefined], ["put", "/texts/B1/issue", { do: "undo", tag: issue!.tag }], ["post", "/texts/B1/issue/rewrite", { wish: "Shorter.", tag: issue!.tag }]] as const)
    expect((await ana.request[how](api(base, to), data && { data })).status(), to).toBe(403);
});

test("what brings nothing says why, and the wish stands in the box again", async ({ page }) => {
  const base = await draft(page);
  await onIssue(page, base);
  await again(page, "Say something untrue");
  await expect(line(page)).toHaveText(UNTRUE, { timeout: 30_000 });
  await expect(title(page)).toHaveText(ISSUE);
  await more(page, "Write it again…");
  await expect(card(page).getByRole("textbox")).toHaveValue("Say something untrue");
  await card(page).getByRole("textbox").fill("Say it in short");
  await button(page, "Write it again").click();
  await expect(line(page)).toHaveText(READY, { timeout: 30_000 });                         // nobody else has this review
  const set = { left: 1, writes: true };
  await page.route(/\/scenes$/, async (r) => { const res = await r.fetch(); await r.fulfill({ response: res, json: { ...await res.json(), ...set } }); });
  await page.reload();
  await dots(page).click();
  await expect(card(page).getByRole("menuitem", { name: "Write it again…" })).toBeDisabled();
  await expect(card(page).locator(".sl-off")).toHaveText(SPENT);
  await expect(card(page).locator(".sl-off")).toBeInViewport({ ratio: 1 });
  if (SHOTS) for (const size of [FOUR[2], FOUR[0]]) { await page.setViewportSize(size); await page.screenshot({ path: `${SHOTS}/${size.width}-spent-light.png` }); }
  Object.assign(set, { left: 20, writes: false });
  await page.reload();
  await expect(line(page)).toHaveText(READY);
  await dots(page).click();
  await expect(card(page).getByRole("menuitem")).toHaveText(["Edit the text…"]);
});

/** Where Play, Back and Next stand; null: not there. */
const places = (page: Page) => page.evaluate(() => Object.fromEntries([".sl-play", ".sl-back", ".sl-next"].map((s) => {
  const b = document.querySelector(s)?.getBoundingClientRect();
  return [s, b && b.width ? [b.x, b.y, b.width, b.height].map((n) => Math.round(n * 100) / 100).join() : null];
})));

for (const size of FOUR)
  for (const which of ["issue", "solution"] as const)
    test(`nothing moves Play, Back or Next and nothing scrolls, whatever is done with the ${which}, at ${size.width}x${size.height}`, async ({ page }) => {
      await page.setViewportSize(size);
      const base = await draft(page, true), shots = !!SHOTS && (size.width === 1280 || size.height === 844), was = which === "issue" ? ISSUE : SOLUTION;
      await onIssue(page, base);
      if (which === "solution") await next(page).click();
      await expect(title(page)).toHaveText(was);
      await expect(dots(page)).toBeVisible();
      const first = await places(page), acts = await button(page, "Comment").boundingBox();
      const look = async (name: string, row = true) => {
        await page.mouse.move(2, 2);
        expect(await places(page), name).toEqual(first);
        expect(await fits(page), name).toEqual([]);
        expect(await page.locator(".sl-left").evaluate((e) => e.scrollHeight - e.clientHeight), `${name}: scrolls`).toBeLessThanOrEqual(0);
        if (row) expect(await button(page, "Comment").boundingBox(), `${name}: the row of buttons`).toEqual(acts);
        if (shots) for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${size.width}-${which}-${name}-${t}.png` }); }
        await theme(page, "light");
      };
      const whole = async (name: string) => {                                                // the card is narrow, and cuts what sticks out
        const [menu, room] = [(await card(page).getByRole("menu").boundingBox())!, (await page.locator(".sl-left").boundingBox())!];
        expect([menu.x >= room.x, menu.y >= room.y, menu.x + menu.width <= room.x + room.width + 1], `${name}: seen whole`).toEqual([true, true, true]);
      };
      await look("before");
      await dots(page).click(); await look("menu"); await whole("menu"); await page.keyboard.press("Escape");
      await more(page, "Write it again…"); await look("box", false);
      await card(page).getByRole("textbox").fill("Say it slowly, and that the caller is the one who loses what was handed over, which this text leaves open"); await look("written", false);
      await button(page, "Write it again").click(); await expect(line(page)).toHaveText(WRITING); await look("writing");
      const room = await card(page).boundingBox();
      await expect(line(page)).toHaveText(KEEP, { timeout: 30_000 }); await look("ready");
      expect(await card(page).boundingBox()).toEqual(room);
      await more(page, "Write it again…"); await look("box-again", false); await button(page, "Cancel").click();
      await seen(page); await button(page, "Show it").click(); await expect(title(page)).toHaveText(/^Say it slowly/);
      Object.assign(acts!, await button(page, "Comment").boundingBox());                     // the title is another
      await look("shown");
      await dots(page).click(); await look("menu-undo"); await whole("menu-undo"); await page.keyboard.press("Escape");
      await again(page, "Say something untrue"); await expect(line(page)).toHaveText(UNTRUE, { timeout: 30_000 }); await look("failed");
      await more(page, "Undo"); await expect(title(page)).toHaveText(was);
    });

test("a text that is ready elsewhere is told, and one press leads to it", async ({ page }) => {
  const base = await draft(page), offer = page.locator(".gd-state.offer");
  await onIssue(page, base);
  await again(page, "Say it slowly");
  await expect(line(page)).toHaveText(WRITING);
  await tabs(page).getByRole("link", { name: /Engine/ }).click();
  await expect(offer.locator("> span")).toHaveText("Your new issue text for Long writes refused is ready.", { timeout: 30_000 });
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/1280-elsewhere-light.png` });
  await expect(offer.getByRole("link")).toHaveText("New text Go to it");
  await offer.getByRole("link").click();
  await expect(line(page)).toHaveText(READY);
  await expect(offer).toHaveCount(0);
  await expect.poll(() => holds(page)).toBe("slide");
  await next(page).click();                                // the other text of the same batch is elsewhere too
  await expect(offer.locator("> span")).toHaveText("Your new issue text for Long writes refused is ready.");
  await page.goto(`${base}/b/1?side=points`);
  await offer.getByRole("link").click();
  await expect(line(page)).toHaveText(READY);

  await page.setViewportSize(FOUR[2]);
  await onPhone(page, "Code");
  const part = page.locator(".sl-parts button").first();
  await expect(part.locator(".sl-news")).toBeVisible();
  await expect(part).toHaveAccessibleName("Explanation, a new one is ready");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/390-out-of-sight-light.png` });
  await next(page).click();
  await onPhone(page, "Code");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/390-elsewhere-light.png` });
  await offer.getByRole("link").click();
  await expect(button(page, "Show it")).toBeInViewport();
});

test("the keys go back to where they came from, and a second press after Show it changes nothing", async ({ page }) => {
  const base = await draft(page);
  await onIssue(page, base);
  await more(page, "Write it again…");
  await button(page, "Cancel").click();
  await expect.poll(() => holds(page)).toBe("slide");
  await dots(page).press("Enter");
  await card(page).getByRole("menuitem", { name: "Write it again…" }).press("Enter");
  await button(page, "Cancel").press("Enter");
  await expect.poll(() => holds(page)).toBe("More for this text");
  for (const [key, mouse] of [["Enter", false], ["Space", false], ["Enter", true]] as const) {
    const words = `Say it with ${key} ${mouse}`;
    await again(page, words);
    await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
    await seen(page);
    if (mouse) await button(page, "Show it").click(); else await button(page, "Show it").press(key);
    await expect(title(page)).toHaveText(words);
    await expect.poll(() => holds(page)).toBe("slide");
    await page.keyboard.press(key);
    await page.waitForTimeout(300);
    await expect(title(page)).toHaveText(words);
    await more(page, "Undo");
    await expect(title(page)).toHaveText(ISSUE);
  }
});

test("nobody acts on a text that isn't on their screen", async ({ page, context }) => {
  const base = await draft(page), other = await context.newPage();
  await page.route("**/events?follow=true", (r) => r.abort());                            // or it would be told of the other window at once
  await onIssue(page, base);
  await again(page, "Say it first");
  await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
  await onIssue(other, base);
  await seen(other); await button(other, "Show it").click();
  await expect(title(other)).toHaveText("Say it first");
  await again(other, "Say it second");
  await expect(line(other)).toHaveText(READY, { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();  // the first one was offered here
  await expect(line(page)).toHaveText("This text has changed meanwhile. Look at it again.");
  await expect(title(page)).toHaveText(ISSUE);
  expect((await view(page, base)).batches[0].issue!.title).toBe("Say it first");
  await page.reload();
  await expect(title(page)).toHaveText("Say it first");
  await expect(line(page)).toHaveText(READY);
});

test("a new explanation keeps the text, and until it is opened no Show it stands on the card", async ({ page }) => {
  const base = await draft(page, true), { batches: [, { points }] } = await view(page, base), reason = points!.find((p) => p.cl)!;
  await onIssue(page, base);
  await again(page, "Say it anew");
  await expect(line(page)).toHaveText(KEEP, { timeout: 30_000 });
  const given = await page.request.put(api(base, `/reasons/${reason.cl}`), { data: { point: reason.key, about: reason.about, text: "A customer lost data." } });      // for another batch
  expect(given.ok()).toBe(true);
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", scenes: "ready" });
  await back(page);
  await expect(page.locator(".gd-state.offer > span")).toHaveText("A new explanation is ready.");
  await expect(line(page)).toHaveText(`${READY} It is in the new explanation.`);
  await expect(page.getByRole("button", { name: "Show it" })).toHaveCount(1);
  await page.locator(".gd-state.offer button").click();
  await onIssue(page, base);
  await expect(line(page)).toHaveText(KEEP);
});

test("a wish that isn't sent is told wherever drafts are", async ({ page }) => {
  const base = await draft(page);
  await onIssue(page, base);
  await more(page, "Write it again…");
  await page.keyboard.type("Half a wish");
  await page.goto(`${base}?side=points#comments`);
  await expect(page.locator(".sl-comments a", { hasText: "Half a wish" })).toContainText("The issue, Long writes refused");
  await page.locator(".sl-comments a", { hasText: "Half a wish" }).click();
  await expect(card(page).getByRole("textbox")).toHaveValue("Half a wish");
  await expect(card(page).getByRole("textbox")).toBeFocused();
  await page.route(/\/scenes$/, async (r) => { const res = await r.fetch(); await r.fulfill({ response: res, json: { ...await res.json(), left: 1 } }); });
  await page.reload();                                     // it can't be sent now, and it isn't lost
  await expect(line(page).locator(".unsent")).toHaveAttribute("title", "1 wish not sent");
  await expect(line(page)).toContainText(SPENT);
});

test("the text is held, and the animation goes on as it was", async ({ page }) => {
  const base = await draft(page);
  await onIssue(page, base);
  const { batches: [{ scene }] } = await view(page, base);
  await moment(page, 2).click();
  await again(page, "Say it anew");
  await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(title(page)).toHaveText("Say it anew");
  await expect(moment(page, 2)).toHaveAttribute("aria-current", "step");                   // the picture stands where it stood
  await expect(play(page)).toBeVisible();
  expect((await view(page, base)).batches[0].scene).toEqual(scene);
});

test("a new reason ends it, and what the creator had asked for is in the box again", async ({ page }) => {
  const base = await draft(page), { batches: [{ changelists }] } = await view(page, base);
  await onIssue(page, base);
  await again(page, "Say it anew");
  await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
  expect((await page.request.put(api(base, `/reasons/${changelists[0].cl}`), { data: { text: "A customer lost data." } })).ok()).toBe(true);
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", scenes: "ready" });
  await onIssue(page, base);
  await expect(line(page)).toHaveText("You gave a reason, so this batch was explained anew, and the new text you asked for is gone.");
  await more(page, "Write it again…");
  await expect(card(page).getByRole("textbox")).toHaveValue("Say it anew");
});

const names = (page: Page) => card(page).locator(".sl-names");
test("who said that it looks good to them before the text was another is told, to its creator alone", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser), max = await reviewer(browser, "max");
  await ana.goto(`${base}/b/1#solution`);
  await button(ana, "Looks good").click();
  await expect(names(ana)).toHaveText("Looks good to you");
  await onIssue(page, base);
  await next(page).click();
  await expect(names(page)).toHaveText("Looks good to ana");
  await again(page, "Say it anew");
  await expect(line(page)).toHaveText(KEEP, { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(names(page)).toHaveText("Before this text, it looked good to ana");
  await max.goto(`${base}/b/1#solution`);
  await expect(title(max)).toHaveText("Say it anew");
  await button(max, "Looks good").click();
  await back(page);
  await expect(names(page)).toHaveText("1 of 2 before this text. Looks good to max, ana");
  await names(page).getByRole("button").click();
  await expect(names(page).getByRole("note")).toHaveText("Looks good to max\nBefore this text: ana", { useInnerText: true });
  await page.keyboard.press("Escape");
  await ana.reload();
  await expect(title(ana)).toHaveText("Say it anew");
  await expect(names(ana)).toHaveText("Looks good to you, max");
  expect(await (await ana.request.get(api(base, "/slides"))).text()).not.toMatch(/"before":\[/);
  await seen(ana); await button(ana, "Undo").click(); await expect(button(ana, "Looks good")).toBeEnabled();
  await seen(ana); await button(ana, "Looks good").click();
  await expect(names(ana)).toHaveText("Looks good to you, max");
  await back(page);
  await expect(names(page)).toHaveText("Looks good to ana, max");
});

test("after Looks good and its Undo by mouse or touch Space plays, and what was pressed stands", async ({ page, browser }) => {
  const base = await draft(page, true), context = await browser.newContext({ baseURL: SCENES, viewport: { width: 1280, height: 720 }, hasTouch: true }), ana = await context.newPage();
  await login(ana, "ana");
  for (const how of ["mouse", "double click", "touch"])
    for (const [first, then] of [["Looks good", "Undo"], ["Undo", "Looks good"]]) {
      await ana.goto(`${base}/b/1`);
      await next(ana).click();
      await expect(play(ana)).toHaveText("Play");
      await expect(button(ana, first)).toBeEnabled();
      await seen(ana);
      if (how === "touch") await button(ana, first).tap();
      else {
        const b = (await button(ana, first).boundingBox())!, at = [b.x + b.width / 2, b.y + b.height / 2] as const;
        await ana.mouse.click(...at);
        if (how === "double click") { await ana.waitForTimeout(150); await ana.mouse.click(...at, { clickCount: 2 }); }
      }
      await expect(button(ana, then)).toBeEnabled();
      await expect.poll(() => holds(ana), `${how} on ${first}`).toBe("slide");
      await ana.waitForTimeout(how === "mouse" ? 1200 : 0);
      await ana.keyboard.press("Space");
      await expect(play(ana), `${how} on ${first}`).toHaveText("Pause");
      await ana.waitForTimeout(300);
      await expect(button(ana, then)).toBeVisible();
    }
  await context.close();
});

test("an open page knows at once who approved the text that stands", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser), max = await reviewer(browser, "max"), anew = async (who: Page) => {
    await seen(who); await button(who, "Undo").click(); await expect(button(who, "Looks good")).toBeEnabled();
    await seen(who); await button(who, "Looks good").click(); await expect(button(who, "Undo")).toBeEnabled();
  };
  for (const who of [ana, max]) { await who.goto(`${base}/b/1#solution`); await button(who, "Looks good").click(); await expect(button(who, "Undo")).toBeEnabled(); }
  await onIssue(page, base);
  await next(page).click();
  await again(page, "Say it anew");
  await expect(line(page)).toHaveText(KEEP, { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(names(page)).toHaveText("Before this text, it looked good to ana, max");
  await anew(max);
  await back(page);
  await expect(names(page)).toHaveText("1 of 2 before this text. Looks good to max, ana");
  await anew(ana);                                         // the same names as before: the slides say nothing new
  await back(page);
  await expect(names(page)).toHaveText("Looks good to ana, max");
});

/** At a point: what reviewers read of it, planted, since the second look of the fake model finds nothing. The first two points quote the solution. */
const LAST = "The caller hears that all went well.", UNTOLD = "Reviewers aren’t told of this.", WAY = "Ask for a sentence that is true and leaves the problem out.";
async function atPoint(page: Page, base: string, more: Partial<Point> = {}) {
  await slides(page, (v) => {
    const b = v.batches[0], text = b.solution!.title;
    b.points?.slice(0, 2).forEach((p, i) => Object.assign(p, { lines: p.lines.slice(0, 1), reads: [{ of: "solution", text }, ...(i ? [] : [{ of: "animation" as const, text: LAST }])], ...(i ? {} : more) }));
  });
  await page.goto(`${base}/b/1?side=points`);
  const point = page.locator(".sl-card");
  await expect(point.locator(".sl-reads").first()).toBeVisible();
  return { point, lines: point.locator(".sl-reads"), press: (name: string) => point.getByRole("button", { name, exact: true }) };
}
const looksAt = (page: Page, size: { width: number }) => async (name: string) => {
  expect(await fits(page), name).toEqual([]);
  if (SHOTS) for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/point-${size.width}-${name}-${t}.png` }); }
  await theme(page, "light");
};

for (const size of [FOUR[1], FOUR[2]]) {
  test(`at a point its creator sees what reviewers read of it, and has it written again there, at ${size.width}`, async ({ page, browser }) => {
    await page.setViewportSize(size);
    const base = await draft(page, true), ana = await reviewer(browser), look = looksAt(page, size), { point, lines, press } = await atPoint(page, base);
    await expect(lines.first()).toContainText(`${UNTOLD} They read: “${SOLUTION}”`);
    await expect(lines.nth(1)).toHaveText(`The animation they see ends with: “${LAST}” Go to it`);
    await expect(press("Write it again…")).toHaveCount(1);
    await look("reads");
    const high = (await point.boundingBox())!.height, question = await point.locator(".sl-ask1").innerText();
    await press("Write it again…").click();
    await expect(point.getByRole("textbox")).toBeFocused();
    await expect(point.getByText("What should the solution say instead?")).toBeVisible();
    await expect(point.locator(".sl-words small")).toHaveText("Reviewers aren’t told of this point. They keep their text until you show the new one.");
    await expect(point.locator(".sl-ask1")).toHaveText(`${UNTOLD} They read: “${SOLUTION}”`);         // in the place of what the point asks
    await expect(point.locator(".sl-ask1 .sl-reads")).toBeInViewport({ ratio: 1 });
    await expect(lines).toHaveCount(1);
    await expect(point.locator(".sl-cardin")).toContainText(question);
    expect((await point.boundingBox())!.height).toBe(high);
    await look("box");
    await press("Cancel").click();
    await expect(press("I’ll fix it")).toBeVisible();
    await press("Write it again…").click();
    await point.getByRole("textbox").fill("Say less");
    await press("Write it again").click();
    await expect(lines.first()).toContainText(READY, { timeout: 30_000 });
    await look("ready");
    await expect(press("Show it")).toHaveCount(0);         // nobody puts a text in place that they haven't read
    await expect(lines.first()).toContainText(`“${SOLUTION}”`);
    await lines.first().getByRole("link", { name: "Go to it" }).click();
    await expect(page).toHaveURL(/\/b\/1(\?side=reviewers)?#solution$/);
    await expect(title(page)).toHaveText(SOLUTION);
    await seen(page); await button(page, "Show it").click();
    await expect(title(page)).toHaveText("Say less");
    await expect(dots(page)).toBeVisible();                // where the way back is
    await page.goto(`${base}/b/1?side=points`);
    await expect(lines.first()).toContainText("They read: “Say less”");
    await press("Fine as it is").click();                  // then nothing of it is held against the text
    await expect(lines).toHaveCount(0);
    await seen(page); await press("Undo").click();
    await expect(lines).toHaveCount(2);
    await lines.nth(1).getByRole("link", { name: "Go to it" }).click();
    await expect(page).toHaveURL(/\/b\/1(\?side=reviewers)?#solution$/);
    await expect(page.locator(".sl-bar").first()).toBeVisible();                             // on a phone too, which shows one part
    await ana.goto(`${base}/b/1`);
    await expect(ana.locator(".sl-topic.open")).toBeVisible();
    await expect(ana.locator("body")).not.toContainText("They read");
  });

  test(`a wish that is refused at a point says why and what works, there alone, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await draft(page, true), look = looksAt(page, size), { point, lines, press } = await atPoint(page, base);
    await press("Write it again…").click();
    await point.getByRole("textbox").fill("Say something untrue");
    await press("Write it again").click();
    await expect(lines.first().getByRole("status")).toHaveText(`${UNTRUE} ${WAY}`, { timeout: 30_000 });
    await look("refused");
    await page.reload();
    await expect(lines.first().getByRole("status")).toHaveText(`${UNTRUE} ${WAY}`);
    const next = page.locator(".sl-items button").nth(1);
    await next.click();
    await expect(lines).toHaveCount(1);                    // the second point, which quotes the same text
    await expect(lines).toContainText(`“${SOLUTION}”`);
    await expect(press("Write it again…")).toBeVisible();
    await expect(lines.getByRole("status")).toHaveCount(0);
    await press("Write it again…").click();
    await expect(point.getByRole("textbox")).toHaveValue("");                               // nor is the wish of the other
    await press("Cancel").click();
    await page.locator(".sl-items button").first().click();
    await expect(lines).toHaveCount(2);
    await press("Write it again…").click();
    await expect(point.getByRole("textbox")).toHaveValue("Say something untrue");
  });

  test(`at a point that reviewers are asked about nothing says that they aren't told, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await draft(page, true), look = looksAt(page, size), { point, lines, press } = await atPoint(page, base);
    await press("More for this point").click();
    await point.getByRole("menuitem", { name: "Ask the reviewers" }).click();
    await point.getByRole("textbox").fill("Is that right?");
    await press("Ask the reviewers").click();
    await expect(lines.first()).toContainText(`Reviewers read: “${SOLUTION}”`);
    await expect(lines.nth(1)).toContainText(`The animation reviewers see ends with: “${LAST}”`);
    await expect(point).not.toContainText(UNTOLD);
    await look("asked");
    await seen(page); await press("Undo").click();
    await expect(press("I’ll fix it")).toBeVisible();
    await expect(lines.first()).toContainText(`Reviewers read: “${SOLUTION}”`);            // the comment stays
  });
}

test("on a phone the line stands in sight, in a card that is no higher for it", async ({ page }) => {
  await page.setViewportSize(FOUR[2]);
  const words = (n: number) => "The driver hands each byte of a long write to the port and counts what is left of it, ".repeat(4).slice(0, n - 1).trimEnd() + ".";
  const base = await draft(page, true), { point, lines, press } = await atPoint(page, base, { what: words(140), hit: words(180), ask: "Should a long write wait for room, or tell its caller at once?" });
  const inSight = await lines.first().evaluate((e) => { const body = e.closest(".sl-cardin")!.getBoundingClientRect(), r = e.getBoundingClientRect(); return r.top >= body.top && r.bottom <= body.bottom - 20; });
  expect(inSight).toBe(true);
  const where = async () => [(await point.boundingBox())!.height, (await press("I’ll fix it").boundingBox())!.y], now = await where();
  await looksAt(page, FOUR[2])("long");
  await point.locator(".sl-reads").evaluateAll((all) => { all.forEach((e) => { (e as HTMLElement).style.display = "none"; }); });
  expect(await where()).toEqual(now);
});
test("on a phone the box leaves in sight what it is about, however long that is", async ({ page }) => {
  await page.setViewportSize(FOUR[2]);
  const base = await draft(page, true), text = "The driver hands each byte of a long write to the port and counts what is left of it, ".repeat(3).slice(0, 219).trimEnd() + ".";
  const { point, press } = await atPoint(page, base, { what: text, hit: text, reads: [{ of: "solution", text }] }), high = (await point.boundingBox())!.height;
  await press("Write it again…").click();
  await expect(point.locator(".quoted")).toBeInViewport({ ratio: 1 });
  expect(await point.locator(".quoted").evaluate((e) => e.clientHeight)).toBeGreaterThan(80);
  const card = (await point.boundingBox())!, end = (await press("Cancel").boundingBox())!;
  expect([card.height, end.y + end.height < card.y + card.height]).toEqual([high, true]);
  await looksAt(page, FOUR[2])("long-box");
});

const LONG = ["maximiliana.featherstonehaugh", "bartholomew.vandenberghe-smythe", "konstantina.papadopoulou-ross", "christopher.montgomery-wells"];
for (const size of FOUR)
  test(`the ⋯ stays where it is whoever says that it looks good, and nothing scrolls, at ${size.width}x${size.height}`, async ({ page }) => {
    const base = await draft(page, true), words = (n: number) => "The driver hands every byte of a long write to the port and tells nobody that the queue is full, ".repeat(4).slice(0, n - 1).trimEnd() + ".";
    const set = { who: [] as string[], ready: "", before: [] as string[] }, slides = /\/slides(\?as=reviewer)?$/;
    await page.route(slides, async (r) => {
      const { "if-none-match": _, ...headers } = r.request().headers(), res = await r.fetch({ headers }), j = await res.json() as SlidesView, b = j.batches[0];
      Object.assign(b.solution!, { title: words(60), what: words(220), hit: words(220) });
      b.reviewed_by = [...b.reviewed_by, ...set.who];
      await r.fulfill({ response: res, json: j });
    });
    await page.route(/\/scenes$/, async (r) => { const res = await r.fetch(), j = await res.json(); for (const t of j.texts) Object.assign(t, { ready: set.ready, before: set.before }); await r.fulfill({ response: res, json: j }); });
    await page.setViewportSize(size);
    let at: unknown = null;
    for (const ready of ["", "n"])
      for (const n of [0, 1, 4]) {
        Object.assign(set, { who: LONG.slice(0, n), ready, before: ready && n === 4 ? LONG.slice(2) : [] });
        await onIssue(page, base);
        await next(page).click();
        await expect(card(page)).toContainText("The solution");                                             // no more the issue's ⋯, which goes with it
        await expect(dots(page)).toBeVisible();                                                             // it comes with what `/scenes` answers
        await expect(line(page)).toHaveCount(ready ? 1 : 0);
        const name = `${n} said so${ready ? ", with one that waits" : ""}`;
        const look = async (now: string) => {
          const where = await dots(page).boundingBox();
          at ??= where;
          expect(where, now).toEqual(at);
          expect(await fits(page), now).toEqual([]);
          expect(await page.locator(".sl-left").evaluate((e) => e.scrollHeight - e.clientHeight), `${now}: scrolls`).toBeLessThanOrEqual(0);
        };
        await expect(names(page)).toHaveCount(n ? 1 : 0);
        await look(name);
        await expect(card(page).getByRole("button", { name: /^(Looks good|Undo)$/ })).toHaveCount(0);           // its creator has nothing to approve
        if (n) expect((await names(page).boundingBox())!.height).toBeLessThan(24);                          // one line
        if (n === 4) {
          await names(page).getByRole("button").click();
          await expect(names(page).getByRole("note")).toContainText(LONG[3]);
          await expect(names(page).getByRole("note")).toBeInViewport({ ratio: 1 });
          if (SHOTS) await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-names-open${ready && "-waits"}.png` });
          await page.keyboard.press("Escape");
          await expect(names(page).getByRole("note")).toHaveCount(0);
        }
        await page.mouse.move(2, 2);
        if (SHOTS) for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-names-${n}${ready && "-waits"}-${t}.png` }); }
        await theme(page, "light");
      }
  });

for (const size of FOUR)
  test(`only names are cut from the line of names, and a refusal's advice is read without a press, at ${size.width}x${size.height}`, async ({ page }) => {
    const base = await draft(page, true), set = { before: [] as string[] }, seenWhole = (what: string) => names(page).locator("p span").first().evaluate((el, what) => {
      const text = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), box = el.getBoundingClientRect(), r = document.createRange();
      let left = what.length, node: Node | null;
      while (left > 0 && (node = text.nextNode())) { const n = Math.min(left, node.textContent!.length); r.setStart(node, 0); r.setEnd(node, n); left -= n; if (r.getBoundingClientRect().bottom > box.bottom + 2 || r.getBoundingClientRect().right > box.right + 1) return false; }
      return el.textContent!.startsWith(what);
    }, what);
    await page.route(/\/slides(\?as=reviewer)?$/, async (r) => {
      const { "if-none-match": _, ...headers } = r.request().headers(), res = await r.fetch({ headers }), j = await res.json() as SlidesView;
      j.batches[0].reviewed_by = LONG;
      await r.fulfill({ response: res, json: j });
    });
    await page.route(/\/scenes$/, async (r) => { const res = await r.fetch(), j = await res.json(); for (const t of j.texts) t.before = set.before; await r.fulfill({ response: res, json: j }); });
    await page.setViewportSize(size);
    const shots = async (name: string) => {
      await page.mouse.move(2, 2);
      expect(await fits(page), name).toEqual([]);
      expect(await page.locator(".sl-left").evaluate((e) => e.scrollHeight - e.clientHeight), `${name}: scrolls`).toBeLessThanOrEqual(0);
      if (SHOTS) for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-${name}-${t}.png` }); }
      await theme(page, "light");
    };
    for (const [name, before, first] of [["older", LONG, "Before this text, it looked good to max"], ["mixed", LONG.slice(0, 2), "2 of 4 before this text. Looks good to kon"]] as const) {
      set.before = [...before];
      await onIssue(page, base);
      await next(page).click();
      await expect(names(page)).toContainText(first);
      await expect.poll(() => seenWhole(first), name).toBe(true);
      await shots(name);
    }
    await names(page).getByRole("button").click();
    await expect(names(page).getByRole("note")).toHaveText(`Looks good to ${LONG[2]}, ${LONG[3]}\nBefore this text: ${LONG[0]}, ${LONG[1]}`, { useInnerText: true });
    if (SHOTS) for (const t of ["light", "dark"] as const) { await page.evaluate((t) => { document.documentElement.dataset.theme = t; }, t); await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-mixed-open-${t}.png` }); }
    await page.keyboard.press("Escape");
    set.before = [];
    await onIssue(page, base);
    await next(page).click();
    await again(page, "Say a guess");
    await expect(line(page)).toHaveText("Nothing shown here says that. If you know it, give it as a reason under Your points.", { timeout: 30_000 });
    await expect(line(page).getByRole("button")).toHaveCount(0);                             // all of it is there
    await shots("refused");
  });

test("the longest texts have room for the box and for the line, at every size", async ({ page }) => {
  const base = await draft(page, true), words = (n: number) => "The driver hands every byte of a long write to the port and tells nobody that the queue is full, ".repeat(4).slice(0, n - 1).trimEnd() + ".", set = { ready: "" };
  await page.route(/\/slides(\?as=reviewer)?$/, async (r) => {
    const { "if-none-match": _, ...headers } = r.request().headers(), res = await r.fetch({ headers }), j = await res.json() as SlidesView;
    for (const t of [j.batches[0].issue!, j.batches[0].solution!]) Object.assign(t, { title: words(60), what: words(220), hit: words(220) });
    await r.fulfill({ response: res, json: j });
  });
  await page.route(/\/scenes$/, async (r) => { const res = await r.fetch(), j = await res.json(); for (const t of j.texts) t.ready = set.ready; await r.fulfill({ response: res, json: j }); });
  const out: string[] = [];
  for (const size of FOUR)
    for (const which of ["issue", "solution"]) {
      await page.setViewportSize(size);
      set.ready = "n";
      await onIssue(page, base);
      if (which === "solution") await next(page).click();
      await expect(line(page)).toHaveText(KEEP);
      const look = async (name: string) => { const over = await page.locator(".sl-left").evaluate((e) => e.scrollHeight - e.clientHeight); if (over > 0) out.push(`${size.width}x${size.height} ${which} ${name}: ${over}`); expect(await fits(page)).toEqual([]); };
      await look("ready");
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-longest-${which}-ready-light.png` });
      await more(page, "Write it again…");
      await look("box");
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-longest-${which}-box-light.png` });
    }
  expect(out).toEqual([]);
});

test("on the creator's own side nothing is offered for a text that they have just shown", async ({ page }) => {
  const base = await draft(page), offer = page.locator(".gd-state.offer");
  await page.goto(`${base}/b/1?side=points`);
  await expect(page.locator(".sl-card, .sl-items").first()).toBeVisible();
  await page.getByRole("link", { name: "What reviewers see" }).click();
  await expect(title(page)).toHaveText(ISSUE);
  await again(page, "Say it anew");
  await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(title(page)).toHaveText("Say it anew");
  await page.getByRole("link", { name: "Your points" }).click();
  await page.waitForTimeout(1500);
  await expect(offer).toHaveCount(0);
  await page.getByRole("link", { name: "What reviewers see" }).click();
  await expect(title(page)).toHaveText("Say it anew");
  await page.waitForTimeout(1500);
  await expect(offer).toHaveCount(0);
});

for (const late of ["the press", "the new text"]) test(`nor when they go to their own side while ${late} is with the server`, async ({ page }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1?side=points`);
  await expect(page.locator(".sl-card, .sl-items").first()).toBeVisible();
  await page.getByRole("link", { name: "What reviewers see" }).click();
  await expect(title(page)).toHaveText(ISSUE);
  await again(page, "Say it anew");
  await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
  await page.evaluate(() => {                                                      // each offer that was ever on the page
    const all: string[] = (window as any).offers = [];
    new MutationObserver(() => { for (const e of document.querySelectorAll(".gd-state.offer")) if (/has changed/.test(e.textContent!)) all.push(e.textContent!); }).observe(document.body, { subtree: true, childList: true, characterData: true });
  });
  let let_go = () => { /* set below */ };
  const held = new Promise<void>((done) => { let_go = done; }), came: string[] = [];
  await page.route(late === "the press" ? /\/texts\/[^/]+\/issue$/ : /\/slides\?as=reviewer$/, async (r) => { const res = await r.fetch(); came.push("held"); await held; await r.fulfill({ response: res }); });       // the server has done it, and its answer is on the way
  await seen(page);
  await button(page, "Show it").click();
  await expect.poll(() => came.length).toBeGreaterThan(0);
  const own = page.waitForResponse((r) => /\/slides$/.test(new URL(r.url()).pathname + new URL(r.url()).search));
  await page.getByRole("link", { name: "Your points" }).click();
  await own;                                                                       // which has the new text already
  await expect(page.locator(".sl-items").first()).toBeVisible();
  let_go();
  await page.waitForTimeout(1500);
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);
  expect(await page.evaluate(() => (window as any).offers)).toEqual([]);
  await page.getByRole("link", { name: "What reviewers see" }).click();
  await expect(title(page)).toHaveText("Say it anew");
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);
});
