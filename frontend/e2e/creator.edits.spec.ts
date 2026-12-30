/** The creator corrects the issue or the solution of a batch by hand (spec 2026-12-27-issue-then-solution §5): in place at once, under their name, and nothing
 * takes its place unseen. The strong model is a fake one (backend/tests/scripted_llm.py). */
import { type Browser, expect, type Page } from "@playwright/test";
import type { SlidesView } from "../src/slides/types";
import { login, SCENES, seen } from "./helpers";
import { fits, next, test, theme } from "./slides.helpers";

test.use({ baseURL: SCENES, viewport: { width: 1440, height: 900 } });
const DESK = { width: 1440, height: 900 }, PHONE = { width: 390, height: 760 };
declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.EDIT_SHOTS;                      // a folder for a picture of every state
const ISSUE = "Every write looked like a success", EDIT = "Edit the text…";

const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
async function draft(page: Page, share = false): Promise<string> {
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "" } }), base = `/r/${(await res.json()).id}`;
  await made(page, base);
  if (share) expect((await page.request.post(api(base, "/share"))).ok()).toBe(true);
  return base;
}
const made = (page: Page, base: string) => expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true, scenes: "ready" });
const window2 = async (browser: Browser, user = "demo"): Promise<Page> => {
  const page = await (await browser.newContext({ baseURL: SCENES, viewport: DESK })).newPage();
  await login(page, user);
  return page;
};
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
const card = (page: Page) => page.locator(".sl-topic.open"), title = (page: Page) => card(page).locator("> button b"), form = (page: Page) => card(page).locator(".sl-edit");
const button = (page: Page, name: string) => card(page).getByRole("button", { name, exact: true }), dots = (page: Page) => button(page, "More for this text");
const field = (page: Page, name: "Title" | "Text") => form(page).getByRole("textbox", { name });
const more = async (page: Page, name: string) => { await dots(page).click(); await card(page).getByRole("menuitem", { name, exact: true }).click(); };
const open = async (page: Page, base: string, side = "?side=reviewers", n = 1) => { await page.goto(`${base}/b/${n}${side}`); await expect(title(page)).toHaveText(/./); await seen(page); };
const holds = (page: Page) => page.evaluate(() => { const el = document.activeElement!; return el.matches(".sl-slide") ? "slide" : el.getAttribute("aria-label") || el.textContent!.slice(0, 40) || el.tagName; });
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  await page.mouse.move(2, 2);
  for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${name}-${page.viewportSize()!.width}-${t}.png` }); }
  await theme(page, "light");
}

for (const size of [DESK, PHONE])
  test(`a text is corrected in its place, stands for everybody under its writer's name, and can be taken back, at ${size.width}`, async ({ page, browser }) => {
    await page.setViewportSize(size);
    const base = await draft(page, true), ana = await window2(browser, "ana");
    await ana.setViewportSize(size);
    await open(page, base);
    const was = (await view(page, base)).batches[0].issue!;
    await dots(page).click();
    await expect(card(page).getByRole("menuitem").first()).toHaveText(EDIT);
    await shot(page, "menu");
    await card(page).getByRole("menuitem", { name: EDIT }).click();
    await expect(field(page, "Title")).toHaveValue(ISSUE);
    await expect(field(page, "Title")).toBeFocused();
    await expect(field(page, "Text")).toHaveValue([was.what, was.hit].filter(Boolean).join("\n\n"));
    await expect(form(page)).toContainText("Reviewers read it as soon as you save.");
    await expect(card(page).locator(".ai-text")).toHaveCount(0);                           // it stands once
    expect(await fits(page)).toEqual([]);
    await shot(page, "open");
    await field(page, "Text").fill("x".repeat(410));
    await expect(form(page)).toContainText("30 characters left");
    await field(page, "Text").fill("x".repeat(443));
    await expect(form(page)).toContainText("Too long to save. Take out 3 characters.");
    await expect(button(page, "Save")).toBeDisabled();
    await shot(page, "too-long");
    await field(page, "Text").fill(" \n");
    await expect(button(page, "Save")).toBeDisabled();
    await field(page, "Title").fill("Callers never heard of it");
    await field(page, "Text").fill("The caller of `uart_send` saw <b>success</b>.\n\nWhat it sent was lost.");
    await button(page, "Save").click();
    await expect(title(page)).toHaveText("Callers never heard of it");
    await expect(form(page)).toHaveCount(0);
    await expect(card(page).getByText("Edited by demo")).toBeVisible();
    await expect(card(page).locator(".sl-text code")).toHaveText("uart_send");
    await expect(card(page).locator(".sl-text")).toContainText("<b>success</b>");
    await expect(card(page).locator(".sl-text p")).toHaveCount(2);
    await expect(card(page).locator(".ai-text")).toHaveCount(0);
    expect(await fits(page)).toEqual([]);
    await shot(page, "saved");
    await open(ana, base, "");
    await expect(title(ana)).toHaveText("Callers never heard of it");
    await expect(card(ana).getByText("Edited by demo")).toBeVisible();
    await expect(dots(ana)).toHaveCount(0);
    await shot(ana, "reviewer");
    const { tag } = (await view(ana, base)).batches[0].issue!;
    expect((await ana.request.put(api(base, "/texts/B1/issue/words"), { data: { title: "Mine", text: "Mine.", tag } })).status()).toBe(403);
    await more(page, "Undo");
    await expect(title(page)).toHaveText(ISSUE);
    await expect(card(page).getByText("Edited by")).toHaveCount(0);
    await expect(card(page).locator(".ai-text")).toHaveCount(1);
  });

test("by the keys alone: open, edit, save, undo, and the keys stay where they came from", async ({ page }) => {
  const base = await draft(page);
  await open(page, base);
  await dots(page).focus();
  await page.keyboard.press("Enter");
  await expect(card(page).getByRole("menuitem", { name: EDIT })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(field(page, "Title")).toBeFocused();
  await expect(form(page)).not.toContainText("Reviewers read it");                         // nobody else has this review
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type("By the keys");
  await page.keyboard.press("Enter");                      // which saves nothing: it goes on to the text
  await expect(field(page, "Text")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(button(page, "Save")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText("By the keys");
  await expect.poll(() => holds(page)).toBe("More for this text");
  await page.keyboard.press("Enter");
  await page.keyboard.press("End");
  await expect(card(page).getByRole("menuitem", { name: "Undo" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText(ISSUE);
  await expect.poll(() => holds(page)).toBe("More for this text");
  await more(page, EDIT);
  await page.keyboard.type(" and more");
  await button(page, "Cancel").press("Enter");
  await expect(title(page)).toHaveText(ISSUE);
  await expect.poll(() => holds(page)).toBe("More for this text");
});

test("what isn't saved is kept, told of where drafts are, and gone once it is saved", async ({ page }) => {
  const base = await draft(page);
  await open(page, base);
  await more(page, EDIT);
  await button(page, "Save").click();                      // nothing was changed, so nothing is saved
  await expect(form(page)).toHaveCount(0);
  expect((await view(page, base)).batches[0].issue!.by).toBe("");
  await more(page, EDIT);
  await field(page, "Title").fill("Half an edit");
  await page.goto(`${base}?side=points#comments`);
  const told = page.locator(".sl-comments a", { hasText: "Half an edit" });
  await expect(told).toContainText("The issue, Long writes refused");
  await told.click();
  await expect(field(page, "Title")).toHaveValue("Half an edit");
  await expect(field(page, "Text")).toBeFocused();
  await next(page).click();
  await expect(page.locator(".sl-topic .sl-mark.unsent")).toHaveAttribute("title", "1 edit not sent");
  await page.goto(base);
  await page.getByRole("button", { name: "Share with reviewers" }).click();
  await expect(page.getByRole("group", { name: "Share it as it is?" })).toContainText("1 edit not sent");
  await open(page, base);
  await page.route("**/words", (r) => r.abort());
  await button(page, "Save").click();
  await expect(form(page).getByRole("alert")).toContainText("Nothing was lost; try again.");
  await expect(field(page, "Title")).toHaveValue("Half an edit");
  await page.unroute("**/words");
  await button(page, "Save").click();
  await expect(title(page)).toHaveText("Half an edit");
  await page.reload();
  await expect(card(page).getByText("Edited by demo")).toBeVisible();
  await expect(form(page)).toHaveCount(0);
});

for (const size of [DESK, PHONE])
  for (const deaf of [false, true])
    test(`a text from another window ${deaf ? "that this one never heard of" : "that comes meanwhile"} stands above the draft, and is replaced only when it was seen, at ${size.width}`, async ({ page, browser }) => {
      await page.setViewportSize(size);
      const base = await draft(page), other = await window2(browser), now = async () => (await view(page, base)).batches[0].issue!.title;
      if (deaf) await page.route("**/events?follow=true", (r) => r.abort());
      await open(page, base);
      await more(page, EDIT);
      await field(page, "Title").fill("From this window");
      await open(other, base);
      await more(other, EDIT);
      await field(other, "Title").fill("From the other one");
      await button(other, "Save").click();
      await expect(title(other)).toHaveText("From the other one");
      const theirs = form(page).locator(".sl-other");
      if (!deaf) {
        await expect(theirs).toContainText("From the other one", { timeout: 10_000 });
        await expect(field(page, "Title")).toBeFocused();
      } else await expect(theirs).toHaveCount(0);
      await button(page, "Save").click();                  // that it came isn't that they saw it
      await expect(form(page).getByRole("alert")).toHaveText("This text was changed meanwhile, in another window.");
      await expect(theirs).toContainText("edited by demo");
      await expect(theirs).toContainText("From the other one");
      await expect(field(page, "Title")).toHaveValue("From this window");
      expect(await now()).toBe("From the other one");
      expect(await fits(page)).toEqual([]);
      await expect(button(page, "Save")).toBeInViewport({ ratio: 1 });
      await shot(page, `meanwhile${deaf ? "-refused" : ""}`);
      if (deaf) await button(page, "Go on with mine").click();
      if (deaf) await expect(theirs).toHaveCount(0);
      await button(page, "Save").click();
      await expect(title(page)).toHaveText("From this window");
      expect(await now()).toBe("From this window");
      await more(page, "Undo");
      await expect(title(page)).toHaveText("From the other one");
    });

test("an explanation made anew leaves it in place, and its own text waits", async ({ page }) => {
  const base = await draft(page, true), { batches } = await view(page, base);
  const [{ n, p }] = batches.flatMap((b) => (b.points ?? []).filter((p) => p.kind === "reason" && p.about === "trigger").map((p) => ({ n: b.n, p })));
  await open(page, base, "?side=reviewers", n);
  await more(page, EDIT);
  await field(page, "Title").fill("My own words");
  await button(page, "Save").click();
  await expect(title(page)).toHaveText("My own words");
  expect((await page.request.put(api(base, `/reasons/${p.cl}`), { data: { point: p.key, about: p.about, text: "Support reported it.", was: p.sign } })).ok()).toBe(true);
  await expect.poll(async () => (await (await page.request.get(api(base, "/scenes"))).json()).texts.some((t: { ready: string }) => t.ready), { timeout: 90_000 }).toBe(true);
  await open(page, base, "?side=reviewers", n);
  await expect(title(page)).toHaveText("My own words");
  await expect(card(page).getByText("Edited by demo")).toBeVisible();
  await expect(card(page).locator(".sl-anew")).toContainText("A new text is ready.");
  await shot(page, "waits");
  await button(page, "Show it").click();
  await expect(title(page)).not.toHaveText("My own words");
  await more(page, "Undo");
  await expect(title(page)).toHaveText("My own words");
});

for (const size of [DESK, PHONE])
  test(`when the code was changed they can put theirs back, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await draft(page, true), sent: unknown[] = [];
    // the demo's changelists don't change, so the server's answer is given here; what it does with it: backend/tests/test_text_edits.py
    await page.route(/\/scenes$/, async (r) => { const res = await r.fetch(), j = await res.json(); Object.assign(j.texts.find((t: { batch: string; topic: string }) => t.batch === "B1" && t.topic === "issue"), { gone: "The code was changed, so your text was replaced.", mine: "m1" }); await r.fulfill({ response: res, json: j }); });
    await page.route("**/texts/B1/issue", (r) => { sent.push(r.request().postDataJSON()); return r.fulfill({ status: 409, json: { detail: "There is no text of yours to put back any more." } }); });
    await open(page, base);
    await expect(card(page).locator(".sl-anew")).toContainText("The code was changed, so your text was replaced.");
    expect(await fits(page)).toEqual([]);
    await shot(page, "replaced");
    await button(page, "Put mine back").click();
    await expect(card(page).locator(".sl-anew")).toContainText("There is no text of yours to put back any more.");
    expect(sent).toEqual([expect.objectContaining({ do: "mine", tag: "m1" })]);
  });
