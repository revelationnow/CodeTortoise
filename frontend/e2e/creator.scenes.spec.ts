/** What the creator does with the animations, and what of it a reviewer gets (spec 2026-12-27-issue-then-solution §5). The strong model is a fake one,
 * which gives a scene its creator's wish for a name, and draws a false line when the wish says "untrue" (backend/tests/scripted_llm.py). */
import { type Browser, expect, type Page } from "@playwright/test";
import type { SlidesView } from "../src/slides/types";
import { login, SCENES, seen } from "./helpers";
import { back, fits, moment, next, play, said, tabs, test, theme } from "./slides.helpers";

test.use({ baseURL: SCENES, viewport: { width: 1280, height: 720 } });
const FOUR = [{ width: 1280, height: 720 }, { width: 1440, height: 900 }, { width: 390, height: 844 }, { width: 390, height: 760 }];
declare const process: { env: Record<string, string | undefined> };
const PLAIN = "Suggested by AI. If you press nothing, reviewers get it, marked as not confirmed.", READY = "The new animation is ready.", KEEP = `${READY} Reviewers keep this one until you press Show it.`;
const USED = "Confirmed by you. A new animation is ready: reviewers keep this one until you press Show it.", REMOVED = "You removed it. A new animation is ready: reviewers have none until you press Show it.";
const DRAWING = "Drawing it again. You can go on meanwhile.", WRONG = "The new drawing was wrong, so this one stays.";
const SHOTS = process.env.SCENE_SHOTS;                     // a folder for a picture of every state

const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
async function draft(page: Page, share = false): Promise<string> {
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "Say one thing to fix and one to know." } }), base = `/r/${(await res.json()).id}`;
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true, scenes: "ready" });
  if (share) expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  return base;
}
async function reviewer(browser: Browser): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: SCENES, viewport: { width: 1280, height: 720 } })).newPage();
  await login(page, "ana");
  return page;
}
const view = async (page: Page, base: string, as = ""): Promise<SlidesView> => (await page.request.get(api(base, `/slides${as}`))).json();
/** The creator's line, wherever it stands: of two that are the same, the one that can be seen. */
const own = (page: Page) => page.locator(".sl-own:visible"), line = (page: Page) => own(page).locator("p[role=status]");
const button = (page: Page, name: string) => own(page).getByRole("button", { name, exact: true });
const more = async (page: Page, name: string) => { await button(page, "More for this animation").click(); await own(page).getByRole("menuitem", { name, exact: true }).click(); };
const picture = (page: Page) => page.locator(".sl-picture"), onPhone = (page: Page, part: string) => page.locator(".sl-parts").getByRole("button", { name: part }).click();
async function wish(page: Page, words: string) {
  await more(page, "Change something");
  await own(page).getByRole("textbox").fill(words);
  await button(page, "Draw it again").click();
}
/** A picture of a state that has no place in the walk through all of them. */
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  for (const size of [FOUR[2], FOUR[0]]) {
    await page.setViewportSize(size);
    if (size.width < 800 && await page.locator(".sl-parts").getByRole("button", { name: "Animation" }).isVisible()) await onPhone(page, "Animation");
    await page.waitForTimeout(150);
    await page.screenshot({ path: `${SHOTS}/${size.width}-${name}-light.png` });
  }
}
/** The solution, where both acts have their controls. */
const onSolution = async (page: Page, base: string, side = "?side=reviewers") => { await page.goto(`${base}/b/1${side}`); await next(page).click(); await expect(page.locator(".sl-era")).toHaveText("New code"); await seen(page); };

test("the creator confirms an animation, and reviewers read by whom", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser);
  await onSolution(ana, base, "");
  await expect(ana.locator(".sl-by")).toHaveText("Suggested by AI. Not confirmed by the creator.");
  await expect(ana.locator(".sl-own")).toHaveCount(0);
  await onSolution(page, base);
  await expect(line(page)).toHaveText(PLAIN);
  await button(page, "Confirm").click();
  await expect(line(page)).toHaveText("Confirmed by you.");
  await expect(button(page, "Confirm")).toHaveCount(0);
  await page.keyboard.press("Space");                      // the button is gone, and the keys are the slide's
  await expect(play(page)).toHaveText("Pause");
  await onSolution(ana, base, "");
  await expect(ana.locator(".sl-by")).toHaveText("Confirmed by demo.");
  await more(page, "Undo");
  await expect(line(page)).toHaveText(PLAIN);
  expect((await view(ana, base)).batches[0].scene!.by).toBe("");
  const [{ key }] = (await (await page.request.get(api(base, "/scenes"))).json()).scenes;
  const { points } = (await view(page, base)).batches[0];
  for (const [how, to, data] of [["get", "/scenes", undefined], ["put", `/scenes/${key}`, { do: "use" }], ["post", `/scenes/${key}/redraw`, { wish: "" }], ["post", `/points/${points![1].key}/scene`, undefined]] as const)
    expect((await ana.request[how](api(base, to), data && { data })).status(), to).toBe(403);
});

test("an animation is drawn again as its creator asks, comes when they want it, and can be taken back", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser);
  await onSolution(ana, base, "");
  await onSolution(page, base);
  await button(page, "Confirm").click();
  await wish(page, "Show it slowly");
  await expect(line(page)).toHaveText(DRAWING);
  const [{ key }] = (await (await page.request.get(api(base, "/scenes"))).json()).scenes;
  const twice = await page.request.post(api(base, `/scenes/${key}/redraw`), { data: { wish: "" } });
  expect([twice.status(), (await twice.json()).detail]).toEqual([409, "It is being drawn. Wait until that is done."]);
  await moment(page, 2).click();                           // the first one stays, and plays
  await expect(said(page)).toHaveText("100 is more than 64, so the driver counts an error.");
  await expect(line(page)).toHaveText(USED, { timeout: 30_000 });
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);                              // it is offered in one place
  await expect(said(page)).toHaveText("100 is more than 64, so the driver counts an error.");
  expect((await view(ana, base)).batches[0].scene!.by).toBe("demo");                         // reviewers have the first, with its name
  await ana.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.reload();                                     // it waits on the server
  await expect(line(page)).toHaveText(USED);
  await shot(page, "ready-used");
  await expect(ana.locator(".gd-state.offer")).toHaveCount(0);
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it slowly");
  await expect(said(page)).toHaveText("The same caller hands over 100 bytes at once.");
  await expect(button(page, "Use this")).toBeVisible();    // nobody confirmed this one

  await expect(said(ana)).toHaveText("The same caller hands over 100 bytes.");
  await ana.evaluate(() => window.dispatchEvent(new Event("focus")));                        // as a new explanation reaches an open page
  await expect(ana.locator(".gd-state.offer > span")).toHaveText("The animations have changed.");
  await expect(said(ana)).toHaveText("The same caller hands over 100 bytes.");
  await expect(ana.locator(".gd-state.offer button")).toHaveText("Animations Update");
  await ana.locator(".gd-state.offer button").click();     // which keeps them where they are
  await expect(ana).toHaveURL(/\/b\/1#solution$/);
  await expect(said(ana)).toHaveText("The same caller hands over 100 bytes at once.");
  await expect(ana.locator(".sl-by")).toHaveText("Suggested by AI. Not confirmed by the creator.");

  await button(page, "Undo").click();
  await expect(line(page)).toHaveText("Confirmed by you.");                                  // the first version, as it was
  await expect(said(page)).toHaveText("The same caller hands over 100 bytes.");
  await more(page, "Another idea");
  await expect(line(page)).toHaveText(USED, { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("If you press nothing, reviewers get this one, marked as not confirmed. This is another idea, as you asked.");
});

test("a new drawing that isn't true is not taken, and the line says so", async ({ page }) => {
  const base = await draft(page);
  await onSolution(page, base);
  await wish(page, "Show something untrue");
  await expect(line(page)).toHaveText(`${WRONG} You haven't confirmed it.`, { timeout: 30_000 });
  await more(page, "Change something");                    // their last words stand there again
  await expect(own(page).getByRole("textbox")).toHaveValue("Show something untrue");
  await button(page, "Cancel").click();
  await line(page).getByRole("button").click();
  await expect(own(page).getByRole("note")).toHaveText("The new drawing was not right when it was checked. This one stays. You haven't confirmed it.");
  await page.keyboard.press("Escape");
  await expect(own(page).getByRole("note")).toHaveCount(0);
  await expect(said(page)).toHaveText("The same caller hands over 100 bytes.");
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);
  await button(page, "Confirm").click();
  await expect(line(page)).toHaveText("Confirmed by you.");
});

test("an animation is removed for everybody, and only the creator hears of that", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser);
  await onSolution(page, base);
  await more(page, "Remove");
  await expect(line(page)).toHaveText("You removed the animation.");
  await expect(picture(page)).toHaveCount(0);
  await ana.goto(`${base}/b/1`);
  await expect(ana.locator(".sl-none")).toHaveText("No animation");
  await expect(ana.locator(".sl-player")).not.toContainText(/remove/i);
  expect(JSON.stringify(await view(ana, base))).toBe(JSON.stringify(await view(page, base, "?as=reviewer")));
  await page.reload();
  await expect(line(page)).toHaveText("You removed the animation.");
  await seen(page);
  await button(page, "Undo").click();
  await expect(picture(page)).toBeVisible();
  await expect(line(page)).toHaveText(PLAIN);
  await page.setViewportSize(FOUR[2]);                     // on a phone it can be taken back, too
  await onPhone(page, "Animation");
  await more(page, "Remove");
  await expect(line(page)).toHaveText("You removed the animation.");
  await seen(page);
  await button(page, "Undo").click();
  await expect(picture(page)).toBeVisible();
});

test("a point's animation is its creator's alone, and one without gets it when they ask", async ({ page }) => {
  const base = await draft(page);
  await page.goto(`${base}/b/1`);
  await expect(line(page)).toHaveText("Suggested by AI. Only you see it.");
  await expect(own(page).locator(".sl-acts > *")).toHaveCount(1);
  await more(page, "Remove");
  await expect(line(page)).toHaveText("You removed the animation.");
  await seen(page);
  await button(page, "Undo").click();
  await expect(picture(page)).toBeVisible();
  await page.locator(".sl-items button").nth(1).click();
  await expect(line(page)).toHaveText("This shows the whole batch.");
  await button(page, "Animate this point").click();
  await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("Suggested by AI. Only you see it.");
  await tabs(page).getByRole("link", { name: /Logger level/ }).click();
  await expect(line(page)).toHaveText("No animation");
  await expect(page.locator(".sl-card").getByRole("button", { name: "Animate this point" })).toHaveCount(0);
  await seen(page);
  await button(page, "Animate this point").click();
  await expect(line(page)).toHaveText("The AI found nothing here that an animation would show.", { timeout: 30_000 });
  await expect(button(page, "Try again")).toBeVisible();
});

test("what the creator wishes for is kept while they look elsewhere, and is 300 characters at most", async ({ page }) => {
  const base = await draft(page);
  await onSolution(page, base);
  await more(page, "Change something");
  const box = own(page).getByRole("textbox");
  await expect(box).toBeFocused();
  await box.fill("x".repeat(301));
  await expect(own(page).locator(".sl-words small")).toHaveText("Too long to send. Take out 1 character.");
  await expect(button(page, "Draw it again")).toBeDisabled();
  await box.fill("");
  await page.keyboard.type("Show 65 bytes");
  await expect(play(page)).toHaveText(/Play|Replay/);
  await back(page).click();
  await tabs(page).getByRole("link", { name: /Engine/ }).click();
  await tabs(page).getByRole("link", { name: /Long writes/ }).click();
  await expect(box).toHaveValue("Show 65 bytes");
  await button(page, "Cancel").click();
  await expect(line(page)).toHaveText(PLAIN);
});

test("with no calls left it says so, and the rest works; where none are drawn, nothing of the model is offered", async ({ page }) => {
  const base = await draft(page), set = { left: 3 } as object;
  await page.route(/\/scenes(\/.*)?$/, async (r) => { const res = await r.fetch(), j = await res.json(); await r.fulfill({ response: res, json: { ...j, ...set } }); });
  await onSolution(page, base);
  await button(page, "More for this animation").click();
  for (const name of ["Change something", "Another idea"]) await expect(own(page).getByRole("menuitem", { name })).toBeDisabled();
  await expect(own(page).locator(".sl-off")).toHaveText("Not enough AI calls are left for changing an animation.");
  await page.keyboard.press("Escape");
  await button(page, "Confirm").click();
  await expect(line(page)).toHaveText("Confirmed by you.");
  await page.goto(`${base}/b/2`);
  await expect(button(page, "Animate this point")).toBeDisabled();
  await expect(line(page)).toHaveText("Not enough AI calls are left for changing an animation.");
  await expect(line(page).getByRole("button")).toHaveCount(0);                               // all of it is to be seen
  await shot(page, "none-left");
  Object.assign(set, { left: 1 });
  await page.goto(`${base}/b/1`);                          // also over the batch's animation
  await page.locator(".sl-items button").nth(1).click();
  await expect(line(page)).toHaveText("This review has used its AI calls for changing animations and texts.");
  await shot(page, "none-left-batch");
  await page.goto(`${base}/b/2`);
  Object.assign(set, { left: 20, on: false });
  await page.reload();
  await expect(line(page)).toHaveText("No animation");
  await expect(button(page, "Animate this point")).toHaveCount(0);
  await onSolution(page, base);
  await button(page, "More for this animation").click();
  await expect(own(page).getByRole("menuitem")).toHaveText(["Remove", "Undo"]);
});

/** Where Play, Back and Next stand; null: not there. */
const places = (page: Page) => page.evaluate(() => Object.fromEntries([".sl-play", ".sl-back", ".sl-next"].map((s) => {
  const b = document.querySelector(s)?.getBoundingClientRect();
  return [s, b && b.width ? [b.x, b.y, b.width, b.height].map((n) => Math.round(n * 100) / 100).join() : null];
})));

for (const size of FOUR)
  test(`nothing moves Play, Back or Next, whatever is done with the animation, at ${size.width}x${size.height}`, async ({ page }) => {
    test.setTimeout(180_000);
    await page.setViewportSize(size);
    const base = await draft(page), phone = size.width < 800, shots = !!SHOTS && (size.width === 1280 || size.height === 844), met: string[] = [];
    await page.goto(`${base}/b/1?side=reviewers`);
    await next(page).click();
    if (phone) await onPhone(page, "Animation");
    await expect(line(page)).toHaveText(/press nothing/);
    const first = await places(page), room = await page.locator(".sl-film").boundingBox();
    expect(Object.values(first).every(Boolean)).toBe(true);
    const look = async (name: string, film = true) => {
      await page.mouse.move(2, 2);
      met.push(name);
      const { ".sl-play": plays, ...rest } = first, now = await places(page);
      expect(now, name).toEqual(film ? { ".sl-play": plays, ...rest } : { ".sl-play": null, ...rest });
      expect(await fits(page), name).toEqual([]);
      if (film) expect(await page.locator(".sl-film").boundingBox(), name).toEqual(room);
      const cut = await own(page).locator(".sl-btn, textarea").evaluateAll((all) => all.filter((e) => { const b = e.getBoundingClientRect(), o = e.closest(".sl-own")!.getBoundingClientRect(); return b.bottom > o.bottom + 0.5 || b.right > o.right + 0.5; }).map((e) => e.textContent));
      expect(cut, `${name}: sticks out of its line`).toEqual([]);
      const acts = own(page).locator(".sl-acts");
      if (await acts.count()) expect((await acts.boundingBox())!.height, `${name}: the row of its buttons`).toBeLessThan(60);
      if (shots) for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${size.width}-${name}-${t}.png` }); }
      await theme(page, "light");
    };
    await look("suggested");
    await button(page, "More for this animation").click(); await look("menu"); await page.keyboard.press("Escape");
    await button(page, "Confirm").click(); await expect(line(page)).toHaveText("Confirmed by you."); await look("confirmed");
    await more(page, "Change something"); await look("box");
    await own(page).getByRole("textbox").fill("Show it slowly, with a caller that hands over 65 bytes, one more than the driver takes, and then what the logger that called it makes of that"); await look("written");
    await button(page, "Draw it again").click(); await expect(line(page)).toHaveText(DRAWING); await look("drawing");
    await expect(line(page)).toHaveText("Confirmed by you. A new animation is ready.", { timeout: 30_000 }); await look("ready");
    await seen(page); await button(page, "Show it").click(); await expect(line(page)).toHaveText(/Changed as you asked: Show it slowly/); await look("changed");
    await line(page).getByRole("button").click(); await expect(own(page).getByRole("note")).toContainText("makes of that"); await look("whole"); await page.keyboard.press("Escape");
    await wish(page, "Show something untrue"); await expect(line(page)).toHaveText(new RegExp(WRONG), { timeout: 30_000 }); await look("failed");
    await expect(line(page)).toHaveText(`${WRONG} You haven't confirmed it.`);
    await more(page, "Remove"); await expect(line(page)).toHaveText("You removed the animation."); await look("removed", false);
    await seen(page);
    await button(page, "Undo").click(); await expect(line(page)).toHaveText(/Changed as you asked/); await look("back");

    await page.goto(`${base}/b/1?side=points`);            // on the creator's own side
    if (phone) await onPhone(page, "Animation");
    await expect(page.locator(".sl-play")).toBeVisible();
    await page.waitForTimeout(400);
    Object.assign(first, await places(page)); Object.assign(room!, await page.locator(".sl-film").boundingBox());
    await look("point");
    await more(page, "Remove"); await expect(line(page)).toHaveText("You removed the animation."); await look("point-removed", false);
    await page.goto(`${base}/b/2`);
    if (phone) await onPhone(page, "Animation");
    await expect(button(page, "Animate this point")).toBeVisible();
    first[".sl-next"] = (await places(page))[".sl-next"]; await look("point-none", false);
    await button(page, "Animate this point").click(); await expect(line(page)).toHaveText(/found nothing/, { timeout: 30_000 }); await look("point-failed", false);
    expect(met).toHaveLength(16);
  });

test("what the line says and sends goes by the animation on the screen, whatever the server has by then", async ({ page, browser, context }) => {
  const base = await draft(page, true), ana = await reviewer(browser), reason = (await view(page, base)).batches[0].points!.find((p) => p.cl)!, asked: object[] = [];
  await onSolution(page, base);
  const given = await page.request.put(api(base, `/reasons/${reason.cl}`), { data: { point: reason.key, about: reason.about, text: "A customer lost data." } });
  expect(given.ok()).toBe(true);
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", scenes: "ready" });
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".gd-state.offer > span")).toHaveText("A new explanation is ready.");
  await wish(page, "Show it slowly");                      // the new explanation has the same animation until then
  await expect(line(page)).toHaveText("A new animation is ready. It is in the new explanation.", { timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Show it" })).toHaveCount(1);                // the one that opens the new explanation
  await expect(page.locator(".gd-state.offer button")).toHaveText("New explanation Show it");
  await shot(page, "ready-in-new");
  const other = await context.newPage();                   // which another window has opened already
  other.on("request", (r) => { if (r.method() === "PUT" && r.url().includes("/scenes/")) asked.push(r.postDataJSON()); });
  await onSolution(other, base);
  await expect(line(other)).toHaveText(KEEP);
  await seen(other); await button(other, "Show it").click();
  await expect(line(other)).toHaveText("If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it slowly");
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  const BEFORE = "This is the animation from before. The present one is in the new explanation.";
  const old = async () => { await expect(line(page)).toHaveText(BEFORE); await expect(own(page).locator(".sl-acts")).toHaveCount(0); await expect(said(page)).toHaveText("The same caller hands over 100 bytes."); };
  await old();
  await tabs(page).getByRole("link", { name: /Engine/ }).click();
  await tabs(page).getByRole("link", { name: /Long writes/ }).click();                       // where they were: at the solution
  await old();
  await shot(page, "from-before");
  const shown = (await view(ana, base)).batches[0].scene!;
  expect([shown.by, shown.scene.name, asked]).toEqual(["", "Show it slowly", [{ do: "show", tag: shown.tag, step: "" }]]);
  await page.locator(".gd-state.offer button").click();
  await onSolution(page, base);
  await expect(line(page)).toHaveText("If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it slowly");
});

test("the keyboard stays on the line, and a wish that isn't sent is told wherever drafts are", async ({ page }) => {
  const base = await draft(page), focused = () => page.evaluate(() => (document.activeElement!.closest(".sl-own") ? document.activeElement!.getAttribute("aria-label") || document.activeElement!.textContent : document.activeElement!.tagName));
  await onSolution(page, base);
  await button(page, "Confirm").press("Enter");
  await expect(line(page)).toHaveText("Confirmed by you.");
  await expect.poll(focused).toBe("More for this animation");
  await button(page, "More for this animation").press("Enter");
  await own(page).getByRole("menuitem", { name: "Remove" }).press("Enter");
  await expect(line(page)).toHaveText("You removed the animation.");
  await expect.poll(focused).toBe("Undo");
  await seen(page);
  await button(page, "Undo").press("Enter");
  await expect(line(page)).toHaveText("Confirmed by you.");
  await expect.poll(focused).toBe("More for this animation");
  // the stream may show it done before the answer is here, and only then the line takes a key again
  await page.route(/\/scenes\/[^/]+$/, async (r) => { const res = await r.fetch(); await new Promise((done) => setTimeout(done, 600)); await r.fulfill({ response: res }); });
  await button(page, "More for this animation").press("Enter");
  await own(page).getByRole("menuitem", { name: "Undo" }).press("Enter");
  await expect(line(page)).toHaveText(PLAIN);
  await expect.poll(focused).toBe("More for this animation"); // not on "Confirm", which would confirm it
  await more(page, "Change something");
  await expect(own(page).locator(".sl-now")).toHaveText(await said(page).innerText());       // what they want to change
  await expect(own(page).locator(".sl-now")).toBeInViewport({ ratio: 1 });
  await page.keyboard.type("Half a wish");
  await page.goto(`${base}?side=reviewers`);
  await expect(tabs(page).getByRole("link", { name: /Long writes/ }).locator(".unsent")).toHaveAttribute("title", "1 wish not sent");
  await page.goto(`${base}?side=points#comments`);
  await page.locator(".sl-comments a", { hasText: "Half a wish" }).click();
  await expect(own(page).getByRole("textbox")).toHaveValue("Half a wish");
  await expect(own(page).getByRole("textbox")).toBeFocused();
  await page.route(/\/scenes$/, async (r) => { const res = await r.fetch(); await r.fulfill({ response: res, json: { ...await res.json(), left: 3 } }); });
  await page.reload();                                     // it can't be sent now, and it isn't lost
  await expect(line(page).locator(".unsent")).toHaveAttribute("title", "1 wish not sent");
  await shot(page, "unsent");
});

/** What has the keys: "slide", or the control by its name. */
const holds = (page: Page) => page.evaluate(() => { const el = document.activeElement!; return el.matches(".sl-slide") ? "slide" : el.getAttribute("aria-label") || el.textContent!.slice(0, 40) || el.tagName; });

test("Cancel gives the keys to the slide, or back to where they came from, and never to Confirm", async ({ page }) => {
  const base = await draft(page);
  await onSolution(page, base);
  await more(page, "Change something");
  await button(page, "Cancel").click();
  await expect.poll(() => holds(page)).toBe("slide");
  await seen(page);
  await page.keyboard.press("Space");
  await expect(play(page)).toHaveText("Pause");
  await expect(line(page)).toHaveText(PLAIN);              // nothing was confirmed
  await button(page, "More for this animation").press("Enter");
  await own(page).getByRole("menuitem", { name: "Change something" }).press("Enter");
  await button(page, "Cancel").press("Enter");
  await expect.poll(() => holds(page)).toBe("More for this animation");
  await expect(line(page)).toHaveText(PLAIN);
});

test("a second press after Show it plays the new animation, and never confirms it", async ({ page }) => {
  const base = await draft(page);
  for (const [key, mouse] of [["Enter", false], ["Space", false], ["Space", true]] as const) {
    await onSolution(page, base);
    await wish(page, `Show it with ${key} ${mouse}`);
    await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
    await seen(page);
    if (mouse) await button(page, "Show it").click(); else await button(page, "Show it").press(key);
    await expect(line(page)).toHaveText(`If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it with ${key} ${mouse}`);
    await expect.poll(() => holds(page)).toBe("slide");
    await seen(page);
    const was = await play(page).innerText();
    await page.keyboard.press(key);
    if (key === "Space") await expect(play(page)).not.toHaveText(was);
    await page.waitForTimeout(300);
    await expect(line(page)).toHaveText(`If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it with ${key} ${mouse}`);
    await seen(page); await button(page, "Undo").click();
    await expect(line(page)).toHaveText(PLAIN);
  }
});

test("a new drawing is told with what became of the present one", async ({ page }) => {
  const base = await draft(page, true);
  await onSolution(page, base);
  await wish(page, "Show it slowly");
  await expect(line(page)).toHaveText(KEEP, { timeout: 30_000 });
  await shot(page, "ready-shared");
  await more(page, "Confirm");
  await expect(line(page)).toHaveText(USED);
  await expect(line(page).getByRole("button")).toHaveCount(0);                               // all of it is to be seen
  await more(page, "Remove");
  await expect(line(page)).toHaveText(REMOVED);
  await shot(page, "ready-removed");
  await expect(line(page).getByRole("button")).toHaveCount(0);
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it slowly");
});

for (const size of [FOUR[0], FOUR[2]])
  test(`"Go to it" lands where the new animation is offered, with the keys on the slide, at ${size.width}x${size.height}`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize(size);
    const phone = size.width < 800, base = await draft(page), above = page.locator(".gd-state.offer"), animation = page.locator(".sl-parts").getByRole("button", { name: "Animation" });
    const lands = async (text: string, byKeys = false) => {
      if (byKeys) await above.getByRole("link").press("Enter"); else await above.getByRole("link").click();
      await expect(line(page)).toHaveText(text);
      await expect(line(page)).toBeInViewport({ ratio: 1 });
      await expect(button(page, "Show it")).toBeInViewport({ ratio: 1 });
      await expect.poll(() => holds(page)).toBe("slide");
      await expect(above).toHaveCount(0);
      if (phone) await expect(animation).toHaveAttribute("aria-pressed", "true");
    };
    await onSolution(page, base);
    if (phone) await onPhone(page, "Animation");
    await wish(page, "Show it slowly");
    await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
    if (phone) {                                           // it says so on the slide's other parts, too
      await expect(animation).toHaveText("Animation");
      for (const part of ["Explanation", "Code"]) {
        await onPhone(page, part);
        await expect(animation).toHaveAccessibleName("Animation, a new one is ready");
        await expect(animation.locator(".sl-news")).toBeVisible();
      }
      await expect(page.locator(".sl-parts").getByRole("status")).toHaveText("A new animation is ready.");
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${size.width}-mark-light.png` });
    }
    await page.goto(`${base}/b/2?side=reviewers`);         // from another batch
    await lands(READY);
    await page.goto(`${base}?side=reviewers`);             // from the overview
    await lands(READY, true);
    await page.goto(`${base}?side=points`);                // from the other side
    await lands(READY);
    await expect(page.locator(".sl-era")).toHaveText("New code");
    await seen(page); await button(page, "Show it").click();
    await expect(line(page)).toHaveText("If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it slowly");

    await page.goto(`${base}/b/1?side=points`);            // a point's, from its neighbour, and from the overview
    await page.locator(".sl-items button").nth(1).click();
    if (phone) await onPhone(page, "Animation");
    await button(page, "Animate this point").click();
    await expect(line(page)).toHaveText(READY, { timeout: 30_000 });
    if (phone) await onPhone(page, "Explanation");
    await page.locator(".sl-items button").nth(0).click();
    await lands(READY);
    await page.goto(`${base}?side=points`);
    await lands(READY);
    if (phone) await onPhone(page, "Explanation");         // who goes on finds each slide as it always opens
    await page.locator(".sl-items button").nth(0).click();
    if (phone) await expect(page.locator(".sl-parts").getByRole("button", { name: "Explanation" })).toHaveAttribute("aria-pressed", "true");
  });

test("a creator who is elsewhere reads which animation is ready, and one press leads there", async ({ page }) => {
  const base = await draft(page), above = page.locator(".gd-state.offer");
  await onSolution(page, base);
  await wish(page, "Show it slowly");
  await tabs(page).getByRole("link", { name: /Engine/ }).click();
  await expect(above.locator("span")).toHaveText("Your new animation for Long writes refused is ready.", { timeout: 30_000 });
  await shot(page, "elsewhere");
  await above.getByRole("link").click();
  await expect(line(page)).toHaveText(READY);
  await expect(above).toHaveCount(0);
  await page.goto(`${base}/b/1?side=points`);              // also from the other side
  await above.getByRole("link").click();
  await expect(line(page)).toHaveText(READY);
  await expect(page.locator(".sl-era")).toHaveText("New code");
});

/** The slides as if the animation that `has` picks went through a file that no slide names; while `none`, there is no animation yet. */
async function through(page: Page, has: (name: string) => boolean, set = { none: false }) {
  await page.route(/\/slides(\?.*)?$/, async (r) => {
    const { "if-none-match": _, ...headers } = r.request().headers(), res = await r.fetch({ headers }), j = await res.json() as SlidesView, s = j.batches[0].scene;
    if (s && set.none) for (const b of j.batches) b.scene = null;
    else if (s && has(s.scene.name)) {
      j.files["service/other.c"] = { ...Object.values(j.files)[0], depot: "//depot/service/other.c", functions: [] };
      s.stacks = [{ id: "W9", side: "after", goes_on: false, included_by: "", frames: [{ name: "boot", path: "service/other.c", line: 3 }, { name: "uart_send", path: "driver/uart.c", line: null }] }];
    }
    await r.fulfill({ response: res, json: j });
  });
  return set;
}
const looks = (page: Page) => page.evaluate(() => window.dispatchEvent(new Event("focus")));

test("an animation through a file that no slide names is put in place and taken back like any other", async ({ page, browser, context }) => {
  const base = await draft(page, true), ana = await reviewer(browser), other = await context.newPage(), above = (p: Page) => p.locator(".gd-state.offer");
  for (const p of [page, ana, other]) await through(p, (name) => name === "Show it anew");
  await onSolution(ana, base, "");
  await onSolution(page, base);
  await onSolution(other, base);
  await wish(page, "Show it anew");
  await expect(line(page)).toHaveText(KEEP, { timeout: 30_000 });
  for (const [press, says] of [["Show it", "If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it anew"], ["Undo", PLAIN]]) {
    await seen(page); await button(page, press).click();
    await expect(line(page)).toHaveText(says);
    await expect(above(page)).toHaveCount(0);
    await looks(ana);
    await expect(above(ana).locator("> span")).toHaveText("The animations have changed.");
    await above(ana).getByRole("button").click();
    await expect(above(ana)).toHaveCount(0);
    await expect(ana).toHaveURL(/\/b\/1#solution$/);
    await looks(other);
    await expect(line(other)).toHaveText("This animation has changed.");
    await seen(other); await button(other, "Update").click();
    await expect(line(other)).toHaveText(says);
  }
});

test("an animation removed while a new explanation is offered leaves comments on the old one's other files in their place", async ({ page }) => {
  const base = await draft(page), set = { anew: false };
  await page.route(/\/slides(\?.*)?$/, async (r) => {       // the new one has another second batch, and doesn't name the file of this one
    const { "if-none-match": _, ...headers } = r.request().headers(), res = await r.fetch({ headers }), j = await res.json() as SlidesView;
    if (set.anew) { delete j.files[j.batches[1].files[0].path]; j.batches[1].key = "another"; j.headline = "Anew"; }
    await r.fulfill({ response: res, json: j });
  });
  const { batches: [, { files: [{ path }] }], files } = await view(page, base), code = page.locator(".sl-change");
  const write = async (n: number, words: string) => {
    await code.locator(".gd-line.a").nth(n).click();
    await code.locator(".gd-thread textarea").fill(words);
    const sent = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/comments"));
    await code.locator(".gd-thread .gd-box").getByRole("button", { name: "Comment", exact: true }).click();
    const { anchor } = (await sent).postDataJSON();
    await expect(code.locator(".gd-thread .thread").filter({ hasText: words }).first()).toBeVisible();              // a line may stand in more than one place
    return anchor;
  };
  await page.goto(`${base}/b/2?side=reviewers`);
  const first = await write(0, "Said before");
  expect(first.path).toBe(files[path].depot);
  await tabs(page).getByRole("link", { name: /Long writes/ }).click();
  await next(page).click();
  await expect(line(page)).toHaveText(/^Suggested by AI/);
  set.anew = true;
  await looks(page);
  await expect(page.locator(".gd-state.offer > span")).toHaveText("A new explanation is ready.");
  await more(page, "Remove");
  await expect(page.locator(".sl-picture")).toHaveCount(0);
  await tabs(page).getByRole("link", { name: /Logger level/ }).click();
  await expect(code.locator(".gd-thread .thread").filter({ hasText: "Said before" })).toBeVisible();
  expect(await write(2, "Said after")).toMatchObject({ path: files[path].depot, cl: 104, side: "new" });          // by its changelist, and not by the path in this workspace
});

test("a review's first animations through a file that no slide names come without a new explanation", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser);
  for (const [p, side] of [[ana, ""], [page, "?side=reviewers"]] as const) {
    const set = await through(p, () => true, { none: true }), above = p.locator(".gd-state.offer");
    await p.goto(`${base}/b/1${side}#solution`);
    await expect(p.locator(".sl-topic.open")).toContainText("The solution");
    await expect(p.locator(".sl-picture:visible")).toHaveCount(0);
    set.none = false;
    await looks(p);
    if (side) {                                            // the creator reads it where it belongs
      await expect(line(p)).toHaveText("The animation is ready.");
      await p.setViewportSize(FOUR[2]);                    // where it is out of sight, a dot tells of it
      const part = p.locator(".sl-parts button").filter({ hasText: "Animation" });
      await onPhone(p, "Explanation");
      await expect(part).toHaveAccessibleName("Animation, a new one is ready");
      await expect(part.locator(".sl-news")).toBeVisible();
      if (SHOTS) for (const t of ["light", "dark"] as const) { await theme(p, t); await p.screenshot({ path: `${SHOTS}/390-first-dot-${t}.png` }); }
      await onPhone(p, "Animation");
      await expect(part.locator(".sl-news")).toHaveCount(0);
      await seen(p); await button(p, "Update").click();
      await onPhone(p, "Explanation");
      await expect(part).toHaveAccessibleName("Animation");
      await onPhone(p, "Animation");
    } else {
      await expect(above.locator("> span")).toHaveText("The animations are ready.");
      await above.getByRole("button").click();
    }
    await expect(p.locator(".sl-picture")).toBeVisible();
    await expect(p).toHaveURL(/\/b\/1(\?side=reviewers)?#solution$/);
  }
});

test("what is done in another window is offered where it stands, and called by what it is", async ({ page, context }) => {
  const base = await draft(page), other = await context.newPage(), above = page.locator(".gd-state.offer"), looks = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await onSolution(page, base); await onSolution(other, base);
  await more(other, "Remove");
  await expect(line(other)).toHaveText("You removed the animation.");
  await back(page).click(); await back(page).click();      // on the overview, whose reader stays there
  await looks();
  await expect(above.locator("span")).toHaveText("The animations have changed.");
  await expect(above).not.toContainText(/show/i);
  await shot(page, "offer-removed");
  await above.getByRole("button").press("Enter");
  await expect(above).toHaveCount(0);
  await expect.poll(() => page.evaluate(() => document.activeElement !== document.body)).toBe(true);
  await seen(other); await button(other, "Undo").click();
  await onSolution(page, base);
  await more(other, "Remove");
  await expect(line(other)).toHaveText("You removed the animation.");
  await looks();
  await expect(line(page)).toHaveText("This animation was removed.");
  await seen(page); await button(page, "Update").click();
  await expect(line(page)).toHaveText("You removed the animation.");
});

test("the sign that something is drawn stands still for who wants no motion", async ({ page }) => {
  const base = await draft(page), moves = () => own(page).locator(".sl-lives").evaluate((e) => getComputedStyle(e).animationName);
  await onSolution(page, base);
  await wish(page, "Show it slowly");
  await expect(own(page).locator(".sl-lives")).toBeVisible();
  expect(await moves()).toBe("sl-lives");
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(await moves()).toBe("none");
});

test("a removed animation is offered above the page where the slide has no place for it", async ({ page, context }) => {
  const base = await draft(page), other = await context.newPage();
  await page.route(/\/slides(\?.*)?$/, async (r) => {       // no picture of the old code
    const { "if-none-match": _, ...headers } = r.request().headers(), res = await r.fetch({ headers }), j = await res.json();
    if (j.batches[0].scene) j.batches[0].scene.scene.before = null;
    await r.fulfill({ response: res, json: j });
  });
  await onSolution(page, base); await onSolution(other, base);
  await wish(page, "Show it slowly");
  await back(page).click();
  await expect(page.locator(".gd-state.offer > span")).toHaveText("Your new animation for Long writes refused is ready.", { timeout: 30_000 });      // which waits, too
  await page.locator(".gd-state.offer").getByRole("link").click();
  await expect(line(page)).toHaveText(READY);
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show it slowly");
  await onSolution(other, base);
  await more(other, "Remove");
  await expect(line(other)).toHaveText("You removed the animation.");
  await back(page).click();
  await expect(page.locator(".sl-none")).toHaveText("The animation is with the solution");
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.locator(".gd-state.offer > span")).toHaveText("The animations have changed.");
  await next(page).click();
  await expect(line(page)).toHaveText("This animation was removed.");
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);
});
