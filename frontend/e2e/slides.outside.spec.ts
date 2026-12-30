/** What a reviewer does with a batch (spec 2026-12-27-issue-then-solution §4): a function of the call stack that nobody changed opens where the code is, all of one's
 * comments are counted and led to, and a batch is found as it was left. */
import { expect, type Page } from "@playwright/test";
import { GUIDED } from "./helpers";
import { asksWho, bare, change, code, file, fits, forget, inView, known, marked, moment, next, review, SHORTS, slides, stack, tabs, test, theme, topic } from "./slides.helpers";

const DESK = { width: 1440, height: 900 }, PHONE = { width: 390, height: 844 }, SMALL = { width: 1280, height: 720 };
test.use({ baseURL: GUIDED, viewport: DESK });
declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.OUTSIDE_SHOTS;
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  await page.mouse.move(2, 2);
  for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${name}-${page.viewportSize()!.width}-${t}.png` }); }
  await theme(page, "light");
}
const part = async (page: Page, name: string) => { if (page.viewportSize()!.width < 800) await page.locator(".sl-parts").getByRole("button", { name }).click(); };
const START = { name: "main", path: "app/main.c", line: 3, lines: 1 }, FLUSH = { name: "logger_flush", path: "service/logger.c", line: 21, lines: 1 }, GONE = { name: "cmd_init", path: "tool/init.c", line: 4, lines: 1 }, OUT = { name: "Something", path: "", line: 0, lines: 1 };
const callers = (page: Page, all: object[]) => known(page, (f) => Object.assign(f, { callers: all, more: 0, others: false, way: [], goes_on: false }));

for (const size of [DESK, SMALL, PHONE])
  test(`a caller outside the change opens beside the topic, at its line, with the way back, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    await callers(page, [START, FLUSH]);
    await slides(page, bare);
    await page.goto(`${await review(page, "ana")}/b/1`);
    await part(page, "Animation");
    await moment(page, 2).click();
    await part(page, "Code");
    const who = page.locator(".sl-who"), url = page.url();
    for (const [name, path, key, note] of [["main", START.path, "app/main.c|new|3", "not changed in this review"], ["logger_flush", FLUSH.path, "", "not changed in this batch"]] as const) {
      await asksWho(page).click();
      await who.getByRole("button", { name: new RegExp(`^${name}`) }).click();
      await expect(file(page, path)).toContainText(note);
      await expect.poll(() => inView(page, "marked")).toBe(true);
      if (key) {                                           // a file that nobody changed is there to read: nothing can be said on it
        await expect(marked(page).first()).toHaveAttribute("data-key", key);
        await marked(page).first().click();
        await expect(file(page, path).locator("textarea")).toHaveCount(0);
        await expect(file(page, path).getByRole("button", { name: /Ask AI|^Comment on/ })).toHaveCount(0);
      }
      expect(page.url()).toBe(url);
      expect(await fits(page)).toEqual([]);
      await shot(page, `visit-${name}`);
      await change(page).getByRole("button", { name: /^Back to uart\.c:/ }).click();
      await expect(marked(page)).toHaveCount(0);
      await expect.poll(() => inView(page)).toBe(true);
    }
  });

test("what can't be opened doesn't look as if it could, from the moment that is known", async ({ page }) => {
  await callers(page, [START, OUT, GONE]);
  await slides(page, bare);
  await page.goto(`${await review(page, "ana")}/b/1`);
  await moment(page, 2).click();
  await asksWho(page).click();
  const who = page.locator(".sl-who"), look = (name: string) => who.locator(".sl-frame", { hasText: name }).evaluate((e) => [e.tagName, getComputedStyle(e).borderStyle, getComputedStyle(e).cursor]);
  expect([await look("main"), (await look("Something")).slice(0, 2)]).toEqual([["BUTTON", "solid", "pointer"], ["SPAN", "dashed"]]);
  await who.getByRole("button", { name: /^cmd_init/ }).click();
  await expect(file(page, GONE.path)).toContainText("Its text couldn’t be loaded");
  await change(page).getByRole("button", { name: /^Back to/ }).click();
  await asksWho(page).click();
  expect((await look("cmd_init")).slice(0, 2)).toEqual(["SPAN", "dashed"]);
  await shot(page, "no-way");
});

for (const size of [DESK, PHONE])
  test(`the list of the code has the way to what the change reaches, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto(`${await review(page, "ana")}/b/3`);
    await part(page, "Code");
    await change(page).locator(".sl-filesb").click();
    const to = change(page).getByRole("button", { name: /^Code this change reaches: \d+ places?$/ });
    await expect(to).toBeInViewport({ ratio: 1 });
    await shot(page, "list");
    await to.click();
    const reached = change(page).locator(".sl-reached");
    await expect(reached.locator(".gd-line").first()).toBeVisible();
    const [a, b] = [(await reached.boundingBox())!, (await code(page).boundingBox())!];
    expect(a.y).toBeLessThan(b.y + b.height - 60);
    expect(await fits(page)).toEqual([]);
    await shot(page, "reached");
  });

for (const size of [DESK, PHONE])
  test(`all that one has said on a batch is counted, and each press leads to the next, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await review(page, "ana"), api = base.replace("/r/", "/api/reviews/");
    const key = (await (await page.request.get(`${api}/slides`)).json()).batches[0].key;
    const say = async (kind: string, anchor: object, body: string, parent_id: number | null = null) => { const r = await page.request.post(`${api}/comments`, { data: { body, anchor_kind: kind, anchor, parent_id } }); expect(r.ok()).toBe(true); return (await r.json()).id as number; };
    try {
      await say("batch", { key, title: SHORTS[0], text: "The issue" }, "On the issue.");
      const one = await say("batch", { key, title: SHORTS[0], text: "The solution" }, "On the solution.");
      await say("batch", { key, title: SHORTS[0], text: "The solution" }, "And one more.", one);
      await page.goto(`${base}/b/1`);
      const mine = page.locator(".sl-topic.open").getByRole("button", { name: "Your 3 comments" }), places = new Set<string>();
      for (let i = 0; i < 3; i++) { await mine.click(); await expect(page).toHaveURL(/#comment-\d+$/); places.add(new URL(page.url()).hash); }
      expect(places.size).toBe(3);
      await expect(mine).toBeVisible();
    } finally { await forget(page); }
  });

test("a batch opens at the topic one was at, by its tab and from the overview", async ({ page }) => {
  const base = await review(page, "ana");
  await page.goto(base);
  await tabs(page).getByRole("link", { name: SHORTS[0] }).click();
  await expect(page).toHaveURL(/\/b\/1$/);
  const first = await topic(page).textContent();
  await next(page).click();
  await expect(topic(page)).not.toHaveText(first!);
  const was = await topic(page).textContent();
  await tabs(page).getByRole("link", { name: SHORTS[1] }).click();
  await expect(topic(page)).not.toHaveText(was!);
  await tabs(page).getByRole("link", { name: SHORTS[0] }).click();
  await expect(topic(page)).toHaveText(was!);
  await expect(page).toHaveURL(/\/b\/1#solution$/);
  await tabs(page).getByRole("link", { name: "Overview" }).click();
  await page.locator(".sl-list").getByRole("link", { name: new RegExp(SHORTS[0]) }).first().click();
  await expect(topic(page)).toHaveText(was!);
});

test("with every batch reviewed a batch leads back to the overview, not to another that is done", async ({ page }) => {
  const base = await review(page, "ana"), api = base.replace("/r/", "/api/reviews/"), { batches } = await (await page.request.get(`${api}/slides`)).json();
  try {
    for (const b of batches) expect((await page.request.put(`${api}/ticks/batch/${b.key}`)).ok()).toBe(true);
    await page.goto(`${base}/b/1`);
    await expect(next(page)).toHaveAccessibleName(/^Next: the solution/);
    await next(page).click();
    await expect(next(page)).toHaveAccessibleName(/^Back to the overview/);
    await next(page).click();
    expect(new URL(page.url()).pathname).toBe(base);
  } finally { for (const b of batches) await page.request.delete(`${api}/ticks/batch/${b.key}`); }
});

test("the keys are listed where they are switched on and off", async ({ page }) => {
  for (const size of [DESK, PHONE]) {
    await page.setViewportSize(size);
    await page.goto(`${await review(page, "ana")}/b/1`);
    await page.getByRole("button", { name: /^Review menu/ }).click();
    await expect(page.locator(".rm-keys")).toHaveText("← → Back and NextSpace plays or pausesJ K next step, step beforeC comments on the line");
    await expect(page.getByRole("menuitemcheckbox", { name: "Single-key shortcuts" })).toHaveAccessibleDescription(/plays or pauses/);
    await shot(page, "keys");
  }
});

test("the overview says once which changelists it is about, when the title does", async ({ page }) => {
  let title = "Uploads, changelists 101 to 105";
  await page.route(/\/api\/reviews\/\d+$/, async (r) => { const res = await r.fetch(), j = await res.json(); j.review.title = title; await r.fulfill({ response: res, json: j }); });
  const base = await review(page, "ana");
  await page.goto(base);
  await expect(page.locator(".sl-about")).toContainText("Uploads, changelists 101 to 105, in four batches");
  title = "Uploads";
  await page.reload();
  await expect(page.locator(".sl-about")).toContainText(/Uploads, .*101 to 105, in four batches/);
  await expect(stack(page)).toHaveCount(0);
});
