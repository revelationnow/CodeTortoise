/** What the creator does with the animations, and what of it a reviewer gets (spec 2026-12-27-issue-then-solution §5). The strong model is a fake one,
 * which gives a scene its creator's wish for a name, and draws a false line when the wish says "untrue" (backend/tests/scripted_llm.py). */
import { type Browser, expect, type Page } from "@playwright/test";
import type { SlidesView } from "../src/slides/types";
import { login, SCENES, seen } from "./helpers";
import { back, fits, moment, next, play, said, tabs, test, theme } from "./slides.helpers";

test.use({ baseURL: SCENES, viewport: { width: 1280, height: 720 } });
const FOUR = [{ width: 1280, height: 720 }, { width: 1440, height: 900 }, { width: 390, height: 844 }, { width: 390, height: 760 }];
declare const process: { env: Record<string, string | undefined> };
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
const own = (page: Page) => page.locator(".sl-own:visible"), line = (page: Page) => own(page).locator("p");
const button = (page: Page, name: string) => own(page).getByRole("button", { name, exact: true });
const more = async (page: Page, name: string) => { await button(page, "More for this animation").click(); await own(page).getByRole("menuitem", { name, exact: true }).click(); };
const picture = (page: Page) => page.locator(".sl-picture"), onPhone = (page: Page, part: string) => page.locator(".sl-parts").getByRole("button", { name: part }).click();
async function wish(page: Page, words: string) {
  await more(page, "Change something");
  await own(page).getByRole("textbox").fill(words);
  await button(page, "Draw it again").click();
}
/** The solution, where both acts have their controls. */
const onSolution = async (page: Page, base: string, side = "?side=reviewers") => { await page.goto(`${base}/b/1${side}`); await next(page).click(); await expect(page.locator(".sl-era")).toHaveText("New code"); await seen(page); };

test("the creator confirms an animation, and reviewers read by whom", async ({ page, browser }) => {
  const base = await draft(page, true), ana = await reviewer(browser);
  await onSolution(ana, base, "");
  await expect(ana.locator(".sl-by")).toHaveText("Suggested by AI. Not confirmed by the creator.");
  await expect(ana.locator(".sl-own")).toHaveCount(0);
  await onSolution(page, base);
  await expect(line(page)).toHaveText("Suggested by AI. You haven't confirmed it.");
  await button(page, "Use this").click();
  await expect(line(page)).toHaveText("Confirmed by you.");
  await expect(button(page, "Use this")).toHaveCount(0);
  await page.keyboard.press("Space");                      // the button is gone, and the keys are the slide's
  await expect(play(page)).toHaveText("Pause");
  await onSolution(ana, base, "");
  await expect(ana.locator(".sl-by")).toHaveText("Confirmed by demo.");
  await more(page, "Undo");
  await expect(line(page)).toHaveText("Suggested by AI. You haven't confirmed it.");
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
  await button(page, "Use this").click();
  await wish(page, "Show it slowly");
  await expect(line(page)).toHaveText("Drawing it again");
  const [{ key }] = (await (await page.request.get(api(base, "/scenes"))).json()).scenes;
  const twice = await page.request.post(api(base, `/scenes/${key}/redraw`), { data: { wish: "" } });
  expect([twice.status(), (await twice.json()).detail]).toEqual([409, "It is being drawn. Wait until that is done."]);
  await moment(page, 2).click();                           // the first one stays, and plays
  await expect(said(page)).toHaveText("100 is more than 64, so the driver counts an error.");
  await expect(line(page)).toHaveText("The new animation is ready.", { timeout: 30_000 });
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);                              // it is offered in one place
  await expect(said(page)).toHaveText("100 is more than 64, so the driver counts an error.");
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("Changed as you asked: Show it slowly");
  await expect(said(page)).toHaveText("The same caller hands over 100 bytes at once.");
  await expect(button(page, "Use this")).toBeVisible();    // nobody confirmed this one

  await expect(said(ana)).toHaveText("The same caller hands over 100 bytes.");
  await ana.evaluate(() => window.dispatchEvent(new Event("focus")));                        // as a new explanation reaches an open page
  await expect(ana.locator(".gd-state.offer > span")).toHaveText("The animations have changed.");
  await expect(said(ana)).toHaveText("The same caller hands over 100 bytes.");
  await ana.locator(".gd-state.offer button").click();
  await onSolution(ana, base, "");
  await expect(said(ana)).toHaveText("The same caller hands over 100 bytes at once.");
  await expect(ana.locator(".sl-by")).toHaveText("Suggested by AI. Not confirmed by the creator.");

  await button(page, "Undo").click();
  await expect(line(page)).toHaveText("Confirmed by you.");                                  // the first version, as it was
  await expect(said(page)).toHaveText("The same caller hands over 100 bytes.");
  await more(page, "Another idea");
  await expect(line(page)).toHaveText("The new animation is ready.", { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("This is another idea, as you asked.");
});

test("a new drawing that isn't true is not taken, and the line says so", async ({ page }) => {
  const base = await draft(page);
  await onSolution(page, base);
  await wish(page, "Show something untrue");
  await expect(line(page)).toHaveText("The new drawing was not right when it was checked.", { timeout: 30_000 });
  await expect(said(page)).toHaveText("The same caller hands over 100 bytes.");
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);
  await button(page, "Use this").click();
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
  await expect(line(page)).toHaveText("Suggested by AI. You haven't confirmed it.");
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
  await button(page, "Animate it").click();
  await expect(line(page)).toHaveText("The animation is ready.", { timeout: 30_000 });
  await seen(page); await button(page, "Show it").click();
  await expect(line(page)).toHaveText("Suggested by AI. Only you see it.");
  await tabs(page).getByRole("link", { name: /Logger level/ }).click();
  await expect(line(page)).toHaveText("No animation");
  await expect(page.locator(".sl-card").getByRole("button", { name: "Animate it" })).toHaveCount(0);
  await seen(page);
  await button(page, "Animate it").click();
  await expect(line(page)).toHaveText("The AI found nothing here that an animation would show.", { timeout: 30_000 });
});

test("what the creator wishes for is kept while they look elsewhere, and is 300 characters at most", async ({ page }) => {
  const base = await draft(page);
  await onSolution(page, base);
  await more(page, "Change something");
  const box = own(page).getByRole("textbox");
  await expect(box).toBeFocused();
  await expect(box).toHaveAttribute("maxlength", "300");
  await page.keyboard.type("Show 65 bytes");
  await expect(play(page)).toHaveText(/Play|Replay/);
  await back(page).click();
  await tabs(page).getByRole("link", { name: /Engine/ }).click();
  await tabs(page).getByRole("link", { name: /Long writes/ }).click();
  await expect(box).toHaveValue("Show 65 bytes");
  await button(page, "Cancel").click();
  await expect(line(page)).toHaveText("Suggested by AI. You haven't confirmed it.");
});

test("with no calls left it says so, and the rest works; where none are drawn, nothing of the model is offered", async ({ page }) => {
  const base = await draft(page), set = { left: 3 } as object;
  await page.route(/\/scenes(\/.*)?$/, async (r) => { const res = await r.fetch(), j = await res.json(); await r.fulfill({ response: res, json: { ...j, ...set } }); });
  await onSolution(page, base);
  await button(page, "More for this animation").click();
  for (const name of ["Change something", "Another idea"]) await expect(own(page).getByRole("menuitem", { name })).toBeDisabled();
  await expect(own(page).locator(".sl-off")).toHaveText("This review has used its AI calls for changing animations.");
  await page.keyboard.press("Escape");
  await button(page, "Use this").click();
  await expect(line(page)).toHaveText("Confirmed by you.");
  await page.goto(`${base}/b/2`);
  await expect(button(page, "Animate it")).toBeDisabled();
  await expect(own(page)).toContainText("This review has used its AI calls for changing animations.");
  Object.assign(set, { left: 20, on: false });
  await page.reload();
  await expect(line(page)).toHaveText("No animation");
  await expect(button(page, "Animate it")).toHaveCount(0);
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
    await expect(line(page)).toHaveText(/haven't/);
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
    await button(page, "Use this").click(); await expect(line(page)).toHaveText("Confirmed by you."); await look("confirmed");
    await more(page, "Change something"); await look("box");
    await own(page).getByRole("textbox").fill("Show it slowly, with a caller that hands over 65 bytes, one more than the driver takes, and then what the logger that called it makes of that"); await look("written");
    await button(page, "Draw it again").click(); await expect(line(page)).toHaveText("Drawing it again"); await look("drawing");
    await expect(line(page)).toHaveText("The new animation is ready.", { timeout: 30_000 }); await look("ready");
    await seen(page); await button(page, "Show it").click(); await expect(line(page)).toHaveText(/^Changed as you asked: Show it slowly/); await look("changed");
    await wish(page, "Show something untrue"); await expect(line(page)).toHaveText(/was not right/, { timeout: 30_000 }); await look("failed");
    await more(page, "Remove"); await expect(line(page)).toHaveText("You removed the animation."); await look("removed", false);
    await seen(page);
    await button(page, "Undo").click(); await expect(line(page)).toHaveText(/^Changed as you asked/); await look("back");

    await page.goto(`${base}/b/1?side=points`);            // on the creator's own side
    if (phone) await onPhone(page, "Animation");
    await page.waitForTimeout(400);
    Object.assign(first, await places(page)); Object.assign(room!, await page.locator(".sl-film").boundingBox());
    await look("point");
    await more(page, "Remove"); await expect(line(page)).toHaveText("You removed the animation."); await look("point-removed", false);
    await page.goto(`${base}/b/2`);
    if (phone) await onPhone(page, "Animation");
    await expect(button(page, "Animate it")).toBeVisible();
    first[".sl-next"] = (await places(page))[".sl-next"]; await look("point-none", false);
    await button(page, "Animate it").click(); await expect(line(page)).toHaveText(/found nothing/, { timeout: 30_000 }); await look("point-failed", false);
    expect(met).toHaveLength(15);
  });

test("a new animation is offered above the page where the slide has no place for it", async ({ page }) => {
  const base = await draft(page);
  await page.route(/\/slides(\?.*)?$/, async (r) => {       // no picture of the old code
    const { "if-none-match": _, ...headers } = r.request().headers(), res = await r.fetch({ headers }), j = await res.json();
    if (j.batches[0].scene) j.batches[0].scene.scene.before = null;
    await r.fulfill({ response: res, json: j });
  });
  await onSolution(page, base);
  await wish(page, "Show it slowly");
  await back(page).click();
  await expect(page.locator(".sl-none")).toHaveText("The animation is with the solution");
  await expect(page.locator(".gd-state.offer > span")).toHaveText("The animations have changed.", { timeout: 30_000 });
  await next(page).click();
  await expect(line(page)).toHaveText("The new animation is ready.");
  await expect(page.locator(".gd-state.offer")).toHaveCount(0);
});
