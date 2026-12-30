/** What a creator promised, the order they are led in, and the two sides of their review (spec 2026-12-27-issue-then-solution §5): a promise is not a thing done,
 * and what reviewers see can't be taken for one's own points. */
import { expect, type Page } from "@playwright/test";
import type { Point, SlidesView } from "../src/slides/types";
import { GUIDED, login, seen } from "./helpers";
import { back, fits, next, SHORTS, slides, tabs, test, theme } from "./slides.helpers";

const DESK = { width: 1440, height: 900 }, PHONE = { width: 390, height: 844 }, SMALL = { width: 1280, height: 720 };
test.use({ baseURL: GUIDED, viewport: DESK });
declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.SIDES_SHOTS;
const api = (base: string, what = "") => `/api${base.replace("/r/", "/reviews/")}${what}`;
async function draft(page: Page): Promise<string> {
  await login(page);
  const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "" } }), base = `/r/${(await res.json()).id}`;
  await expect.poll(async () => (await (await page.request.get(api(base))).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true });
  return base;
}
const view = async (page: Page, base: string): Promise<SlidesView> => (await page.request.get(api(base, "/slides"))).json();
const settle = async (page: Page, base: string, p: Point, state: string) => expect((await page.request.put(api(base, `/points/${p.key}`), { data: { state, text: "" } })).ok()).toBe(true);
const card = (page: Page) => page.locator(".sl-card"), press = (page: Page, name: string) => card(page).getByRole("button", { name, exact: true }), title = (page: Page) => card(page).locator("header b");
const items = (page: Page) => page.getByRole("list", { name: "To settle in this batch" }).getByRole("button"), head = (page: Page) => page.locator("#sl-list");
const share = (page: Page) => page.getByRole("button", { name: "Share with reviewers" }), asks = (page: Page) => page.getByRole("group", { name: "Share it as it is?" });
const struck = (page: Page, i: number) => items(page).nth(i).evaluate((e) => [e, ...e.querySelectorAll("*")].some((x) => getComputedStyle(x).textDecorationLine.includes("line-through")));
/** A point to fix stands last in the last batch. */
const toFix = (state: () => string) => (v: SlidesView) => {
  const last = v.batches.at(-1)!, p = v.batches[0].points?.[0];
  if (v.role === "creator" && p) last.points = [...last.points!, { ...p, kind: "fix", key: "point-00000000000000000009", title: "A flush can be lost", state: state() as Point["state"] }];
};
async function shot(page: Page, name: string) {
  if (!SHOTS) return;
  await page.mouse.move(2, 2);
  for (const t of ["light", "dark"] as const) { await theme(page, t); await page.screenshot({ path: `${SHOTS}/${name}-${page.viewportSize()!.width}-${t}.png` }); }
  await theme(page, "light");
}

for (const size of [DESK, SMALL, PHONE])
  test(`what they said they'd fix stays to be done: it isn't struck through, and is counted wherever the rest is, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await draft(page), phone = size.width < 800;
    await page.goto(`${base}/b/1`);
    await press(page, "I’ll fix it").click();
    await expect(card(page).locator(".sl-became")).toHaveText("You’ll fix it");
    await seen(page);
    await next(page).click();
    await press(page, "Nothing to add").click();
    await expect(card(page).locator(".sl-became")).toHaveText("Nothing to add");
    if (!phone) expect([await struck(page, 0), await struck(page, 1)]).toEqual([false, true]);
    await expect(tabs(page).getByRole("link").nth(1)).toHaveAttribute("title", /1 to fix/);
    expect(await fits(page)).toEqual([]);
    await shot(page, "promise-batch");
    await page.goto(base);
    await expect(head(page)).toHaveText("4 reasons missing, 1 to fix");
    expect(await fits(page)).toEqual([]);
    await shot(page, "promise-overview");
    await share(page).click();
    await expect(asks(page)).toContainText("Still open: 4 reasons missing. 1 you said you’d fix. Reviewers won’t see any of it. Share anyway?");
    expect(await fits(page)).toEqual([]);
    await shot(page, "promise-share");
  });

test("a promise alone asks before sharing only at a point to fix, and nothing is open for it", async ({ page }) => {
  const base = await draft(page), all = (await view(page, base)).batches.flatMap((b) => b.points!);
  for (const p of all) await settle(page, base, p, p.kind === "check" ? "fixing" : "fine");
  await slides(page, toFix(() => "fixing"));
  await page.goto(base);
  await expect(head(page)).toHaveText(/^2 to fix$/);
  await share(page).click();
  await expect(asks(page).locator("p")).toHaveText("2 you said you’d fix. Reviewers won’t see any of it. Share anyway?");
  await page.unrouteAll();
  await page.goto("about:blank");
  await page.goto(base);
  await expect(head(page)).toHaveText("1 to fix");
  await share(page).click();                                // a check that they said they'd fix asks nothing by itself
  await expect(share(page)).toHaveCount(0);
  expect((await (await page.request.get(api(base))).json()).review.shared_at).not.toBeNull();
});

test("Start and Continue lead to what is to fix first, wherever it stands, and Next skips nothing from there", async ({ page }) => {
  const base = await draft(page);
  await slides(page, toFix(() => "open"));
  await page.goto(base);
  await expect(next(page)).toHaveText(new RegExp(`Start with\\s*${SHORTS[3]}`));
  await next(page).click();
  await expect(title(page)).toHaveText("A flush can be lost");
  for (let i = 0; i < 12 && !new URL(page.url()).pathname.endsWith(base); i++) await next(page).click();           // all that wasn't read comes, then the overview
  await expect(head(page)).toBeVisible();
  await expect(page.locator(".sl-items")).toHaveCount(0);
});

for (const size of [DESK, SMALL, PHONE])
  test(`what reviewers see is marked as that, and Your points leads back to the point one came from, at ${size.width}`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await draft(page), phone = size.width < 800, mark = page.locator(".sl-theirs");
    await page.goto(`${base}/b/2`);
    await next(page).click();
    await expect(title(page)).toContainText("CL 104");
    const was = await title(page).textContent(), spot = new URL(page.url()).hash;
    expect(spot).toMatch(/^#point-/);
    await expect(mark).toHaveCount(0);
    await page.getByRole("link", { name: "What reviewers see" }).click();
    await expect(mark).toBeInViewport({ ratio: 1 });
    const at = await mark.boundingBox();
    await shot(page, "theirs");
    expect(await fits(page)).toEqual([]);
    await expect(page.locator("main")).not.toContainText(/Looks good|Does this solve the issue/);
    await next(page).click();
    expect(await mark.boundingBox(), "steady").toEqual(at);
    await back(page).click();
    await page.getByRole("link", { name: "Your points" }).click();
    await expect(title(page)).toHaveText(was!);
    expect(new URL(page.url()).hash).toBe(spot);
    if (!phone) { await page.reload(); await expect(title(page)).toHaveText(was!); }
  });

test("a visit to what reviewers see by Go to it is only that: the overview and the tabs are one's own again, and so is the next visit", async ({ page }) => {
  const base = await draft(page);
  await slides(page, (v) => { const p = v.batches[0].points?.[0]; if (p) Object.assign(p, { reads: [{ of: "animation", text: "All went well." }] }); });
  for (const to of ["Overview", SHORTS[1]]) {
    await page.goto(`${base}/b/1`);
    await card(page).getByRole("link", { name: "Go to it" }).click();
    await expect(page.locator(".sl-theirs")).toBeVisible();
    await tabs(page).getByRole("link", { name: to }).click();
    await expect(page.locator(".sl-theirs")).toHaveCount(0);
    await expect(to === "Overview" ? head(page) : card(page)).toBeVisible();
  }
  await page.goto(`${base}/b/1`);
  await card(page).getByRole("link", { name: "Go to it" }).click();
  await expect(page.locator(".sl-theirs")).toBeVisible();
  await page.goto(base);
  await expect(page.locator(".sl-theirs")).toHaveCount(0);
  await expect(head(page)).toContainText("to check");
});
