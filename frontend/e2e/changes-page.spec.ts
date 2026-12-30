import { type Browser, expect, type Page } from "@playwright/test";
import { expectNamed, login, PLAIN, railReady, reviewMenu, sideways, startChanges, startReview, test } from "./helpers";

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

test("the start form promises the changes, with no design context box, and the finished row has no risk", async ({ page }) => {
  await login(page);
  const form = page.locator(".rv-hello form"), title = "plain row without a risk";
  await expect(form.locator(".hint").last()).toHaveText("The changes open as soon as they are read.");
  await expect(form.getByLabel("Design context (optional)")).toHaveCount(0);
  await form.getByLabel("Changelists (shelved or submitted)").fill("101 102");
  await expect(form).toContainText("Will review: 101, 102");
  await form.getByLabel("Title (optional)").fill(title);
  await form.getByRole("button", { name: "Start review" }).click();
  await expect(files(page).getByRole("link").first()).toBeVisible({ timeout: 60_000 });
  await page.goto("/");
  const row = page.locator(".rv-list .rv-row", { hasText: title }).first();
  await expect(row.locator(".rv-status")).toHaveText("done", { timeout: 60_000 });
  await expect(row.locator(".rv-risk, .rv-headline")).toHaveCount(0);
});

test("a line comment, its reply and Resolve work and survive a reload", async ({ page }) => {
  await startChanges(page, ALL);
  const uart = diff(page, "driver/uart.c in CL 101");
  await uart.locator(".bd-ln.a", { hasText: "return -2;" }).click();
  const thread = uart.locator(".bd-thread");
  await thread.getByPlaceholder("Leave a comment…").fill("Why two?");
  await thread.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread.locator(".comment-body")).toHaveText(["Why two?"]);
  await thread.getByRole("button", { name: "Reply" }).click();
  await thread.getByPlaceholder("Reply…").fill("The driver's own code.");
  await thread.getByRole("button", { name: "Reply" }).click();
  await expect(thread.locator(".comment-body")).toHaveText(["Why two?", "The driver's own code."]);
  await thread.getByRole("button", { name: "Resolve" }).click();
  await expect(thread.getByRole("button", { name: "Reopen" })).toBeVisible();
  await page.reload();
  await expect(thread.locator(".comment-body")).toHaveCount(0);                   // a line, until it is asked for
  await thread.getByRole("button", { name: "Resolved: demo, Why two?" }).click();
  await expect(thread.locator(".comment-body")).toHaveText(["Why two?", "The driver's own code."]);
  await expect(thread.getByRole("button", { name: "Reopen" })).toBeVisible();
});

test("a comment with an answer that came since is deleted only when that was asked", async ({ page }) => {
  const base = await startChanges(page, ALL), uart = diff(page, "driver/uart.c in CL 101");
  await uart.locator(".bd-ln.a", { hasText: "return -2;" }).click();
  const thread = uart.locator(".bd-thread");
  await thread.getByPlaceholder("Leave a comment…").fill("Mine.");
  await thread.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(thread.locator(".comment-body")).toHaveText(["Mine."]);
  const { id, anchor_kind, anchor } = (await (await page.request.get(`/api/reviews/${rid(base)}/comments`)).json()).find((c: { body: string }) => c.body === "Mine.");
  await page.request.post(`/api/reviews/${rid(base)}/comments`, { data: { body: "Look here first.", anchor_kind, anchor, parent_id: id } });
  await thread.getByRole("button", { name: "delete", exact: true }).click();
  const asks = thread.getByRole("group", { name: "Delete this and 1 answer?" });
  await expect(asks).toBeVisible();                                                // nothing went: it is asked with the answer in sight
  await expect(thread.locator(".comment-body")).toHaveText(["Mine.", "Look here first."]);
  await asks.getByRole("button", { name: "Delete" }).click();
  await expect(thread.locator(".comment-body")).toHaveCount(0);
  await expect(thread.getByPlaceholder("Leave a comment…")).toBeFocused();             // the last one: its box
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

test("the list and the header say how many comments there are, and how many are open", async ({ page }) => {
  const base = await startChanges(page, ALL), head = page.locator(".ch-head");
  await expect(files(page).locator(".ch-said")).toHaveCount(0);
  await expect(head).not.toContainText("comment");
  await post(page, base, "line", { path: LOGGER, side: "new", line: 7, cl: 105 }, "Why two?");
  await post(page, base, "file", { path: LOGGER, cl: 105 }, "Say why in the header.");
  await post(page, base, "line", { path: LOGGER, side: "old", line: 3 }, "On the diff of all CLs");         // shows on the first CL's
  await post(page, base, "review", {}, "Ship it");
  await post(page, base, "story", { id: "S1" }, "This one worries me");
  await page.reload();
  await expect(link(page, 105, "service/logger.c").locator(".ch-said")).toHaveText("2 comments");
  await expect(link(page, 103, "service/logger.c").locator(".ch-said")).toHaveText("1 comment");
  await expect(files(page).locator(".ch-said")).toHaveCount(2);
  await expect(head).toContainText("5 comments, 5 open");
  await link(page, 105, "service/logger.c").click();
  await diff(page, "service/logger.c in CL 105").locator(".bd-thread").getByRole("button", { name: "Resolve" }).click();
  await expect(link(page, 105, "service/logger.c").locator(".ch-said")).toHaveText("2 comments, 1 open");
  await expect(head).toContainText("5 comments, 4 open");
});

test("an address from a run with AI opens the file it names", async ({ page }) => {
  const base = await startChanges(page, ALL), open = (q: Record<string, string>) => `?${new URLSearchParams(q)}`;
  for (const [address, cl] of [[open({ open: `file:${LOGGER}:7` }), 105], [open({ open: `file:${LOGGER}`, cl: "103" }), 103],
    [`/s/S1${open({ open: `file:${LOGGER}:7`, cl: "all" })}`, 105], [`/cl/104${open({ open: `file:${LOGGER}` })}`, 104]] as const) {
    await page.goto(base + address);
    await expect(diff(page, `service/logger.c in CL ${cl}`)).toBeVisible();
    await expect(files(page).locator("[aria-current]")).toContainText("service/logger.c");
  }
});

test("side by side, a comment on a removed line stays under it, told from the new line's", async ({ page }) => {
  const base = await startChanges(page, ALL);
  await post(page, base, "line", { path: LOGGER, side: "old", line: 7, cl: 105 }, "One was right");
  await page.goto(addressOf(base, LOGGER, 105));
  const at105 = diff(page, "service/logger.c in CL 105"), thread = at105.locator(".bd-thread");
  await expect(thread).toContainText("One was right");
  await expect(thread).not.toContainText("on old line 7");
  await at105.getByRole("button", { name: "Side by side" }).click();
  await expect(thread).toContainText(/on old line 7[\s\S]*One was right/);
  await expect(at105.getByRole("region", { name: "Comments on lines this diff doesn't show" })).toHaveCount(0);
});

/** Serves the review with `edit` applied. */
async function editReview(page: Page, base: string, edit: (j: any) => void) {
  await page.route(`**/api/reviews/${rid(base)}`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    edit(j);
    await route.fulfill({ response: res, json: j });
  });
}

test("each changelist says who wrote it and its status, and a long description is cut until asked for", async ({ page }) => {
  const base = await startChanges(page, ALL), list = files(page);
  await expect(list.getByRole("listitem", { name: "CL 101", exact: true }).locator(".ch-by")).toHaveText("fixture · submitted");
  await expect(list.getByRole("button", { name: "more" })).toHaveCount(0);
  await editReview(page, base, (j) => {
    const [a, b, c] = j.cls;
    Object.assign(a, { user: "amy", status: "pending", description: `uart: count\n\n${Array.from({ length: 12 }, (_, i) => `Reason ${i + 1}.`).join("\n")}` });
    Object.assign(b, { user: null, description: "uart: flags\n\nOne line more." });
    Object.assign(c, { description: "logger: level" });
  });
  await page.reload();
  const first = list.getByRole("listitem", { name: "CL 101", exact: true }), desc = first.locator(".ch-desc");
  await expect(first.locator(".ch-by")).toHaveText("amy · pending");
  await expect(first.getByRole("heading")).toHaveText("CL 101");
  await expect(list.getByRole("listitem", { name: "CL 102", exact: true }).locator(".ch-by")).toHaveText("submitted");
  await expect(list.getByRole("button", { name: "more" })).toHaveCount(1);
  const cut = (await desc.boundingBox())!.height;
  expect(cut).toBeGreaterThan(60);
  expect(cut).toBeLessThan(90);
  await first.getByRole("button", { name: "more" }).click();
  expect((await desc.boundingBox())!.height).toBeGreaterThan(2 * cut);
  await first.getByRole("button", { name: "less" }).click();
  expect((await desc.boundingBox())!.height).toBe(cut);
});

test("Re-run says what it does, and that it would now analyse the review", async ({ page }) => {
  const base = await startChanges(page, ALL), again = page.locator(".ch-again");
  await expect(page.getByRole("button", { name: "Re-run" })).toHaveAttribute("title", "Read the changelists again");
  await expect(again).toHaveCount(0);
  const now = { ai: true, model: true, owner: true };
  await editReview(page, base, (j) => { Object.assign(j.workspace, { ai: now.ai, model: now.model }); j.viewer.is_owner = now.owner; });
  await page.reload();
  await expect(again).toHaveText("A model is configured. Re-run to analyse this review.");
  now.model = false;                                          // `without_ai: full`: the rules analyse it
  await page.reload();
  await expect(again).toHaveText("This workspace analyses its reviews. Re-run to analyse this one.");
  now.owner = false;
  await page.reload();
  await expect(files(page).getByRole("link")).toHaveCount(9);
  await expect(again).toHaveCount(0);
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
  await post(page, base, "file", { path: "//fixture/driver/uart.c", cl: 101 }, "On the whole file");
  await post(page, base, "line", { path: "//fixture/driver/uart.c", side: "new", line: 18, cl: 101 }, "On a line");
  await page.route(`**/api/reviews/${rid(base)}/file?**`, (r) => r.fulfill({ status: 500, json: { detail: "the store is locked" } }));
  await page.reload();
  const uart = diff(page, "driver/uart.c in CL 101");
  await expect(uart.getByRole("alert")).toHaveText("the store is locked");
  await expect(uart.locator(".comment-body")).toHaveText(["On the whole file", "On a line"]);
  await page.unrouteAll();
  await uart.getByRole("button", { name: "Retry" }).click();
  await expect(uart).toContainText("return -2;");
  await expect(uart.locator(".comment-body")).toHaveText(["On the whole file", "On a line"]);
});

/** Serves the file as one its CLs changed from `before` to `after`. */
async function serveText(page: Page, base: string, texts: { before: string; after: string }) {
  await page.route(`**/api/reviews/${rid(base)}/file?**`, async (route) => {
    const res = await route.fetch(), j = await res.json();
    Object.assign(j, texts, { per_cl: j.per_cl.map((p: object) => ({ ...p, ...texts })) });
    await route.fulfill({ response: res, json: j });
  });
}

test("a file with no text says what that can mean, and mixed line endings draw only the changed line", async ({ page }) => {
  const base = await startChanges(page, ALL), uart = diff(page, "driver/uart.c in CL 101");
  await serveText(page, base, { before: "", after: "" });
  await page.reload();
  await expect(uart).toContainText("No text to show: the file is empty or binary, or its content couldn't be read.");
  await page.unrouteAll();
  await serveText(page, base, { before: "a\r\nb\r\nc\r\n", after: "a\nB\nc\n" });
  await page.reload();
  await expect(uart).toContainText("Line endings changed too.");
  await expect(uart.locator(".bd-ln.a .src")).toContainText(["B"]);
  await expect(uart.locator(".bd-ln.a")).toHaveCount(1);
  await expect(uart.locator(".bd-ln.d")).toHaveCount(1);
});

test("Viewed that can't be saved reverts, says so and stays on the file", async ({ page }) => {
  const base = await startChanges(page, ALL), uart = diff(page, "driver/uart.c in CL 101");
  await page.route(`**/api/reviews/${rid(base)}/ticks/file/**`, (r) => r.fulfill({ status: 500, json: { detail: "the store is locked" } }));
  await uart.getByRole("checkbox", { name: "Viewed" }).click();
  await expect(uart.getByRole("alert")).toHaveText("the store is locked");
  await expect(uart.getByRole("checkbox", { name: "Viewed" })).not.toBeChecked();
  await expect(page).toHaveURL(new RegExp(`${base}$`));
  await expect(page.getByText("0 of 9 file diffs viewed")).toBeVisible();
});

test("a line comment is made with the keyboard alone", async ({ page }) => {
  await startChanges(page, ALL);
  const uart = diff(page, "driver/uart.c in CL 101"), key = (k: string) => page.keyboard.press(k);
  const line = (name: string) => uart.getByRole("button", { name, exact: true });
  await expect(line("Comment on line 16")).toBeVisible();
  await expect(uart.locator('.bd-code [data-line][tabindex="0"]')).toHaveCount(1);              // one stop for all the lines
  await uart.locator(".bd-gap").first().getByRole("button").last().focus();
  await key("Tab");
  await expect(line("Comment on line 11")).toBeFocused();
  await key("ArrowUp");                                                                  // nothing above: it stays
  for (let i = 0; i < 3; i++) await key("ArrowDown");
  await expect(line("Comment on removed line 14")).toBeFocused();
  for (let i = 0; i < 3; i++) await key("ArrowDown");
  await expect(line("Comment on line 16")).toBeFocused();
  await expect(line("Comment on line 16")).toHaveAccessibleDescription("if (len > 64) {");
  const row = uart.locator(".bd-ln", { has: page.getByRole("button", { name: "Comment on line 16", exact: true }) });
  expect(await row.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe("solid");

  const box = uart.locator(".bd-thread").getByPlaceholder("Leave a comment…");
  await key("Space");
  await expect(box).toBeFocused();
  await key("Escape");
  await expect(uart.locator(".bd-thread")).toHaveCount(0);
  await expect(line("Comment on line 16")).toBeFocused();
  await key("Enter");
  await expect(box).toBeFocused();
  await page.keyboard.type("Why 64?");
  await key("Escape");                                                                   // a draft is not thrown away
  await expect(box).toHaveValue("Why 64?");
  await key("Tab");
  await key("Enter");
  await expect(uart.locator(".bd-thread .comment-body")).toHaveText("Why 64?");

  await line("Comment on line 16").focus();                                              // a line with a thread: its box, and Escape keeps the thread
  await key("Enter");
  await expect(uart.getByPlaceholder("Start another discussion…")).toBeFocused();
  await key("Escape");
  await expect(line("Comment on line 16")).toBeFocused();
  await expect(uart.locator(".bd-thread .comment-body")).toHaveText("Why 64?");

  await uart.getByRole("button", { name: "Side by side" }).click();
  await expect(line("Comment on line 16")).toHaveAttribute("tabindex", "0");
  await line("Comment on line 16").press("ArrowDown");
  await expect(line("Comment on line 17")).toBeFocused();
  await expectNamed(page);
});

test("with two boxes open, Escape in the upper goes back to its line, not to the lower box", async ({ page }) => {
  await startChanges(page, ALL);
  const uart = diff(page, "driver/uart.c in CL 101"), line = (n: number) => uart.getByRole("button", { name: `Comment on line ${n}`, exact: true });
  await line(20).press("Enter");
  await line(16).press("Enter");
  await expect(uart.locator('[data-thread="new:16"] textarea')).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(uart.locator(".bd-thread")).toHaveCount(1);
  await expect(line(16)).toBeFocused();
});

test("side by side, Escape in a removed line's box goes back to the row it is under", async ({ page }) => {
  await startChanges(page, ALL);
  const uart = diff(page, "driver/uart.c in CL 101");
  await uart.getByRole("button", { name: "Comment on removed line 14", exact: true }).press("Enter");
  await uart.getByRole("button", { name: "Side by side" }).click();
  await uart.locator('[data-thread="old:14"] textarea').press("Escape");
  await expect(uart.locator(".bd-thread")).toHaveCount(0);
  await expect(uart.locator(".bd-sbs [data-line]:focus")).toHaveCount(1);
});

test("a draft survives a box opened above it, folds opened above it and the other ways to show the file", async ({ page }) => {
  await startChanges(page, ALL);
  const uart = diff(page, "driver/uart.c in CL 101"), draft = uart.locator('[data-thread="new:20"] textarea');
  await uart.locator('.bd-ln[data-n="20"]').click();
  await draft.fill("Not sent yet");
  await uart.locator('.bd-ln[data-n="16"]').click();
  await expect(uart.locator(".bd-thread")).toHaveCount(2);
  await expect(draft).toHaveValue("Not sent yet");
  await uart.locator(".bd-gap").first().getByRole("button", { name: /^Show all/ }).click();      // its two neighbours become one block
  await expect(uart.locator('.bd-ln[data-n="1"]')).toBeVisible();
  await expect(draft).toHaveValue("Not sent yet");
  await uart.getByRole("button", { name: "Full file" }).click();
  await uart.getByRole("button", { name: "Side by side" }).click();
  await expect(draft).toHaveValue("Not sent yet");
});

test.describe("a review analysed before", () => {
  test.use({ baseURL: "http://127.0.0.1:8799" });                                       // the default server: its reviews are analysed
  const OLD = "deterministic storyboard only";                                           // what that run's stages say

  /** Serves the review as `now` has it; the stored stages, an analysis's, are served as they are unless `now` gives others. */
  async function serveAs(page: Page, base: string, now: { mode: string; status: string; stages?: object[] }) {
    await page.route(`**/api/reviews/${rid(base)}`, async (route) => {
      const res = await route.fetch(), j = await res.json();
      await route.fulfill({ response: res, json: { ...j, mode: now.mode, review: { ...j.review, status: now.status }, stages: now.stages ?? j.stages } });
    });
    await page.route(`**/api/reviews/${rid(base)}/rerun`, (r) => r.fulfill({ json: { queued: true } }));
    await page.route(`**/api/reviews/${rid(base)}/events`, (r) => r.abort());
  }

  test("queued without AI, it says none of the old run's notes", async ({ page }) => {
    const base = await startReview(page);
    const d = await (await page.request.get(`/api/reviews/${rid(base)}`)).json();
    expect(JSON.stringify(d.stages)).toContain(OLD);
    await serveAs(page, base, { mode: "changes", status: "queued" });
    await page.goto(base);
    await expect(page.getByText("Reading the changelists…")).toBeVisible();
    await expect(page.locator(".banner")).toHaveCount(1);
    await expect(page.locator("main")).not.toContainText(OLD);
  });

  test("a re-run that changes its mode changes the page, both ways", async ({ page }) => {
    const base = await startReview(page), now: Parameters<typeof serveAs>[2] = { mode: "full", status: "done" };
    await serveAs(page, base, now);
    await page.goto(base);
    await railReady(page);
    Object.assign(now, { mode: "changes", status: "queued" });
    await (await reviewMenu(page)).getByRole("menuitem", { name: "Re-run", exact: true }).click();
    await expect(page.getByText("Reading the changelists…")).toBeVisible();
    await expect(page.locator(".ws-rail")).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText(OLD);
    const at = "2030-01-01T00:00:00+00:00";
    Object.assign(now, { status: "done", stages: ["ingest", "swarm_read", "finalize"].map((name) =>
      ({ name, status: "ok", message: "", started_at: at, finished_at: at })) });
    await expect(page.getByText("Reading the changelists…")).toHaveCount(0);
    await expect(diff(page, "driver/uart.c in CL 101")).toContainText("return -2;");
    for (const word of [OLD, /\bstor(y|ies)\b/i, /\bfinding/i]) await expect(page.locator("main")).not.toContainText(word);

    Object.assign(now, { mode: "full", stages: undefined });
    await page.getByRole("button", { name: "Re-run" }).click();
    await railReady(page);
    await expect(files(page)).toHaveCount(0);
  });
});

test.describe("a review analysed after it was read without AI", () => {
  test.use({ baseURL: "http://127.0.0.1:8799" });
  const panel = (page: Page, name: string) => page.getByRole("complementary", { name: `Code: ${name}` });

  test("a comment made on a line is on that line when the file opens, stacked and side by side", async ({ page }) => {
    const base = await startReview(page, ALL), now = { mode: "changes" };
    await page.route(`**/api/reviews/${rid(base)}`, async (route) => {
      const res = await route.fetch(), j = await res.json();
      await route.fulfill({ response: res, json: { ...j, mode: now.mode } });
    });
    await page.goto(addressOf(base, "//fixture/driver/uart.c", 101));
    const uart = diff(page, "driver/uart.c in CL 101");
    for (const [row, body] of [[".bd-ln.a >> text=return -2;", "Why two?"], [".bd-ln.d", "This loop was fine"]]) {
      await uart.locator(row).first().click();
      const thread = uart.locator(".bd-thread").filter({ has: page.getByPlaceholder("Leave a comment…") });
      await thread.getByPlaceholder("Leave a comment…").fill(body);
      await thread.getByRole("button", { name: "Comment", exact: true }).click();
      await expect(uart.locator(".bd-thread .comment-body", { hasText: body })).toBeVisible();
    }
    now.mode = "full";
    await page.reload();                                        // the page's own address opens the file in the full review
    const code = panel(page, "uart.c");
    await expect(code.getByLabel("Changelist")).toHaveValue("all");
    for (const mode of ["Stacked", "Side by side"]) {
      await code.getByRole("button", { name: mode }).click();
      await expect(code.locator(".bd-thread .comment-body")).toHaveText(["This loop was fine", "Why two?"]);
    }
    await expect(code.locator(".ws-file-others, .cm-off")).toHaveCount(0);
    const thread = code.locator(".bd-thread", { hasText: "Why two?" });
    await thread.getByRole("button", { name: "Reply" }).click();
    await thread.getByPlaceholder("Reply…").fill("The driver's own code.");
    await thread.getByRole("button", { name: "Reply" }).click();
    await expect(thread.locator(".comment-body")).toHaveText(["Why two?", "The driver's own code."]);
    const saved = await (await page.request.get(`/api/reviews/${rid(base)}/comments`)).json();
    expect(saved.map((c: { anchor: { cl: number } }) => c.anchor.cl)).toEqual([101, 101, 101]);
  });

  test("threads on a CL's diff that all CLs together don't show are named by the picker, which goes there", async ({ page }) => {
    const base = await startReview(page, ALL);
    const on = (cl: number | null, side: string, line: number, body: string) => post(page, base, "line", { path: LOGGER, side, line, ...(cl ? { cl } : {}) }, body);
    await on(105, "new", 7, "last, new");
    await on(105, "new", 14, "last, on a folded line");
    await on(105, "old", 7, "last, old");
    await on(104, "new", 25, "middle, new");
    await on(104, "new", 7, "middle, unchanged");
    await on(103, "new", 7, "first, new");
    await on(null, "new", 26, "all CLs");
    await on(null, "new", 99, "past the end");
    await page.goto(`${base}?${new URLSearchParams({ open: `file:${LOGGER}` })}`);
    const code = panel(page, "logger.c"), others = code.locator(".ws-file-others button"), picker = code.getByLabel("Changelist");
    const off = code.getByRole("region", { name: "Comments on lines this diff doesn't show" });
    await expect(code.locator(".bd-thread .comment-body")).toHaveText(["last, new", "last, on a folded line", "all CLs"]);
    await expect(others).toHaveText(["1 comment on CL 103's diff", "2 comments on CL 104's diff", "1 comment on CL 105's diff"]);
    await expect(off).toContainText(/on line 99[\s\S]*past the end/);
    await others.nth(1).click();
    await expect(picker).toHaveValue("104");
    await expect(picker).toBeFocused();
    await expect(code.locator(".comment-body")).toHaveText(["middle, unchanged", "middle, new"]);
    await expect(others).toHaveText(["2 comments on all CLs' diff", "1 comment on CL 103's diff", "3 comments on CL 105's diff"]);
    await others.last().click();
    for (const mode of ["Stacked", "Side by side"]) {
      await code.getByRole("button", { name: mode }).click();
      await expect(code.locator(".comment-body")).toHaveText(["last, old", "last, new", "last, on a folded line"]);
    }
    await others.first().click();
    await expect(picker).toHaveValue("all");
    await expect(off).toBeVisible();
  });

  test("a big file shown whole shows a thread far from its first change", async ({ page }) => {
    const base = await startReview(page), text = (first: string) => [first, ...Array.from({ length: 1999 }, (_, i) => `int line_${i + 2};`)].join("\n") + "\n";
    await serveText(page, base, { before: text("int a;"), after: text("int b;") });
    await post(page, base, "line", { path: "//fixture/driver/uart.c", side: "new", line: 1500, cl: 101 }, "Far down");
    await page.goto(`${base}?${new URLSearchParams({ open: "file://fixture/driver/uart.c" })}`);
    const code = panel(page, "uart.c");
    await expect(code.locator(".bd-thread")).toContainText("Far down");
    await code.getByRole("button", { name: "Full file" }).click();
    await expect(code.locator(".bd-thread")).toContainText("Far down");
    await expect(code.locator('[data-n="390"]')).toBeAttached();                // the window it always opened with
    await expect(code.locator('[data-n="900"]')).toHaveCount(0);
  });

  test("changing the changelist shuts the boxes opened on lines, and the picker keeps focus", async ({ page }) => {
    const base = await startReview(page, ALL);
    await page.goto(`${base}?${new URLSearchParams({ open: `file:${LOGGER}` })}`);
    const code = panel(page, "logger.c"), picker = code.getByLabel("Changelist");
    await code.getByRole("button", { name: "Stacked" }).click();
    await code.locator('.bd-ln[data-n="6"]').click();                        // line 7's middle is its CL chip
    await expect(code.locator(".bd-thread textarea")).toBeFocused();
    await picker.focus();
    for (const cl of ["105", "103", "all"]) {
      await picker.selectOption(cl);
      await expect(code.locator(".bd-ln.a").first()).toBeVisible();
      await expect(code.locator(".bd-thread")).toHaveCount(0);
      await expect(picker).toBeFocused();
    }
  });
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
