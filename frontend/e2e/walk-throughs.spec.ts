import { devices, expect, type Page } from "@playwright/test";
import { expectNamed, expectNoNodeIds, openFold, patchServed, sideways, startReview, test } from "./helpers";

/** The design overview's walk-throughs (spec 2026-11-02 §3, §4, §18). CLs 101–104 have four: W2 takes `len > 64` from `main`
 * through `logger_write` into `uart_send` (never through `logger_flush`, which sends one byte), returns -2 to `logger_write` and
 * reaches the reader `uart_errors` (S1's flow 2). None is on a connection between threads. */
const FOUR = "101 102 103 104";
const STEP8 = "Looks fine: step 8, uart_errors reads Uart::errors: u->errors";

/** Serves W2 as crossing from Thread A into Thread B: none of the fixture's walk-throughs is on a connection. */
const onConnection = (page: Page) => patchServed(page, "reading", (r) => {
  r.design.walks.find((w: { id: string }) => w.id === "W2").connection = ["T1", "T2"];
});

const steps = (page: Page) => page.locator(".dz-walk ol.fl-rows > li.fl-row");

test.describe("a walk-through's page", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("reads as a story does: its crumbs and head, then its steps, each saying where it comes from", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/walk/W2`);
    await expect(page.locator(".ws-crumbs")).toHaveText(/ › Thread A › Walk through: When len > 64$/);
    const head = page.locator(".dz-walk .st-head");
    await expect(head.locator("h2")).toHaveText("When len > 64");
    await expect(head.locator(".st-crumb")).toHaveText("Thread A · 9 steps · over S1 · 1 open");
    await expect(head.locator(".dz-note")).toHaveText(/^Built from the stories' call paths and flows; the arrows are calls/);
    await expect(steps(page)).toHaveCount(9);
    await expect(steps(page).locator(".fl-one")).toHaveText([
      'main calls logger_write(&g_log, "hello", 5)', "logger_write calls uart_send(lg->uart, msg, len)", "uart_send: len > 64",
      "uart_send writes Uart::errors: *err += 1", "uart_send returns -2 to logger_write", "logger_write returns to main",
      "main calls uart_errors(&g_uart)", "uart_errors reads Uart::errors: u->errors", "uart_errors returns u->errors to main"]);
    await expect(steps(page).locator(".dz-ref")).toHaveText([
      "call path of S1 flow 2 ›", "call path of S1 flow 2 ›", "S1 · the change ›", "S1 · the change ›", "S1 · the change ›",
      "logger_write, unchanged", "main, unchanged", "S1 flow 2 ›", "uart_errors, unchanged"]);
    await expect(steps(page).locator(".fl-tick")).toHaveCount(1);                     // step 8, the flow
    await expect(page.getByRole("region", { name: "Other walk-throughs" }).locator(".st-chip")).toHaveText([
      "▶ From main through hal_write", "▶ When len > 64 is false", "▶ From main through logger_init"]);
    await expectNoNodeIds(page);
    await expectNamed(page);
    await page.getByRole("link", { name: "Go to call path of S1 flow 2" }).first().click();
    await expect(page).toHaveURL(new RegExp(`${base}/s/S1\\?sec=paths$`));
  });

  test("every step's number lines up, with a tick box or without (phase 1)", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/walk/W2`);
    await expect(steps(page).locator(".fl-tick")).toHaveCount(1);
    const xs = await steps(page).locator(".fl-n").evaluateAll((els) => els.map((e) => Math.round(e.getBoundingClientRect().left)));
    expect(xs).toHaveLength(9);
    expect(new Set(xs).size).toBe(1);
  });

  test("marking a step fine marks its flow fine everywhere: the story's row, the walk-through's count and the head's", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/walk/W2`);
    const progress = page.locator(".ws-progress"), crumb = page.locator(".dz-walk .st-crumb");
    await expect(progress).toHaveText("0 of 5 stories read · 4 checks open");
    await page.getByRole("checkbox", { name: STEP8 }).click();                 // checked once the mark lands, as a Flows row's box
    await expect(progress).toHaveText("0 of 5 stories read · 3 checks open");
    await expect(page.getByRole("checkbox", { name: STEP8 })).toBeChecked();
    await expect(crumb).toHaveText(/ · over S1$/);
    await page.getByRole("link", { name: "Go to S1 flow 2" }).click();
    await expect(page).toHaveURL(new RegExp(`${base}/s/S1\\?flow=2$`));
    await expect(page.locator("#flow-2 .fl-tick")).toBeChecked();
    await page.goBack();
    await page.getByRole("checkbox", { name: STEP8 }).click();
    await expect(progress).toHaveText("0 of 5 stories read · 4 checks open");
    await expect(crumb).toHaveText(/ · 1 open$/);
  });

  test("?step=N opens that step; a step or a walk-through the review does not have is no error", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/walk/W2?step=8`);
    const row = page.locator("#step-8");
    await expect(row.locator(".fl-toggle")).toHaveAttribute("aria-expanded", "true");
    await expect(row.locator(".fl-path")).toHaveText(/^driver\/uart\.c:\d+$/);
    await expect(row.locator(".fl-check")).toHaveCount(1);                            // the reader row's check
    await page.goto(`${base}/walk/W2?step=99`);
    await expect(steps(page)).toHaveCount(9);
    await expect(page.locator(".dz-walk .fl-toggle[aria-expanded='true']")).toHaveCount(0);
    await page.goto(`${base}/walk/W9`);
    await expect(page.locator(".ws-centre .banner.warn")).toHaveText("This walk-through isn't in this review. Whole change");
  });

  test("J and K step through the steps and F marks the one with focus fine, staying on it when none is left open", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/walk/W2?step=7`);
    await expect(page.locator("#step-7 .fl-toggle")).toHaveAttribute("aria-expanded", "true");
    await page.locator("#step-7 .fl-toggle").focus();
    await page.keyboard.press("j");
    await expect(page.locator("#step-8 .fl-toggle")).toBeFocused();
    await page.keyboard.press("f");
    await expect(page.locator("#step-8 .fl-tick")).toBeChecked();
    await expect(page.locator("#step-8 .fl-toggle")).toBeFocused();
    await page.keyboard.press("k");
    await expect(page.locator("#step-7 .fl-toggle")).toBeFocused();
  });
});

test.describe("a walk-through's drawing", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("draws a column per function under its component and a row per step; clicking a step opens its row", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/walk/W2`);
    const draw = page.locator(".dz-draw svg");
    await expect(draw).toHaveAttribute("role", "img");
    await expect(draw.locator(".dz-fn")).toHaveText(["main", "logger_write", "uart_send", "uart_errors"]);
    await expect(draw.locator(".dz-comp")).toHaveText(["app", "service", "driver", "driver"]);
    await expect(draw.locator(".dz-row")).toHaveCount(9);
    await expect(draw.locator(".dz-row.new")).toHaveCount(3);                         // len > 64, *err += 1, return -2
    await expect(draw.locator(".dz-row.dashed")).toHaveCount(3);                      // the returns
    await expect(draw.locator(".dz-num.open")).toHaveCount(1);                        // step 8
    await expect(page.locator(".dz-legend .dz-key")).toHaveText(["new in the change", "changed", "unchanged", "a step with an open check"]);
    await draw.locator(".dz-row").nth(7).click();
    await expect(page.locator("#step-8 .fl-toggle")).toHaveAttribute("aria-expanded", "true");
    await expect(page.locator("#step-8 .fl-toggle")).toBeFocused();
    expect(await sideways(page)).toBeLessThanOrEqual(0);
  });
});

test.describe("a walk-through on a phone", () => {
  test.use({ viewport: devices["iPhone 13"].viewport, userAgent: devices["iPhone 13"].userAgent,
             deviceScaleFactor: devices["iPhone 13"].deviceScaleFactor, isMobile: true, hasTouch: true });

  test("is its steps, with no drawing, and nothing scrolls sideways", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/walk/W2`);
    await expect(page.locator(".ws-phonebar")).toHaveText(/^‹ Thread A\s*·\s*Walk through: When len > 64$/);
    await expect(steps(page)).toHaveCount(9);
    await expect(page.locator(".dz-draw")).toHaveCount(0);
    await expect(page.locator(".dz-note")).toHaveText(/^Built from the stories' call paths and flows\. Its checks/);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
  });
});

test.describe("the overview", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("says where the change sits, layer by layer; a component that shares nothing with the rest is dashed", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(base);
    const where = page.getByRole("region", { name: "Where the change sits" });
    await expect(where.locator(".ov-band h3")).toHaveText(["service", "driver", "hal", "cpp, include/hal"]);
    await expect(where.locator(".dz-block .nm")).toHaveText(["service", "driver", "hal", "cpp", "include/hal"]);
    const driver = where.locator(".dz-block").filter({ has: page.locator(".nm", { hasText: /^driver$/ }) });
    await expect(driver.locator(".ct")).toHaveText("Thread A · 2 changed files");
    await expect(driver.locator(".ln")).toHaveText(["uart_init, uart_send call hal_write"]);
    await expect(where.locator(".dz-block.quiet .nm")).toHaveText(["cpp"]);
    await expect(where.locator(".dz-block.quiet .ln")).toHaveText("No calls or fields shared with the rest");
    await expectNoNodeIds(page);
  });

  test("lists a thread's walk-throughs under its stories, and links the one on a connection at the end of its line", async ({ page }) => {
    await onConnection(page);
    const base = await startReview(page, FOUR);
    await page.goto(base);
    const secs = page.locator("section.ov-sec");
    await expect(secs.nth(0).locator(".dz-walks li")).toHaveText(["▶ Walk through: From main through hal_write ›",
      "▶ Walk through: When len > 64 ›", "▶ Walk through: When len > 64 is false ›"]);
    await expect(secs.nth(1).locator(".dz-walks li")).toHaveText(["▶ Walk through: From main through logger_init ›"]);
    await expect(secs.nth(2).locator(".dz-walks")).toHaveCount(0);
    await expect(secs.nth(1).locator(".ov-links li")).toHaveText(["With Thread A: both run inside main · ▶ Walk through ›"]);
    await expect(secs.nth(2).locator(".ov-links li")).toHaveText(["With Thread B: nothing besides arriving in CL 104 — ask the author"]);
    await secs.nth(1).locator(".ov-links").getByRole("link", { name: "Walk through: When len > 64" }).click();
    await expect(page).toHaveURL(new RegExp(`${base}/walk/W2$`));
    await page.goBack();
    await secs.nth(1).locator(".dz-walks").getByRole("link", { name: "Walk through: From main through logger_init" }).click();
    await expect(page).toHaveURL(new RegExp(`${base}/walk/W4$`));
    await expectNamed(page);
  });

  test("folds the changes that still run when the condition is false, and those that stop", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(base);
    const region = page.getByRole("region", { name: "When the condition is false", exact: true });
    await expect(region.locator("h2")).toHaveText(/^When len > 64 is false · \d+ changes still run$/);
    await expect(region.getByText("Stops (2)")).toBeHidden();
    await openFold(page, "When the condition is false");
    await expect(region.locator("h3")).toHaveText([/^Still runs \(\d+\)$/, "Stops (2)"]);
    await expect(region.locator(".dz-gated").last().locator("li")).toHaveText([
      /^S1 .+ · driver\/uart\.c:17 in uart_send$/, /^S1 .+ · driver\/uart\.c:18 in uart_send$/]);
    await expect(region.locator(".dz-gated").first()).toContainText("st->tx++;");
    await expectNamed(page);
  });
});

test.describe("the links to a walk-through", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("an open thread bar lists its walk-throughs after its stories, one on a connection under both threads", async ({ page }) => {
    await onConnection(page);
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/s/S1`);
    const rail = page.locator("aside.ws-outline"), walks = rail.locator(".ws-bar-list .ws-row.walk");
    await expect(walks).toHaveCount(3);
    await expect(walks.nth(1)).toHaveAttribute("aria-label", "Walk through: When len > 64, 9 steps, with Thread B, 1 open");
    await expect(walks.nth(1).locator(".ws-row-sub")).toHaveText("9 steps · with Thread B");
    await expect(walks.nth(1).locator(".ck-count")).toHaveText("1");
    await rail.getByRole("button", { name: /^Thread B:/ }).click();
    await expect(walks).toHaveCount(2);
    await expect(walks.first()).toHaveAttribute("aria-label", "Walk through: When len > 64, 9 steps, with Thread A, 1 open");
    await expect(walks.nth(1)).toHaveAttribute("aria-label", /^Walk through: From main through logger_init, \d+ steps$/);
    await walks.first().click();
    await expect(page).toHaveURL(new RegExp(`${base}/walk/W2$`));
    await expect(rail.locator(".ws-bar.on > button")).toHaveAttribute("aria-label", /^Thread A:/);   // the walk-through's own thread
    await expect(rail.locator(".ws-row.walk[aria-current='page']")).toHaveCount(1);
  });

  test("a story's head names the walk-throughs it is on, and a flow on one says its step", async ({ page }) => {
    const base = await startReview(page, FOUR);
    await page.goto(`${base}/s/S1`);
    const crumb = page.locator(".st-head .st-crumb");
    await expect(crumb).toContainText("in When len > 64 (steps 1–5, 8)");
    await expect(crumb.getByRole("link", { name: /^Walk through: / })).toHaveCount(2);
    await expect(page.locator("#flow-1 .dz-mark")).toHaveCount(0);                    // logger_flush never meets len > 64
    await expect(page.locator("#flow-2 .dz-mark")).toHaveText("▶ step 8");
    await page.locator("#flow-2 .fl-toggle").click();
    await page.getByRole("link", { name: "Go to step 8 of the walk-through When len > 64" }).click();
    await expect(page).toHaveURL(new RegExp(`${base}/walk/W2\\?step=8$`));
    await expect(page.locator("#step-8 .fl-toggle")).toHaveAttribute("aria-expanded", "true");
    await page.goBack();
    await crumb.getByRole("link", { name: "Walk through: When len > 64, from step 1" }).click();
    await expect(page).toHaveURL(new RegExp(`${base}/walk/W2\\?step=1$`));
  });
});
