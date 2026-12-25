import { type Browser, expect, type Page } from "@playwright/test";
import { expectNamed, login, PLAIN, sideways, startChanges, test } from "./helpers";

/** A review without AI (spec 2026-12-24-guided-read §4): its changelists, their files, each file's diff and the comments. */

const ALL = "101 102 103 104 105", LOGGER = "//fixture/service/logger.c";
test.use({ baseURL: PLAIN, viewport: { width: 1440, height: 900 } });

const files = (page: Page) => page.getByRole("region", { name: "Changed files" });
const diff = (page: Page, name: string) => page.getByRole("region", { name, exact: true });
const link = (page: Page, cl: number, name: string) => files(page).getByRole("listitem", { name: `CL ${cl}` }).getByRole("link", { name });
const addressOf = (base: string, depot: string, cl: number) => `${base}?${new URLSearchParams({ file: depot, cl: String(cl) })}`;
const rid = (base: string) => base.split("/")[2];

async function signedIn(browser: Browser, user: string): Promise<Page> {
  const page = await (await browser.newContext({ baseURL: PLAIN, viewport: { width: 1440, height: 900 } })).newPage();
  await login(page, user);
  return page;
}

/** Posts a comment through the API, as an earlier run's pages did. */
async function post(page: Page, base: string, anchor_kind: string, anchor: object, body: string) {
  const res = await page.request.post(`/api/reviews/${rid(base)}/comments`, { data: { body, anchor_kind, anchor } });
  expect(res.ok()).toBe(true);
}

/** Serves the review as one whose ingest ended as `status`, saying `message`. */
async function ingestSays(page: Page, base: string, status: "failed" | "degraded", message: string) {
  await page.route(`**/api/reviews/${rid(base)}`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    j.review.status = status;
    j.stages = j.stages.map((s: { name: string }) => (s.name === "ingest" ? { ...s, status, message } : s));
    await route.fulfill({ response: res, json: j });
  });
}

test("without AI a review is its changelists, files and comments", async ({ page }) => {
  await startChanges(page, "101 102 103 104 105");
  const nav = page.getByRole("region", { name: "Changed files" });
  await expect(nav.getByRole("heading")).toHaveText(["CL 101", "CL 102", "CL 103", "CL 104", "CL 105"]);
  await expect(nav.getByRole("link")).toHaveCount(9);
  await expect(page.getByText("0 of 9 file diffs viewed")).toBeVisible();
  await expect(page.getByRole("region", { name: "driver/uart.c in CL 101" })).toContainText("return -2;");
  for (const word of [/\bthread [A-Z]\b/i, /\bstor(y|ies)\b/i, /\bhazard/i, /\bflows?\b/i, /\bfinding/i, /walk.?through/i])
    await expect(page.locator("main")).not.toContainText(word);
  await expect(page.locator("main")).toContainText("5 changelists, 7 files under //fixture/. Click any line to comment.");
  await expect(link(page, 101, "driver/uart.c")).toContainText("+9 −1");
  await expect(nav).toContainText("uart: count tx stats and report overflow");
  await nav.getByText("Swarm", { exact: true }).first().click();
  await expect(nav.getByRole("region", { name: "Swarm" })).toContainText("No Swarm review.");
  await expectNamed(page);
});

test("a line comment, its reply and Resolve work and survive a reload", async ({ page }) => {
  await startChanges(page, ALL);
  const uart = diff(page, "driver/uart.c in CL 101");
  await uart.locator(".bd-ln.a", { hasText: "return -2;" }).click();
  const thread = uart.locator(".bd-thread");
  await thread.getByPlaceholder("Leave a comment…").fill("Why two?");
  await thread.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread.locator(".comment-body")).toHaveText(["Why two?"]);
  await thread.getByPlaceholder("Reply…").fill("The driver's own code.");
  await thread.getByRole("button", { name: "Reply" }).click();
  await expect(thread.locator(".comment-body")).toHaveText(["Why two?", "The driver's own code."]);
  await thread.getByRole("button", { name: "Resolve" }).click();
  await expect(thread.getByRole("button", { name: "Reopen" })).toBeVisible();
  await page.reload();
  await expect(thread.locator(".comment-body")).toHaveText(["Why two?", "The driver's own code."]);
  await expect(thread.getByRole("button", { name: "Reopen" })).toBeVisible();
});

test("a comment on a file is made on the CL it was written on", async ({ page }) => {
  const base = await startChanges(page, ALL);
  await link(page, 105, "service/logger.c").click();
  const at105 = diff(page, "service/logger.c in CL 105");
  await at105.getByRole("button", { name: "Comment on this file" }).click();
  await at105.getByPlaceholder("Leave a comment…").fill("Say why in the header.");
  await at105.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(at105.locator(".comment-body")).toHaveText("Say why in the header.");
  const saved = await (await page.request.get(`/api/reviews/${rid(base)}/comments`)).json();
  expect(saved.map((c: { anchor: unknown }) => c.anchor)).toEqual([{ path: LOGGER, cl: 105 }]);
  await link(page, 103, "service/logger.c").click();
  await expect(diff(page, "service/logger.c in CL 103")).toContainText("lg->level = 1");
  await expect(page.locator(".comment-body")).toHaveCount(0);
});

test("Viewed ticks the file for this reader alone and goes to the next one", async ({ page, browser }) => {
  const base = await startChanges(page, ALL);
  await diff(page, "driver/uart.c in CL 101").getByRole("checkbox", { name: "Viewed" }).click();
  await expect(files(page).locator("[aria-current]")).toContainText("driver/uart.h");
  await expect(page.getByText("1 of 9 file diffs viewed")).toBeVisible();
  await expect(link(page, 101, "driver/uart.c").getByRole("img", { name: "viewed" })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "Viewed" })).not.toBeChecked();

  await page.goBack();                                        // unticking stays on the file
  await diff(page, "driver/uart.c in CL 101").getByRole("checkbox", { name: "Viewed" }).click();
  await expect(page.getByText("0 of 9 file diffs viewed")).toBeVisible();
  await expect(diff(page, "driver/uart.c in CL 101")).toBeVisible();
  await page.getByRole("checkbox", { name: "Viewed" }).click();
  await expect(page.getByText("1 of 9 file diffs viewed")).toBeVisible();

  const other = await signedIn(browser, "bob");
  await other.goto(base);
  await expect(other.getByText("0 of 9 file diffs viewed")).toBeVisible();
  await expect(other.getByRole("button", { name: "Re-run" })).toHaveCount(0);      // the owner's
  await other.context().close();
});

test("a file two CLs change shows each CL's own diff, and the address holds which", async ({ page }) => {
  const base = await startChanges(page, ALL);
  await link(page, 103, "service/logger.c").click();
  await expect(diff(page, "service/logger.c in CL 103").locator(".bd-ln.a")).toContainText(["lg->level = 1"]);
  await link(page, 105, "service/logger.c").click();
  const at105 = diff(page, "service/logger.c in CL 105");
  await expect(at105.locator(".bd-ln.a")).toContainText(["2"]);
  await expect(at105.locator(".bd-ln.d")).toContainText(["1"]);
  await expect(page).toHaveURL(addressOf(base, LOGGER, 105));
  await page.reload();
  await expect(at105.locator(".bd-ln.d")).toHaveCount(1);
  await page.goBack();
  await expect(diff(page, "service/logger.c in CL 103")).toBeVisible();
  for (const [depot, cl] of [["//fixture/none.c", 105], [LOGGER, 101], [LOGGER, 9]] as const) {
    await page.goto(addressOf(base, depot, cl));
    await expect(diff(page, "driver/uart.c in CL 101")).toBeVisible();
  }
  await page.goto(`${base}/s/S1`);                            // an address from a run with AI
  await expect(diff(page, "driver/uart.c in CL 101")).toContainText("return -2;");
});

test("a thread on a folded line opens the fold, and one on no line of the diff is listed under it", async ({ page }) => {
  const base = await startChanges(page, ALL);
  const uart = "//fixture/driver/uart.c";
  await post(page, base, "line", { path: uart, side: "new", line: 1, cl: 101 }, "On the first line");
  await post(page, base, "line", { path: uart, side: "new", line: 999, cl: 101 }, "Past the end");
  await page.reload();
  const view = diff(page, "driver/uart.c in CL 101");
  await expect(view.locator('[data-n="1"]')).toBeVisible();
  await expect(view.locator(".bd-thread")).toContainText("On the first line");
  await expect(view.getByRole("region", { name: "Comments on lines this diff doesn't show" })).toContainText(/on line 999[\s\S]*Past the end/);
});

test("comments on the whole review, and on what the page doesn't show, are at the end", async ({ page }) => {
  const base = await startChanges(page, ALL);
  await post(page, base, "story", { id: "S1" }, "This one worries me");
  await page.reload();
  const whole = page.getByRole("region", { name: "Comments on the whole review" });
  await expect(whole).toContainText(/Comments on other things[\s\S]*on a story[\s\S]*This one worries me/);
  await whole.getByPlaceholder("Leave a comment…").fill("Ship it");
  await whole.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(whole.locator(".comment-body")).toHaveText(["Ship it", "This one worries me"]);
});

test("a failed ingest says why, over the files already stored, and the owner can run it again", async ({ page }) => {
  const base = await startChanges(page, ALL);
  await ingestSays(page, base, "failed", "P4Error: the server is away");
  await page.reload();
  await expect(page.getByRole("alert")).toContainText("P4Error: the server is away");
  await expect(files(page).getByRole("link")).toHaveCount(9);
  await page.route(`**/api/reviews/${rid(base)}/rerun`, (r) => r.fulfill({ status: 409, json: { detail: "the workspace isn't ready" } }));
  await page.getByRole("button", { name: "Re-run" }).click();
  await expect(page.getByText("the workspace isn't ready")).toBeVisible();
  await page.unrouteAll();
  await ingestSays(page, base, "degraded", "7 file(s); 1 file warning(s): a.bin: content unavailable");
  await page.reload();
  await expect(page.locator(".banner.warn")).toContainText("a.bin: content unavailable");
});

test("while the changelists are read the page says so, and lists the files as soon as it can", async ({ page }) => {
  const base = await startChanges(page, ALL);
  let ingest = "running";
  await page.route(`**/api/reviews/${rid(base)}/events`, async (route) => {
    const j = await (await page.request.get(`/api/reviews/${rid(base)}`)).json();
    ingest = "ok";
    j.stages = j.stages.map((s: { name: string }) => ({ ...s, status: s.name === "ingest" ? "ok" : "running" }));
    await route.fulfill({ contentType: "text/event-stream", body: `data: ${JSON.stringify({ review: { ...j.review, status: "running" }, stages: j.stages })}\n\n` });
  });
  await page.route(`**/api/reviews/${rid(base)}`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    j.review.status = "running";
    j.stages = j.stages.map((s: { name: string }) => ({ ...s, status: s.name === "ingest" ? ingest : "running" }));
    await route.fulfill({ response: res, json: j });
  });
  await page.goto(base);
  await expect(page.getByText("Reading the changelists…")).toBeVisible();
  await expect(files(page).getByRole("link")).toHaveCount(9);
  await expect(page.getByRole("button", { name: "Re-run" })).toBeDisabled();
});

test("a file that can't be loaded says so, and Retry asks again", async ({ page }) => {
  const base = await startChanges(page, ALL);
  await page.route(`**/api/reviews/${rid(base)}/file?**`, (r) => r.fulfill({ status: 500, json: { detail: "the store is locked" } }));
  await page.reload();
  const uart = diff(page, "driver/uart.c in CL 101");
  await expect(uart.getByRole("alert")).toHaveText("the store is locked");
  await page.unrouteAll();
  await uart.getByRole("button", { name: "Retry" }).click();
  await expect(uart).toContainText("return -2;");
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the files come first, picking one goes to its diff, and nothing scrolls sideways", async ({ page }) => {
    await startChanges(page, ALL);
    const nav = (await files(page).boundingBox())!, uart = diff(page, "driver/uart.c in CL 101");
    await expect(uart).toContainText("return -2;");
    expect(nav.y + nav.height).toBeLessThanOrEqual((await uart.boundingBox())!.y);
    expect(await sideways(page)).toBe(0);
    await link(page, 105, "service/logger.c").click();
    const at105 = diff(page, "service/logger.c in CL 105");
    await expect(at105.locator(".bd-ln.d")).toBeInViewport();
    expect((await at105.boundingBox())!.y).toBeLessThan(200);
    await at105.locator(".bd-ln.a").click();
    await expect(at105.getByPlaceholder("Leave a comment…")).toBeVisible();
    expect(await sideways(page)).toBe(0);
    await expectNamed(page);
  });
});
