import { readdirSync, readFileSync } from "node:fs";
import { expect, type Locator, type Page } from "@playwright/test";
import type { Scene } from "../src/scenes/scene";
import type { Quote, SceneView, SlidesView } from "../src/slides/types";
import { expectNamed, GUIDED, reviewMenu } from "./helpers";
import { animated, back, bare, change, code, COMMENTS, DESKTOP, file, fits, forget, inView, known, linesSeen, lit, longer, MAIN, marked, moment, next, play, resized, review, said, SHORTS, SIZES, SLIDES, slides, stack, STOPS, tabs, test, theme, topic, when } from "./slides.helpers";
import { densest, longest, LONG_WRITE, signs, timeline } from "./slides.scenes";

/** A review with AI opens on one screen: each batch tells its issue, then its solution, beside its animation, its code and its call stack
 * (spec 2026-12-27-issue-then-solution §3). The words are the fake model's (backend/tests/scripted_llm.py), the scenes slides.scenes.ts's. */

const SAMPLES = new URL("../src/scenes/samples/", import.meta.url).pathname;
test.use({ baseURL: GUIDED, viewport: SIZES[0] });

test("Next alone goes through every topic of every batch, and Back returns the same way", async ({ page }) => {
  await page.goto(await review(page));
  await expect(page.getByRole("heading", { level: 1, name: /Sending over 64 bytes/ })).toBeVisible();
  await expect(tabs(page).getByRole("link")).toHaveText(["Overview", ...SHORTS]);
  await expect(next(page)).toHaveAccessibleName("Start with Long writes refused");
  await expect(back(page)).toHaveCount(0);
  for (const [title, says] of STOPS) {
    await next(page).click();
    await expect(topic(page)).toHaveText(title);
    await expect(next(page)).toHaveAccessibleName(says);
  }
  await expect(tabs(page).getByRole("link", { name: "Engine steps by 3" })).toHaveAttribute("aria-current", "page");
  for (const [title] of STOPS.slice(0, -1).reverse()) {
    await back(page).click();
    await expect(topic(page)).toHaveText(title);
  }
  await back(page).click();
  await expect(next(page)).toHaveAccessibleName("Start with Long writes refused");
});

test("the arrow keys go on and back, and every slide has an address and a step in the browser's history", async ({ page }) => {
  const base = await review(page);
  await page.goto(base);
  await expect(next(page)).toBeVisible();
  for (const [title] of STOPS.slice(0, 3)) { await page.keyboard.press("ArrowRight"); await expect(topic(page)).toHaveText(title); }
  expect(new URL(page.url()).pathname + new URL(page.url()).hash).toBe(`${base}/b/2`);
  await page.goBack();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  expect(new URL(page.url()).hash).toBe("#solution");
  await page.reload();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await page.keyboard.press("ArrowLeft");
  await expect(topic(page)).toHaveText(STOPS[0][0]);
});

test("a topic tells what was wrong and whose words say so; one that wasn't opened yet says it is unread", async ({ page }) => {
  await slides(page, (v) => {
    Object.assign(v.batches[0].issue!, { quotes: [{ text: "Writes longer than the FIFO were dropped in silence.", by: "", cl: 101, kind: "problem", about: "" }], inferred: false });
  });
  await page.goto(`${await review(page)}/b/1`);
  const cards = page.locator(".sl-topic");
  await expect(cards.nth(0)).toContainText("The issue");
  await expect(cards.nth(0).locator("blockquote")).toHaveText("Writes longer than the FIFO were dropped in silence.From the description of CL 101");
  await expect(cards.nth(1)).toContainText("Unread");
  await cards.nth(1).getByRole("button", { name: /Long writes are refused/ }).click();
  await expect(cards.nth(1)).toContainText("Does this solve the issue?");
  await expect(cards.nth(0)).not.toContainText("Unread");
  await tabs(page).getByRole("link", { name: "UART struct grows" }).click();
  await expect(cards.nth(0)).toContainText("Read from the code. The description gives no reason for this part.");
  await tabs(page).getByRole("link", { name: "Logger level" }).click();
  await expect(cards.nth(0)).toContainText("The need");
});

test("Start, Next and Back stand in one place, on every slide of a size", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(base);
    const start = (await next(page).boundingBox())!, backs = new Set<string>();
    for (const [title] of STOPS) {
      await next(page).click();
      await expect(topic(page)).toHaveText(title);
      const b = (await next(page).boundingBox())!, k = (await back(page).boundingBox())!;
      for (const side of ["x", "y", "width", "height"] as const) expect(Math.abs(b[side] - start[side]), `${title}: ${side} of Next at ${size.width}`).toBeLessThanOrEqual(1);
      backs.add([k.x, k.y, k.width, k.height].map(Math.round).join());
      const { x, width } = (await play(page).count()) && size.width > 820 ? (await play(page).boundingBox())! : { x: k.x, width: 0 };
      expect(k.x - x - width).toBeLessThan(40);                                  // Play, Back and Next stand together
    }
    expect([...backs]).toHaveLength(1);
  }
});

for (const size of SIZES)
  test(`nothing scrolls but the panels, at ${size.width} by ${size.height}, in both themes, at every topic and moment`, async ({ page }) => {
    test.setTimeout(240_000);
    await page.setViewportSize(size);
    await slides(page, animated);
    await page.goto(await review(page));
    for (const name of ["light", "dark"] as const) {
      await theme(page, name);
      expect(await fits(page)).toEqual([]);
      for (const [title] of STOPS) {
        await next(page).click();
        await expect(topic(page)).toHaveText(title);
        for (const tab of size.width > 820 ? [null] : ["Animation", "Code"]) {
          const button = tab && page.getByRole("button", { name: tab, exact: true });
          if (button && (await button.count())) await button.click();
          expect(await fits(page), title).toEqual([]);
          for (let n = 1, all = await page.locator(".sl-bar").count(); n <= all && (await moment(page, n).isVisible()); n++) {
            await moment(page, n).click();
            expect(await fits(page), `${title}, moment ${n}`).toEqual([]);
          }
        }
      }
      await next(page).click();
      await expect(next(page)).toHaveAccessibleName(/^Start with/);
    }
  });

test("the longest texts, names and call paths fit too", async ({ page }) => {
  const long = (n: number, word: string) => word.repeat(Math.ceil(n / word.length)).slice(0, n).trimEnd();
  await slides(page, (v) => {
    for (const b of v.batches) {
      b.short = long(22, "Longest short names ");
      for (const t of [b.issue!, b.solution!]) {
        t.title = long(60, "Every write that was too long ");
        t.what = `${long(108, "The driver sends more than fits ")}. ${long(108, "It says nothing ")}.`;
        t.hit = `${long(108, "Messages arrive cut short ")}. ${long(108, "Nobody hears of it ")}.`;
        Object.assign(t, { quotes: [{ text: long(300, "This is what the author wrote about it "), by: "", cl: 101, kind: "problem", about: "" }], inferred: false });
      }
      b.scene = longest();
    }
  });
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(`${base}/b/1#solution`);
    for (const tab of size.width > 820 ? [null] : ["Animation", "Code"]) {
      if (tab) await page.getByRole("button", { name: tab, exact: true }).click();
      expect(await fits(page)).toEqual([]);
      if (await moment(page, 6).isVisible()) await moment(page, 6).click();
      expect(await fits(page)).toEqual([]);
    }
    if (size.width > 820) {
      const tell = page.locator(".sl-tell");
      expect(await tell.evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(0);
      await expect(stack(page).locator(".sl-frame.here")).toBeInViewport({ ratio: 0.9 });       // where it is now, of ten calls
    }
  }
});

const answer = (cl: number, text: string, about = "", kind: Quote["kind"] = about ? "" : "trigger", question = ""): Quote => ({ text, by: "owner", cl, kind, about, question });

test("an answer to another question than what triggered the change is told with what was asked", async ({ page }) => {
  await slides(page, (v) => Object.assign(v.batches[0].issue!, { inferred: false, quotes: [
    answer(101, "The log was empty."), answer(101, "Ann from support.", "", "noticed", "Who noticed it?"), answer(101, "Nearly: `x` is the exception.", "all callers", "", "Is “all callers” still right?")] }));
  await page.goto(`${await review(page)}/b/1`);
  await expect(page.locator(".sl-topic.open blockquote")).toHaveText(["The log was empty.Written by owner, on CL 101",
    "Ann from support.Written by owner, on CL 101", "Nearly: `x` is the exception.Written by owner, on the description of CL 101"]);
  await expect(page.locator(".sl-asked")).toHaveText(["Who noticed it?", "Is “all callers” still right?"]);
  await expect(page.getByRole("button", { name: "More for this answer" })).toHaveCount(await page.getByRole("link", { name: "Your points" }).count());
});

test("every answer of a batch's creators stands in its issue as text, with its name, its changelist and what it is about", async ({ page }) => {
  await slides(page, (v) => {
    const [first, second] = v.batches;
    first.issue!.quotes = [{ text: "Support reported it.", by: "", cl: 101, kind: "trigger", about: "", question: "" }, answer(101, "<img src=x onerror=alert(1)> **Users** asked.\nTwice."),
      answer(102, "It counts from 1.", "uart: `add` flags", "", "Is “uart: add flags\u202e” still right?")];
    first.issue!.inferred = false;
    second.issue = { name: "The issue", title: "What the change's creator says", what: "", hit: "", quotes: [answer(103, "Users asked."), answer(105, "Users asked.")], inferred: false, lines: [], tag: "" };
  });
  await page.goto(`${await review(page)}/b/1`);
  const quotes = page.locator(".sl-topic.open blockquote");
  await expect(quotes).toHaveText(["Support reported it.From the description of CL 101", "<img src=x onerror=alert(1)> **Users** asked. Twice.Written by owner, on CL 101",
    "It counts from 1.Written by owner, on the description of CL 102"]);
  await expect(page.locator(".sl-asked")).toHaveText("Is “uart: add flags‹U+202E›” still right?");
  await expect(quotes.locator("img, strong")).toHaveCount(0);
  await next(page).click();
  await next(page).click();
  await expect(topic(page)).toHaveText("What the change's creator says");
  await expect(quotes).toHaveText(["Users asked.Written by owner, on CL 103", "Users asked.Written by owner, on CL 105"]);
  await expect(page.locator(".sl-topic.open .ai-text")).toHaveCount(0);                    // no model wrote any of it
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[3][0]);
});

test("three answers of 1,000 characters scroll in the issue's own place, and move no button", async ({ page }) => {
  let quotes: ReturnType<typeof answer>[] = [];
  await slides(page, (v) => { animated(v); Object.assign(v.batches[0].issue!, { quotes, inferred: false }); });
  const base = await review(page), whole = "A customer's log stopped after one long line. ".repeat(22).slice(0, 994);
  const places = async () => [await next(page).boundingBox(), await back(page).boundingBox(), await play(page).isVisible() && await play(page).boundingBox()];
  for (const size of SIZES) {
    await page.setViewportSize(size);
    quotes = [];
    await page.goto(`${base}/b/1`);
    await expect(topic(page)).toHaveText(STOPS[0][0]);
    const were = await places();
    quotes = [answer(101, `${whole}First.`), answer(102, `${whole}Second`, "uart: add flags field"), answer(103, `${whole}Third.`)];
    await page.reload();
    await expect(page.locator(".sl-topic.open blockquote")).toHaveCount(3);
    expect(await fits(page)).toEqual([]);
    expect(await places()).toEqual(were);
    const last = page.locator(".sl-topic.open blockquote small").last();
    await expect(last).not.toBeInViewport();
    await last.scrollIntoViewIfNeeded();
    await expect(last).toBeInViewport({ ratio: 1 });
    expect(await fits(page)).toEqual([]);
    expect(await places()).toEqual(were);
  }
});

test("the line of each moment is lit and in view: an old one in the issue, a new one in the solution", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await expect(page.getByText("Old code", { exact: true })).toBeVisible();
  for (const [n, text, old] of [[2, "hal_write(u->regs, REG_STATUS, buf[i]);", "15"], [3, "return 0;", "16"]] as const) {
    await moment(page, n).click();
    await expect(lit(page)).toHaveCount(1);
    await expect(lit(page)).toContainText(text);
    await expect(lit(page)).toHaveAttribute("data-old", old);
    await expect.poll(() => inView(page)).toBe(true);
  }
  await next(page).click();
  await expect(page.getByText("New code", { exact: true })).toBeVisible();
  for (const [n, text, now] of [[2, "*err += 1;", "17"], [3, "return -2;", "18"]] as const) {
    await moment(page, n).click();
    await expect(lit(page)).toContainText(text);
    await expect(lit(page)).toHaveAttribute("data-new", now);
    await expect.poll(() => inView(page)).toBe(true);
  }
  await expect(page.locator(".gd-tip")).toContainText("return -2 when len > 64");
  await moment(page, 4).click();                                                 // in a file that this batch leaves alone
  await expect(file(page, "service/logger.c")).toContainText("not changed in this batch");
  await expect(file(page, "service/logger.c").locator(".gd-line.lit")).toContainText("lg->dropped++");
  await expect.poll(() => inView(page)).toBe(true);
});

test("a scene plays only when it is asked to: by its button, by a click on the picture, or with Space", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await expect(play(page)).toHaveText("Play");
  await page.waitForTimeout(1500);
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await expect(moment(page, 2)).toHaveAttribute("aria-current", "step", { timeout: 4000 });
  await expect(lit(page)).toContainText("if (len > 64) {");                       // the first line of the moment, before the second
  await page.locator(".sl-picture").click();
  await expect(play(page)).toHaveText("Play");
  await page.locator("h1").click();
  await page.keyboard.press("Space");
  await expect(play(page)).toHaveText("Pause");
  await expect(play(page)).toHaveText("Replay", { timeout: 10_000 });
  await expect(moment(page, 4)).toHaveAttribute("aria-current", "step");
  await play(page).click();
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");
  await next(page).focus();
  await page.keyboard.press("Space");                                            // on a button, Space is the button's
  await expect(topic(page)).toHaveText(STOPS[2][0]);
});

test("the values stand beside the picture as they are at the moment, with what changed", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page, "guest")}/b/1#solution`);
  const rows = page.getByRole("table", { name: "Variables, with example values" }).getByRole("row");
  await expect(rows).toHaveText(["len100", "errors0", "result–"]);
  await moment(page, 2).click();
  await expect(rows).toHaveText(["len100", "errors0 1", "result–"]);
  await expect(rows.nth(1)).toHaveClass("changed");
  await expect(said(page)).toHaveText("100 is more than 64, so the driver counts an error.");
  await expect(said(page)).toHaveAttribute("aria-live", "polite");
  await expect(page.getByText("Suggested by AI. Not confirmed by the creator.")).toBeVisible();
  await expect(page.locator("ol.vh > li")).toHaveCount(4);
});

/** Every place that the message on the picture is drawn at from now on. */
const watch = (page: Page) => page.evaluate(() => {
  const seen = new Set<string>(), look = () => { const e = document.querySelector(".sl-picture [data-id=msg]")!; seen.add([e.querySelector("rect")!.getAttribute("x"), e.getAttribute("opacity")].join()); requestAnimationFrame(look); };
  (window as any).seen = seen;
  look();
});
test("with reduced motion a scene goes from still to still", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page), places = async () => {
    await page.goto(`${base}/b/1#solution`);
    const stills = new Set<string>();
    for (const n of [1, 2, 3, 4]) { await moment(page, n).click(); stills.add(await page.locator(".sl-picture [data-id=msg]").evaluate((e) => [e.querySelector("rect")!.getAttribute("x"), e.getAttribute("opacity")].join())); }
    await watch(page);
    await play(page).click();
    await expect(play(page)).toHaveText("Pause");
    await expect(play(page)).toHaveText("Replay", { timeout: 15_000 });
    return { stills, seen: await page.evaluate(() => [...(window as any).seen] as string[]) };
  };
  const moves = await places();
  expect(moves.seen.length).toBeGreaterThan(moves.stills.size + 3);              // else nothing is measured
  await page.emulateMedia({ reducedMotion: "reduce" });
  const still = await places();
  expect(still.seen.filter((x) => !still.stills.has(x))).toEqual([]);
});

test("a batch without a scene has its code at full height, and says so", async ({ page }) => {
  await slides(page, animated);
  const base = await review(page);
  await page.goto(`${base}/b/1`);
  const small = (await change(page).boundingBox())!.height;
  await page.goto(`${base}/b/4`);
  await expect(page.getByText("No animation", { exact: true })).toBeVisible();
  await expect(play(page)).toHaveCount(0);
  expect((await change(page).boundingBox())!.height).toBeGreaterThan(small + 180);
  await expect(marked(page)).toContainText("r.n += 2;");                          // what the topic speaks of
});

test("the function at the reading line stands in the file's header, and unchanged lines open by 5, by 10 and all, and shut again", async ({ page }) => {
  await longer(page, 80);
  await page.goto(`${await review(page)}/b/1`);
  const uart = file(page, "driver/uart.c"), head = uart.locator(".sl-fn"), gap = uart.locator(".sl-gap").first(), lines = uart.locator(".gd-line");
  await expect(head).toHaveText("in uart_send()");
  await expect(gap).toContainText("90 unchanged lines, then uart_send()");
  const shut = await lines.count(), rows = await lines.allTextContents();
  await gap.getByRole("button", { name: "Show 5 more lines, upward" }).click();
  await expect(lines).toHaveCount(shut + 5);
  await gap.getByRole("button", { name: "Show 10 more lines, upward" }).click();
  await expect(lines).toHaveCount(shut + 15);
  await expect(gap).toContainText("75 unchanged lines");
  await gap.getByRole("button", { name: "Show all 75 lines" }).click();
  await code(page).evaluate((e) => e.scrollTo(0, 0));
  await expect(head).toHaveText("");                                             // the comments at the top are in none
  while (await uart.locator(".sl-gap").count()) await uart.locator(".sl-gap").first().getByRole("button", { name: /^Show all/ }).click();
  const got = await uart.locator(".gd-line").evaluateAll((all) => all.map((e) => [(e as HTMLElement).dataset.new, e.classList.contains("d"), e.querySelector(".tx")!.textContent] as const));
  const depot = "//fixture/driver/uart.c", text = await (await page.request.get(`${new URL(page.url()).pathname.replace("/r/", "/api/reviews/").replace("/b/1", "")}/file?path=${encodeURIComponent(depot)}`)).json();
  const whole = [...Array.from({ length: 80 }, (_, i) => `/* line ${i + 1} */`), ...text.after.split("\n").slice(0, -1)];
  expect(got.filter(([, gone]) => !gone).map(([, , t]) => t)).toEqual(whole);
  await code(page).evaluate((e) => { e.scrollTo(0, e.scrollHeight); });
  await uart.getByRole("button", { name: "Collapse lines" }).click();
  await expect(lines).toHaveText(rows);
});

test("Stacked or side by side stays chosen over a reload", async ({ page }) => {
  await page.setViewportSize(SIZES[1]);
  await page.goto(`${await review(page)}/b/1`);
  const both = change(page).getByRole("button", { name: "Side by side" });
  await expect(both).toHaveAttribute("aria-pressed", "false");
  await both.click();
  await expect(page.locator(".gd-two").first()).toBeVisible();
  await expect(page.locator(".sl-left")).toBeVisible();                          // there is room beside the topics
  await page.reload();
  await expect(both).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".gd-two").first()).toBeVisible();
  await both.click();
  await expect(page.locator(".gd-two")).toHaveCount(0);
});

test("in a narrower window Side by side takes the whole of it, and gives it back", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1`);
  const both = change(page).getByRole("button", { name: "Side by side" }), full = change(page).getByRole("button", { name: "Full size" });
  await both.click();
  await expect(full).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".gd-two").first()).toBeVisible();
  await both.click();
  await expect(full).toHaveAttribute("aria-pressed", "false");
  await expect(page.locator(".gd-two")).toHaveCount(0);
  await full.click();
  await both.click();
  await both.click();
  await expect(full).toHaveAttribute("aria-pressed", "true");                    // the reader's own Full size stays
  await both.click();
  await page.keyboard.press("Escape");
  await expect(page.locator(".gd-two")).toHaveCount(0);                          // no two narrow columns
});

test("Full size gives the code the window; Next and Escape leave it", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  const full = change(page).getByRole("button", { name: "Full size" }), was = (await change(page).boundingBox())!, stands = (await next(page).boundingBox())!;
  await full.click();
  await expect(page.locator(".sl-left")).toBeHidden();
  await expect(page.locator(".sl-film")).toBeHidden();
  const big = (await change(page).boundingBox())!;
  expect(big.width).toBeGreaterThan(1200);
  expect(big.height).toBeGreaterThan(was.height + 180);
  expect(await next(page).boundingBox()).toEqual(stands);
  await expect(page.locator(".sl-bar2")).toContainText("Long writes refused. The issue: Every write looked like a success");
  await page.keyboard.press("Escape");
  await expect(page.locator(".sl-left")).toBeVisible();
  await full.click();
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await expect(page.locator(".sl-left")).toBeVisible();
  await expect(full).toHaveAttribute("aria-pressed", "false");
});

test("the code this change reaches stands below its own files, with how it is reached", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1`);
  const reached = change(page).getByRole("button", { name: /^Code this change reaches/ });
  await expect(reached).toHaveAttribute("aria-expanded", "false");
  await reached.click();
  const caller = change(page).getByRole("region", { name: "logger_write in service/logger.c" });
  await expect(caller).toContainText("result compared with !=0");
  await expect(caller).toContainText("if (uart_send(lg->uart, msg, len) != 0) {");
  await expect(change(page)).not.toContainText(/Copes|Ignores it|Side effect/);
});

test("the call stack of each moment stands under the code, and a click on a name leads to its line", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page).getByRole("heading")).toHaveText("Call stack");
  await expect(when(page)).toHaveText("old code");
  await expect(stack(page).getByRole("listitem")).toHaveText(["mainmain.c:11", "→logger_writelogger.c:13", "→uart_senduart.c:15"]);
  await expect(stack(page).getByRole("listitem").last()).toHaveAttribute("aria-current", "true");
  await next(page).click();
  await moment(page, 2).click();
  await expect(when(page)).toHaveText("new code");
  await expect(stack(page).getByRole("listitem")).toHaveText(["…", "→logger_writelogger.c:13", "→uart_senduart.c:17"]);
  await stack(page).getByRole("button", { name: /logger_write/ }).click();
  await expect(marked(page)).toContainText("if (uart_send(lg->uart, msg, len) != 0) {");
  await expect.poll(() => inView(page, "marked")).toBe(true);
  await expect(lit(page)).toContainText("*err += 1;");                            // which still runs
  await stack(page).getByRole("button", { name: /uart_send/ }).click();
  await expect(marked(page)).toHaveCount(0);
  await expect.poll(() => inView(page)).toBe(true);
});

test("the call stack is never blank: the first path before anything ran, the last one after, and what is known where the scene names none", async ({ page }) => {
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE), steps = s.scene.before!.steps;
    delete steps[1].runs![1].stack;                                              // nobody knows how the second line was reached
    steps[2].runs = [{ line: null }];                                            // and then nothing runs
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1`);
  const items = stack(page).getByRole("listitem"), high = async () => (await stack(page).boundingBox())!.height, was = await high();
  await expect(when(page)).toHaveText("comes next");
  await expect(items).toHaveText(["mainmain.c:11", "→logger_writelogger.c:13", "→uart_senduart.c:14"]);
  await expect(stack(page)).toHaveClass(/dim/);
  await moment(page, 2).click();
  await expect(items).toHaveText(["known callers:logger_writelogger.c:12 or logger_flushlogger.c:21", "→uart_senduart.c:15"]);
  await expect(stack(page)).not.toHaveClass(/dim/);
  await moment(page, 3).click();
  await expect(when(page)).toHaveText("last ran");
  await expect(items).toHaveText(["known callers:logger_writelogger.c:12 or logger_flushlogger.c:21", "→uart_senduart.c:15"]);
  await expect(stack(page)).toHaveClass(/dim/);
  expect(await high()).toBe(was);                                                // nothing jumps while it plays
  await next(page).click();
  await moment(page, 4).click();                                                 // the only call that there is
  await expect(when(page)).toHaveText("found in the code");
  await expect(when(page)).toHaveAttribute("title", /There may be others/);
  await expect(items.filter({ hasText: "main.c:11" })).toHaveCount(1);
  await expect(items.filter({ hasText: "logger_writelogger.c:14" })).toHaveAttribute("aria-current", "true");
});

test("a topic without any known path has one row for it, and the code gets the room", async ({ page }) => {
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE);
    for (const act of [s.scene.before!, s.scene.now]) for (const step of act.steps) for (const r of step.runs ?? []) delete r.stack;
    s.scene.now.steps.pop();
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1`);
  await expect(stack(page)).toHaveText("Call stackNo line runs yet.");
  expect((await stack(page).boundingBox())!.height).toBeLessThanOrEqual(32);
  await moment(page, 2).click();
  await expect(stack(page)).toContainText("In uart_send() uart.c:15. Known callers: logger_write or logger_flush.");
  expect(await linesSeen(page)).toBeGreaterThanOrEqual(8);
  await stack(page).getByRole("button", { name: "Who calls it?" }).click();
  const who = page.locator(".sl-who");
  await expect(who).toContainText("2 functions outside tests are known to call uart_send().");
  await expect(who).toContainText("would not be among them");                    // it isn't said to be the whole list
  await expect(who.locator("li")).toHaveText(["logger_writelogger.c:12", "logger_flushlogger.c:21"]);
  await moment(page, 3).click();
  await expect(who).toHaveCount(0);
});

test("a function nobody is known to call says so, and one where the program starts too", async ({ page }) => {
  await page.route("**/api/reviews/*/callers", async (route) => {
    const res = await route.fetch(), j = await res.json();
    for (const f of j.functions) if (f.name === "uart_send") Object.assign(f, f.side === "before" ? { callers: [], more: 0, way: [], goes_on: false } : { callers: [], more: 0, way: [], entry: "main" });
    await route.fulfill({ response: res, json: j });
  });
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE);
    for (const act of [s.scene.before!, s.scene.now]) delete act.steps[1].runs![1].stack;
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page).getByRole("listitem")).toHaveText(["no known caller outside tests", "→uart_senduart.c:15"]);
  await stack(page).getByRole("button", { name: "Who calls it?" }).click();
  await expect(page.locator(".sl-who")).toContainText("No function outside tests is known to call uart_send(). It may be called through a pointer");
  await next(page).click();
  await moment(page, 2).click();
  await expect(stack(page).getByRole("listitem")).toHaveText(["uart_senduart.c:17", "the program starts here"]);
});

test("a callback isn't where the program starts, and who is known to call it is shown", async ({ page }) => {
  await known(page, (f) => Object.assign(f, { entry: "name", others: true, more: 0, goes_on: false }, f.side === "before" ? { callers: [], way: [], goes_on: true } : { callers: [{ ...MAIN, lines: 1 }], way: [{ ...MAIN, lines: 1 }] }));
  await slides(page, bare);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  const who = page.locator(".sl-who"), ask = stack(page).getByRole("button", { name: "Who calls it?" });
  await expect(stack(page)).not.toContainText(/program starts/);
  await ask.click();
  await expect(who).toContainText("By its name, uart_send() is called from outside this code");
  await expect(who).not.toContainText(/program starts/);
  await next(page).click();
  await moment(page, 2).click();
  await expect(stack(page).getByRole("listitem")).toHaveText(["mainmain.c:11", "→uart_senduart.c:17"]);
  await ask.click();
  await expect(who).toContainText("1 function outside tests is known to call uart_send(). There may be others.");
  await expect(who.locator("li")).toHaveText(["mainmain.c:11"]);
});

test("functions that call are counted, and one that does so on several lines says so", async ({ page }) => {
  await known(page, (f) => Object.assign(f, { callers: [{ ...MAIN, lines: 3 }], more: 0, others: false, way: [{ ...MAIN, lines: 3 }], goes_on: false }));
  await slides(page, bare);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page).getByRole("listitem")).toHaveText(["mainmain.c:11 and 2 more", "→uart_senduart.c:15"]);
  await stack(page).getByRole("button", { name: "Who calls it?" }).click();
  const who = page.locator(".sl-who");
  await expect(who).toContainText("1 function outside tests is known to call uart_send(). A call through a pointer would not be among them.");
  await expect(who.locator("li")).toHaveText(["mainmain.c:11 and 2 more"]);
  await expect(page.locator("body")).not.toContainText(/the only call/);
});

test("the call stack keeps its height when its callers come late, and they are asked for once for an explanation", async ({ page }) => {
  let asked = 0, people: string[] = [], go = () => {};
  const wait = new Promise<void>((done) => { go = done; });
  await known(page, (f) => Object.assign(f, { callers: [{ ...MAIN, lines: 1 }], more: 0, others: false, way: [{ ...MAIN, lines: 1 }], goes_on: false }));
  await page.route("**/api/reviews/*/callers", async (route) => { asked++; if (asked === 1) await wait; await route.fallback(); });
  await slides(page, (v) => { bare(v); v.batches[1].reviewed_by = people; });
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  const high = async () => (await stack(page).boundingBox())!.height, was = await high();
  await expect(stack(page)).toContainText("looking for callers");
  await expect(stack(page)).not.toContainText("outside functions");               // nobody knows that yet
  await page.waitForTimeout(1200);
  go();
  await expect(stack(page)).toContainText("mainmain.c:11");
  expect(await high()).toBe(was);
  people = ["bob"];                                                              // somebody marks another batch
  const again = page.waitForResponse((r) => SLIDES.test(r.url()));
  await page.getByRole("button", { name: "Comment", exact: true }).first().click();
  await page.locator(".sl-topic.open").getByPlaceholder("Leave a comment…").fill("Seen.");
  await page.locator(".sl-topic.open .composer").getByRole("button", { name: "Comment" }).click();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await again;
  await page.waitForTimeout(500);
  expect(asked).toBe(1);
  await expect(stack(page)).toContainText("mainmain.c:11");
  expect(await high()).toBe(was);
});

test("the call stack is always called that, with Who calls it? in one place", async ({ page }) => {
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE), [, second, third, last] = s.scene.now.steps;
    delete second.runs![0].stack;                                                // the callers alone are known
    third.runs = [{ line: null }];
    last.runs![0].stack = "L";
    s.stacks.push(...longest().stacks);
    v.batches[0].scene = s;
  });
  await page.goto(`${await review(page)}/b/1#solution`);
  const ask = stack(page).getByRole("button", { name: "Who calls it?" }), places = new Set<string>(), said = new Set<string>();
  for (const size of SIZES) {
    await page.setViewportSize(size);
    if (size.width < 821) await page.getByRole("button", { name: "Animation", exact: true }).click();
    places.clear();
    for (const n of [1, 2, 3, 4]) {
      if (size.width < 821 && n > 1) await page.getByRole("button", { name: "Animation", exact: true }).click();
      await moment(page, n).click();
      if (size.width < 821) await page.getByRole("button", { name: "Code", exact: true }).click();
      await expect(stack(page).getByRole("heading")).toHaveText("Call stack");
      said.add((await when(page).textContent())!);
      await expect(ask).toBeInViewport({ ratio: 1 });
      const at = (await ask.boundingBox())!, all = (await stack(page).boundingBox())!;
      expect(at.y >= all.y && at.y + at.height <= all.y + all.height, `${size.width}, moment ${n}`).toBe(true);
      await expect(stack(page).locator(".sl-frame").last()).toBeInViewport({ ratio: 0.9 });
      places.add(JSON.stringify([at, all]));
    }
    expect([...places], `at ${size.width}`).toHaveLength(1);
    if (size.width > 820) expect(await linesSeen(page)).toBeGreaterThanOrEqual(7);
    expect(await fits(page)).toEqual([]);
  }
  expect([...said].sort()).toEqual(["comes next", "last ran", "new code"]);
  await page.setViewportSize(SIZES[0]);
  await moment(page, 1).click();
  const x = async () => [(await stack(page).getByRole("heading").boundingBox())!.x, (await ask.boundingBox())!.x], left = await x();
  await page.goto("about:blank");
  await page.unroute(SLIDES);
  await slides(page, bare);                                                       // one row, where no path is known: the same column
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page)).toContainText("In uart_send()");
  expect(await x()).toEqual(left);
});

test("the answer to Who calls it? is closed with Close and with Escape, and the callers that are counted open it", async ({ page }) => {
  await slides(page, bare);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  const who = page.locator(".sl-who"), ask = stack(page).getByRole("button", { name: "Who calls it?" });
  await ask.click();
  await who.getByRole("button", { name: "Close" }).click();
  await expect(who).toHaveCount(0);
  await expect(ask).toBeFocused();
  await change(page).getByRole("button", { name: "Full size" }).click();
  await ask.click();
  await expect(who).toHaveCount(1);
  await page.keyboard.press("Escape");                                           // the innermost first
  await expect(who).toHaveCount(0);
  await expect(change(page).getByRole("button", { name: "Full size" })).toHaveAttribute("aria-pressed", "true");
  await page.keyboard.press("Escape");
  await expect(change(page).getByRole("button", { name: "Full size" })).toHaveAttribute("aria-pressed", "false");
  await slides(page, (v) => { v.batches[0].scene = structuredClone(LONG_WRITE); delete v.batches[0].scene!.scene.before!.steps[1].runs![1].stack; });
  await page.reload();
  await moment(page, 2).click();
  await stack(page).getByRole("button", { name: "Who calls it?" }).click();
  await expect(who.locator("li")).toHaveCount(2);
});

test("a line outside C and C++ functions is told in plain words", async ({ page }) => {
  await page.route("**/api/reviews/*/callers", async (route) => {
    const res = await route.fetch();
    await route.fulfill({ response: res, json: { functions: [], included: { "include/hal/regs.h": "hal/regs.c" } } });
  });
  let path = "include/hal/regs.h";
  await slides(page, (v) => { bare(v); v.batches[0].scene!.scene.code[0].path = path; });
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page)).toHaveText("Call stackregs.h:15, in a header. No function here.");
  path = "CMakeLists.txt";
  await page.reload();
  await moment(page, 2).click();
  await expect(stack(page)).toHaveText("Call stackCMakeLists.txt:15, not C or C++ code.");
});

test("in a narrower window Side by side is remembered, and opens Full size for nobody", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1`);
  const both = change(page).getByRole("button", { name: "Side by side" }), full = change(page).getByRole("button", { name: "Full size" }), two = page.locator(".gd-two");
  await both.click();
  await expect(two.first()).toBeVisible();
  await next(page).click();
  await expect(full).toHaveAttribute("aria-pressed", "false");
  await expect(two).toHaveCount(0);
  await full.click();
  await expect(two.first()).toBeVisible();
  await page.reload();
  await expect(full).toHaveAttribute("aria-pressed", "false");
  await expect(full).toHaveAttribute("title", "Side by side, as you chose");
  await full.click();
  await expect(both).toHaveAttribute("aria-pressed", "true");
  await expect(two.first()).toBeVisible();
  await both.click();                                                            // and so is the other choice
  await expect(two).toHaveCount(0);
  await page.reload();
  await full.click();
  await expect(change(page)).toBeVisible();
  await expect(two).toHaveCount(0);
});

test("the overview says all of what a system does where there is room", async ({ page }) => {
  const does = "Runs the commands that a person types, reads what they give, and prints what comes back";
  await slides(page, (v) => { v.systems = [...v.systems, { ...v.systems[1], name: "top level" }].map((s) => ({ ...s, does })); });
  const base = await review(page), cut = () => page.locator(".sl-sys small").evaluateAll((all) => all.map((e) => Math.round((e.scrollHeight - e.clientHeight) / 17)));
  for (const size of [...DESKTOP].reverse()) {
    await page.setViewportSize(size);
    await page.goto(base);
    await expect(page.locator(".sl-sys")).toHaveCount(5);
    expect(await cut(), `at ${size.width}`).toEqual([0, 0, 0, 0, 0]);
    expect(await page.locator(".sl-map").evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(0);
  }
});

declare const process: { env: Record<string, string | undefined> };
const SHOTS = process.env.SCENE_SHOTS;                        // a folder, for pictures of them
for (const size of [...SIZES, { width: 390, height: 844 }]) {
  const open = async (page: Page, scene: SceneView) => {
    await page.setViewportSize(size);
    await slides(page, (v) => { v.batches[0].scene = scene; });
    await page.goto(`${await review(page)}/b/1`);
    if (size.width < 821) await page.getByRole("button", { name: "Animation", exact: true }).click();
    await expect(page.locator(".sl-picture svg")).toBeVisible();
  };
  const both = async (page: Page, name: string) => {
    for (const mode of SHOTS ? ["light", "dark"] as const : []) { await theme(page, mode); await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-${name}-${mode}.png` }); }
  };
  test(`a name that starts with a sign stays whole in a picture at ${size.width}x${size.height}`, async ({ page }) => {
    await open(page, signs());
    const words = await page.locator(".sl-picture tspan").allTextContents();
    for (const w of [".gitconfig", "--force", "/etc", "_start", ".bashrc"]) expect(words, w).toContain(w);
    await both(page, "label");
  });
  test(`the line of the present moment runs through no words at ${size.width}x${size.height}`, async ({ page }) => {
    await open(page, timeline());
    await moment(page, 3).click();
    const crossed = await page.locator(".sl-picture svg").evaluate((svg) => {
      const words = [...svg.querySelectorAll("text")].map((t) => [t.textContent, t.getBoundingClientRect()] as const), lines = [...svg.querySelectorAll(".sc-present")].map((l) => l.getBoundingClientRect());
      const x = lines[0].left, met = words.filter(([, w]) => w.left < x && w.right > x);
      return { met: met.map(([t]) => t), through: met.filter(([, w]) => lines.some((l) => l.top < w.bottom - w.height * 0.2 && l.bottom > w.top + w.height * 0.2)).map(([t]) => t) };
    });
    expect(crossed).toEqual({ met: ["2nd start, /LTCG"], through: [] });
    await both(page, "timeline");
  });
}

/** How much of the call stack is empty under all that it shows. */
const under = (page: Page) => page.evaluate(() => { const box = document.querySelector(".sl-stack")!.getBoundingClientRect(); return Math.round(box.bottom - Math.max(...[...document.querySelectorAll(".sl-stack .sl-frame, .sl-stack > div")].map((e) => e.getBoundingClientRect().bottom))); });
for (const size of [...SIZES, { width: 390, height: 844 }])
  test(`the call stack keeps no room for nothing, at ${size.width}x${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await slides(page, (v) => { animated(v); v.batches[1].scene = null; });
    const base = await review(page), phone = size.width < 821, highs = new Set<number>(), look = async (what: string) => {
      expect(await under(page), what).toBeLessThan(20);
      if (await stack(page).locator(".sl-frame.here").count()) expect(await stack(page).evaluate((el) => {             // the function that runs is in sight, however long the way to it
        const box = el.getBoundingClientRect(), here = el.querySelector(".sl-frame.here")!.getBoundingClientRect();
        return here.top >= box.top - 1 && here.bottom <= box.bottom + 1;
      }), what).toBe(true);
      highs.add(Math.round((await stack(page).boundingBox())!.height));
      expect(await fits(page), what).toEqual([]);
    };
    for (const where of ["issue", "solution"]) {
      await page.goto(`${base}/b/1#${where}`);
      for (const n of [1, 2, 3]) {
        if (phone) await page.getByRole("button", { name: "Animation", exact: true }).click();
        await moment(page, n).click();
        if (phone) await page.getByRole("button", { name: "Code", exact: true }).click();
        await look(`animated, ${where}, moment ${n}`);
      }
      if (SHOTS) for (const mode of ["light", "dark"] as const) { await theme(page, mode); await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-stack-animated-${where}-${mode}.png` }); }
      expect([...highs], `animated, ${where}`).toHaveLength(1);
    }
    highs.clear();
    for (const where of ["issue", "solution"]) {
      await page.goto(`${base}/b/2#${where}`);
      if (phone) await page.getByRole("button", { name: "Code", exact: true }).click();
      await expect(stack(page).locator(".sl-frame.here")).toBeVisible();
      for (const top of [0, 200, 5000]) {
        await code(page).evaluate((e, top) => { e.scrollTop = top; }, top);
        await page.waitForTimeout(150);
        await look(`without an animation, ${where}, at ${top}`);
      }
      if (SHOTS) for (const mode of ["light", "dark"] as const) { await theme(page, mode); await page.screenshot({ path: `${SHOTS}/${size.width}x${size.height}-stack-none-${where}-${mode}.png` }); }
    }
    expect([...highs], "without an animation").toHaveLength(1);
  });

/** The scene of a long write with `n` functions on the way to the line that runs, at every moment; with long names, none of which has room beside another. */
const ways = (n: number) => (v: SlidesView) => {
  const s = structuredClone(LONG_WRITE), long = Array.from({ length: 8 }, (_, i) => ({ name: `service_layer_forward_message_${i}`, path: `service/forwarding_layer_${i}.c`, line: 100 + i }));
  const three = s.stacks[0].frames, frames = n > 3 ? [...long.slice(0, n - 1), three.at(-1)!] : three.slice(-n);
  s.stacks = s.stacks.map((x) => ({ ...x, goes_on: false, frames }));
  s.scene.now.steps.at(-1)!.runs![0].stack = "S2";
  v.batches[0].scene = s;
};
/** The functions of the call stack, and which of them are in sight whole. */
const whole = (page: Page) => stack(page).evaluate((el) => {
  const box = el.getBoundingClientRect();
  return [...el.querySelectorAll(".sl-frame")].flatMap((f, i) => { const b = f.getBoundingClientRect(); return b.top >= box.top - 1 && b.bottom <= box.bottom + 1 ? [i] : []; });
});
for (const height of [844, 760]) for (const n of [1, 3, 9])
  test(`on a phone of 390x${height} a path of ${n} function${n > 1 ? "s" : ""} shows how execution got there`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height });
    await slides(page, ways(n));
    if (n === 1) await known(page, (f) => Object.assign(f, { callers: [], more: 0, others: false, way: [], goes_on: false }));
    const base = await review(page), highs = new Set<number>();
    let topics = 0;
    for (const [where, moments] of [["issue", 3], ["solution", 4]] as const) {
      await page.goto(`${base}/b/1#${where}`);
      for (let m = 1; m <= moments; m++) {
        await page.getByRole("button", { name: "Animation", exact: true }).click();
        await moment(page, m).click();
        await page.getByRole("button", { name: "Code", exact: true }).click();
        const what = `${where}, moment ${m}`, up = stack(page).getByRole("button", { name: /more above$/ });
        const all = await stack(page).locator(".sl-frame").count();
        if (n > 1 || all) await expect(stack(page).locator(".sl-frame.here"), what).toBeInViewport({ ratio: 1 });
        else await expect(stack(page), what).toContainText(m === 1 ? "No line runs yet." : "In uart_send()");                   // one alone is told in a sentence
        highs.add(Math.round((await stack(page).boundingBox())!.height));
        if (n > 1) expect(await under(page), what).toBeLessThan(20);                 // there all moments have as long a path
        expect(await fits(page), what).toEqual([]);
        if (n < 4) {
          expect(await whole(page), what).toHaveLength(all);
          await expect(up).toHaveCount(0);
        } else {
          let seen = await whole(page), first = seen[0];
          expect(seen.length, what).toBeGreaterThan(1);
          expect(seen.at(-1), what).toBe(n - 1);
          if (SHOTS && m === 2) for (const mode of ["light", "dark"] as const) { await theme(page, mode); await page.screenshot({ path: `${SHOTS}/390x${height}-stack-${n}-${where}-first-${mode}.png` }); }
          for (; first > 0; first = seen[0]) {                         // each press shows those that come before, and leaves none out
            await expect(up).toHaveText(`${first} more above`);
            expect((await up.boundingBox())!.height, what).toBeGreaterThanOrEqual(32);
            await up.click();
            seen = await whole(page);
            expect(seen.length, what).toBeGreaterThan(1);
            expect(seen[0], what).toBeLessThan(first);
            expect(seen.at(-1), what).toBeGreaterThanOrEqual(first - 1);
          }
          await expect(up).toHaveCount(0);
        }
      }
      if (SHOTS) for (const mode of ["light", "dark"] as const) { await theme(page, mode); await page.screenshot({ path: `${SHOTS}/390x${height}-stack-${n}-${where}-${mode}.png` }); }
      expect(highs.size, where).toBeLessThanOrEqual(n > 1 ? 1 : ++topics);              // a topic without any path has its sentence instead
    }
    expect(Math.max(...highs)).toBeLessThanOrEqual(124);
  });

test("on a phone the names of a longer path have the same room as those of a short one", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let n = 3;
  await slides(page, (v) => { ways(3)(v); if (n > 3) for (const s of v.batches[0].scene!.stacks) s.frames = [...Array(4).fill(s.frames).flat(), ...s.frames]; });
  const base = await review(page), rows = async () => {
    await page.goto(`${base}/b/1`);
    await page.getByRole("button", { name: "Animation", exact: true }).click();
    await moment(page, 2).click();
    await page.getByRole("button", { name: "Code", exact: true }).click();
    return stack(page).evaluate((el) => { const all = [...el.querySelectorAll(".sl-frame")].map((f) => Math.round(f.getBoundingClientRect().top)); return { left: Math.round(el.querySelector("ol")!.getBoundingClientRect().left), shares: new Set(all).size < all.length }; });
  };
  const short = await rows();
  n = 15;
  expect(await rows()).toEqual(short);
  await expect(stack(page).getByRole("button", { name: /^\d+ more above$/ })).toBeVisible();
});

test("on a phone the call stack is as high at every moment", async ({ page }) => {
  await page.setViewportSize(SIZES[2]);
  let own = true;
  await slides(page, (v) => { if (own) animated(v); else bare(v); });
  const base = await review(page);
  for (own of [true, false]) {
    await page.goto(`${base}/b/1`);
    const highs = new Set<number>();
    for (const n of [1, 2, 3]) {
      await page.getByRole("button", { name: "Animation", exact: true }).click();
      await moment(page, n).click();
      await page.getByRole("button", { name: "Code", exact: true }).click();
      highs.add(Math.round((await stack(page).boundingBox())!.height));
    }
    expect([...highs], own ? "with paths" : "without").toHaveLength(1);
  }
});

test("the call stack is as high as the highest of its topic, and the code gets the rest", async ({ page }) => {
  const way = (n: number) => Array.from({ length: n }, (_, i): [string, string, number] => [`service_layer_forward_message_${i}`, `service/forwarding_layer_${i}.c`, 100 + i]);
  let long = 0;
  await slides(page, (v) => {
    const s = structuredClone(LONG_WRITE), frame = ([name, path, line]: [string, string, number]) => ({ name, path, line });
    s.scene.now.steps.pop();
    s.stacks[0].frames = [frame(["logger_write", "service/logger.c", 13]), { name: "uart_send", path: "driver/uart.c", line: null }];
    s.stacks.push({ ...s.stacks[0], id: "S3", frames: [...way(long).map(frame), ...s.stacks[0].frames] });
    s.scene.before!.steps[2].runs![0].stack = "S3";
    v.batches[0].scene = s;
  });
  const base = await review(page), highs = async () => {
    const out = new Set<number>();
    for (const n of [1, 2, 3, 2]) { await moment(page, n).click(); out.add(Math.round((await stack(page).boundingBox())!.height)); }
    return [...out];
  };
  await page.setViewportSize(SIZES[1]);
  await page.goto(`${base}/b/1`);
  const low = await highs(), seen = await linesSeen(page);
  expect(low).toHaveLength(1);
  const empty = () => page.evaluate(() => { const box = document.querySelector(".sl-stack")!.getBoundingClientRect(); return Math.round(box.bottom - Math.max(...[...document.querySelectorAll(".sl-stack .sl-frame, .sl-stack > div")].map((e) => e.getBoundingClientRect().bottom))); });
  expect(await empty()).toBeLessThan(16);
  long = 9;                                                // one moment of the same topic has more
  await page.reload();
  const high = await highs();
  expect(high).toHaveLength(1);
  expect(high[0]).toBeGreaterThan(low[0] + 30);
  expect(await linesSeen(page)).toBeLessThan(seen);
});

test("the call stack is made higher or lower with the mouse and with the keys, and stays so", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page, "guest")}/b/1`);
  await moment(page, 2).click();
  const bar = page.getByRole("separator", { name: "Height of the call stack" }), high = async () => Math.round((await stack(page).boundingBox())!.height);
  const was = await high(), at = (await bar.boundingBox())!;
  await page.mouse.move(at.x + 200, at.y + 3);
  await page.mouse.down();
  await page.mouse.move(at.x + 200, at.y - 47, { steps: 4 });
  await page.mouse.up();
  expect(await high()).toBe(was + 50);
  await bar.focus();
  await page.keyboard.press("ArrowDown");
  expect(await high()).toBe(was + 34);
  expect(await fits(page)).toEqual([]);
  await page.reload();
  await moment(page, 2).click();
  expect(await high()).toBe(was + 34);
  await page.mouse.move(at.x + 200, (await bar.boundingBox())!.y + 3);           // a finger's drag that the system takes over ends there
  await page.mouse.down();
  await page.mouse.move(at.x + 200, at.y - 20, { steps: 2 });
  const then = await high();
  await bar.dispatchEvent("pointercancel", { pointerId: 1 });
  await page.mouse.move(at.x + 200, at.y - 90, { steps: 2 });
  expect(await high()).toBe(then);
  await page.mouse.up();
});

test("a call stack made high elsewhere leaves the code its lines, at every size", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  const full = change(page).getByRole("button", { name: "Full size" }), bar = page.getByRole("separator", { name: "Height of the call stack" });
  await full.click();
  const at = (await bar.boundingBox())!;
  await page.mouse.move(at.x + 200, at.y + 3);
  await page.mouse.down();
  await page.mouse.move(at.x + 200, at.y - 600, { steps: 4 });
  await page.mouse.up();
  expect((await stack(page).boundingBox())!.height).toBeGreaterThan(500);
  const enough = async (where: string) => { expect(await linesSeen(page), where).toBeGreaterThanOrEqual(7); expect(await fits(page), where).toEqual([]); };
  await enough("in Full size");
  await page.keyboard.press("Escape");
  await enough("after Full size");
  await resized(page, SIZES[0]);
  await enough("in a smaller window");
  await page.reload();
  await moment(page, 2).click();
  await enough("after a reload");
});

test("Looks good marks a batch reviewed, on its tab and on the overview, and can be taken back", async ({ page }) => {
  const base = await review(page);
  await page.goto(`${base}/b/2#solution`);
  await page.getByRole("button", { name: "Looks good" }).click();
  await expect(page.locator(".sl-topic")).toContainText(["", "Looks good"]);
  await expect(tabs(page).getByRole("link", { name: /Logger level/ })).toHaveAccessibleName("Logger level reviewed");
  await tabs(page).getByRole("link", { name: "Overview" }).click();
  await expect(page.getByRole("heading", { name: "1 of 4 reviewed" })).toBeVisible();
  await page.goto(`${base}/b/2#solution`);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("button", { name: "Looks good" })).toBeVisible();
});

test("a line and a topic take a comment, and Ask AI begins one to the AI", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1#solution`);
  await page.locator('.gd-line[data-new="18"]').click();
  const box = page.locator(".gd-thread").getByPlaceholder("Leave a comment…");
  await expect(box).toBeFocused();
  await box.fill("Why two?");
  await page.keyboard.press("ArrowRight");                                       // in a box the keys are the box's
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await page.locator(".gd-thread").getByRole("button", { name: "Comment" }).click();
  await expect(page.locator(".gd-thread .thread")).toContainText("Why two?");
  await page.locator(".sl-topic").getByRole("button", { name: "Comment", exact: true }).click();
  await page.locator(".sl-topic").getByPlaceholder("Leave a comment…").fill("Good.");
  await page.locator(".sl-topic .composer").getByRole("button", { name: "Comment" }).click();
  await expect(page.locator(".sl-topic .thread")).toContainText("Good.");
});

test("Ask AI asks: about the line that runs, or the one that is read, and says who sees it", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await moment(page, 2).click();
  await expect.poll(() => inView(page)).toBe(true);
  const uart = file(page, "driver/uart.c"), box = page.locator(".gd-thread .gd-box");
  await uart.getByRole("button", { name: "Ask AI" }).click();
  await expect(page.locator(".gd-thread").filter({ has: page.locator(".gd-box") })).toHaveAttribute("data-thread", "driver/uart.c|new|17");
  await expect(box.getByPlaceholder("Ask about uart_send()")).toBeFocused();
  await expect(box.getByRole("button", { name: "Ask", exact: true })).toBeVisible();
  await expect(box).toContainText("Everyone in this review sees the question and the answer.");
  await expect(stack(page).getByRole("button", { name: "Who calls it?" })).toBeVisible();
  await expect(box.getByRole("button", { name: "Who calls it?" })).toHaveCount(0);
  expect(await fits(page)).toEqual([]);
  const sent = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/comments"));
  await page.route("**/comments", (route) => (route.request().method() === "POST" ? route.fulfill({ status: 503, json: { detail: "Not now" } }) : route.fallback()));
  await box.getByRole("textbox").fill("Why 64?");
  await page.reload();                                                           // a question stays one
  await box.getByRole("button", { name: "Ask", exact: true }).click();
  expect((await sent).postDataJSON().body).toBe("@tortoise Why 64?");
  await box.getByRole("button", { name: "Discard" }).click();
  await code(page).evaluate((e) => { e.scrollTo(0, e.scrollHeight); });
  const card = page.locator(".sl-topic.open");
  await card.getByRole("button", { name: "Ask AI" }).click();
  await expect(card.getByPlaceholder("Ask about the solution")).toBeFocused();
  await expect(card.getByRole("button", { name: "Ask", exact: true })).toBeVisible();
  await expect(card).toContainText("Everyone in this review sees the question and the answer.");
  await card.getByRole("button", { name: "Comment", exact: true }).click();
  await expect(card.getByPlaceholder("Leave a comment…")).toBeVisible();
});

test("where no call stack stands under the code, a question about a line has Who calls it?", async ({ page }) => {
  await page.goto(`${await review(page)}/b/1#solution`);
  await expect(stack(page)).toHaveCount(0);
  await page.locator('.gd-line[data-new="18"]').click();
  const box = page.locator(".gd-thread .gd-box");
  await box.getByRole("button", { name: "Ask AI" }).click();
  await box.getByRole("button", { name: "Who calls it?" }).click();
  await expect(box.locator(".sl-who li")).toHaveText(["logger_writelogger.c:13", "logger_flushlogger.c:22"]);
  expect(await fits(page)).toEqual([]);
});

test("Ask AI is about the line at the reading line when the lit one is out of sight", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  const uart = file(page, "driver/uart.c"), line = Number(await marked(page).getAttribute("data-old"));
  await expect(uart.locator(".sl-gap").first()).toBeVisible();                   // the file's text is here
  while (await uart.locator(".sl-gap").count()) await uart.locator(".sl-gap").first().getByRole("button", { name: /^Show all/ }).click();
  await code(page).hover();
  await page.mouse.wheel(0, -5000);
  await expect.poll(() => code(page).evaluate((e) => e.scrollTop)).toBe(0);
  await uart.getByRole("button", { name: "Ask AI" }).click();
  const no = Number((await page.locator(".gd-thread").filter({ has: page.locator(".gd-box") }).getAttribute("data-thread"))!.split("|")[2]);
  expect(no).toBeLessThan(line - 4);
});

test("on a phone a slide has three tabs, with its controls below", async ({ page }) => {
  await page.setViewportSize(SIZES[2]);
  await slides(page, animated);
  await page.goto(await review(page));
  await expect(page.locator(".sl-map")).toBeHidden();
  await page.getByRole("button", { name: "Show the map" }).click();
  await expect(page.locator(".sl-map")).toBeVisible();
  await next(page).click();
  const views = page.getByRole("group", { name: "What the slide shows" });
  await expect(views.getByRole("button")).toHaveText(["Explanation", "Animation", "Code"]);
  await expect(play(page)).toBeHidden();
  await views.getByRole("button", { name: "Animation" }).click();
  await expect(page.locator(".sl-picture")).toBeVisible();
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await views.getByRole("button", { name: "Code" }).click();
  await expect(change(page)).toBeVisible();
  await tabs(page).getByRole("link", { name: "Engine steps by 3" }).click();
  await expect(views.getByRole("button")).toHaveText(["Explanation", "Code"]);
  await expect(views.getByRole("button", { name: "Explanation" })).toHaveAttribute("aria-pressed", "true");
});

test("nothing the server sends to a reviewer's browser holds a finding, a check, a verdict or a point, wherever they go", async ({ page }) => {
  const base = await review(page), id = base.split("/").at(-1), at = (what: string) => `/api/reviews/${id}/${what}`;
  await forget(page);
  const json = async (what: string) => (await page.request.get(at(what))).json();
  const mine = await json("slides") as SlidesView, found = await json("findings") as { title: string }[], words = new Set<string>();
  /** The sentences the creator alone is told. */
  const sentences = (x: unknown): void => {
    if (typeof x === "string") { if (/\s\S+\s/.test(x) && x.length > 24) words.add(x); } else if (x && typeof x === "object") Object.values(x).forEach(sentences);
  };
  mine.batches.forEach((b) => { sentences(b.points); sentences(b.more); });
  found.forEach((f) => sentences(f.title));
  const seen = JSON.stringify(mine, (k, x) => (k === "points" || k === "more" ? undefined : x));
  const secret = [...words].filter((w) => !seen.includes(JSON.stringify(w).slice(1, -1)));                    // what a topic says too is no secret
  expect(secret.length).toBeGreaterThan(8);
  const say = async (body: string, anchor_kind = "review", anchor = {}, parent_id?: number) => (await (await page.request.post(at("comments"), { data: { body, anchor_kind, anchor, parent_id } })).json()).id as number;
  await say("Is 64 enough?");
  const discussed = [await say("The finding is right.", "finding", { kind: "k", title: found[0].title }), await say("The check is done.", "check", { key: "c1" }), await say("The story is long.", "story", { id: "S1" })];
  for (const id of discussed) await say("And an answer to it.", "review", {}, id);

  await page.goto("about:blank");
  await review(page, "ana");
  const asked: string[] = [], bodies: Promise<[string, string]>[] = [];
  page.on("request", (r) => { const p = new URL(r.url()).pathname; if (p.startsWith("/api/")) asked.push(`${r.method()} ${p}`); });
  page.on("response", (r) => { const p = new URL(r.url()).pathname; if (p.startsWith("/api/") && !p.endsWith("/events")) bodies.push(r.text().then((t) => [p, t], () => [p, ""])); });
  await page.goto(base);
  for (const _ of STOPS) await next(page).click();
  await next(page).click();
  await page.getByRole("link", { name: /^Comments/ }).click();
  await expect(page.getByText("Is 64 enough?")).toBeVisible();
  const none = async () => expect(await page.locator("main").innerText()).not.toMatch(/The finding is right|The check is done|The story is long|And an answer to it|Explore/);
  await none();
  await expect(tabs(page).getByRole("link", { name: "Overview" })).toHaveAccessibleName(/^Overview\s*1 open comment$/);
  await page.getByRole("link", { name: /^Overview/ }).click();
  await expect(page.getByRole("link", { name: /^Comments/ })).toHaveText("Comments 1");
  await page.goto(`${base}#comment-${discussed[0]}`);
  await expect(page.getByText("There is no such comment in this review.")).toBeVisible();
  await none();
  await tabs(page).getByRole("link", { name: SHORTS[0] }).click();
  await page.getByRole("button", { name: "Comment", exact: true }).first().click();
  await page.locator(".gd-box textarea").fill("From a reviewer");
  await page.locator(".gd-box").getByRole("button", { name: "Comment", exact: true }).click();
  await expect(page.locator(".sl-topic.open .thread")).toContainText("From a reviewer");
  for (const item of ["Swarm…", "Design context…"]) {
    await (await reviewMenu(page)).getByRole("menuitem", { name: item }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.waitForLoadState("networkidle");
    await page.keyboard.press("Escape");
  }
  await (await reviewMenu(page)).getByRole("menuitem", { name: /^AI calls used/ }).click();
  await expect(page.getByRole("dialog", { name: "AI usage" })).toContainText("You today:");
  await expect(page.getByText("All calls")).toHaveCount(0);                                                   // what was sent holds findings
  await page.keyboard.press("Escape");
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.waitForLoadState("networkidle");
  expect(asked.filter((p) => /\/(findings|marks|unmarks|checks|guided|reading|stories|overview|board|names|locate|calls|requests\.zip)(\/|$)/.test(p))).toEqual([]);
  const got = await Promise.all(bodies);
  for (const what of ["slides", "callers", "comments", "drift", "ticks"]) expect(got.filter(([p, t]) => p.endsWith(`/${what}`) && t), what).not.toEqual([]);
  for (const [path, body] of got) {
    expect(body, path).not.toMatch(/The finding is right|The check is done|The story is long|And an answer to it/);
    expect(secret.filter((w) => body.includes(JSON.stringify(w).slice(1, -1))), path).toEqual([]);
    expect(body.match(/"(points|more|verdict|finding|finding_id|severity|unjudged|to_check|taken_out)":(?!null|\d)/g) ?? [], path).toEqual([]);
  }
  await forget(page);
});

test("a reviewer's browser gets and asks for nothing that is the creator's, and everything has a name", async ({ page }) => {
  const asked: string[] = [], base = await review(page, "ana");
  let got: SlidesView | null = null;
  page.on("request", (r) => asked.push(new URL(r.url()).pathname));
  await slides(page, (v) => { got = structuredClone(v); animated(v); });
  await page.goto(base);
  for (const _ of STOPS) await next(page).click();
  expect(got!.role).toBe("reviewer");
  expect(got!.batches.map((b) => [b.points, b.more])).toEqual(SHORTS.map(() => [null, null]));
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expectNamed(page);
  await tabs(page).getByRole("link", { name: SHORTS[0] }).click();
  await moment(page, 2).click();
  await expectNamed(page);
  await page.waitForLoadState("networkidle");
  expect(asked.filter((p) => /\/(findings|marks|checks|guided|reading|stories|board)(\/|$)/.test(p))).toEqual([]);
  expect(asked.filter((p) => p.endsWith("/callers"))).toHaveLength(1);
  const text = await page.locator("main").innerText();
  expect(text.match(/\b(thread|story|stories|flow|piece)\b|\bslide-|\b[SP]\d+\b/gi) ?? []).toEqual([]);
});

for (const size of DESKTOP)
  test(`the code is wide and high enough to read at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await slides(page, animated);
    await page.goto(`${await review(page)}/b/1`);
    const box = async (at: Locator) => (await at.boundingBox())!;
    expect((await box(code(page))).width).toBeGreaterThan(780);
    expect((await box(code(page))).height).toBeGreaterThan(size.height * 0.2);
    expect((await box(page.locator(".sl-picture"))).height).toBeGreaterThan(200);
  });

for (const [who, words] of [["guest", "Suggested by AI. Not confirmed by the creator."], ["demo", "Suggested by AI. Reviewers read that you haven't confirmed it."]])
 test(`the words of a picture are large enough to read in a small window, and the code keeps seven lines, for ${who}`, async ({ page }) => {
  test.setTimeout(240_000);
  const scenes = readdirSync(SAMPLES).filter((f) => f.endsWith(".json")).map((f) => [f, JSON.parse(readFileSync(SAMPLES + f, "utf8")).scene as Scene] as const);
  let scene: SceneView = LONG_WRITE;
  await slides(page, (v) => { v.batches[0].scene = scene; });
  const base = await review(page, who);
  for (const [name, view] of [["the densest", densest()], ["the longest", longest()], ["long write", LONG_WRITE], ...scenes.map(([f, s]) => [f, { scene: s, rows: [], key: f, stacks: [], by: "", tag: "" }] as const)] as const) {
    scene = view as SceneView;
    await page.goto("about:blank");                                              // the same address again would not be loaded again
    await page.goto(`${base}/b/1#solution`);
    await expect(page.locator(".sl-bar")).toHaveCount(scene.scene.now.steps.length);
    const steps = await page.locator(".sl-bar").count(), high = (await page.locator(".sl-picture").boundingBox())!.height;
    for (let n = 1; n <= steps; n++) {
      await moment(page, n).click();
      const least = await page.locator(".sl-picture svg").evaluate((svg: SVGSVGElement) => svg.getScreenCTM()!.a * Math.min(...[...svg.querySelectorAll("text")].map((t) => parseFloat(getComputedStyle(t).fontSize))));
      expect(least, `${name}, moment ${n}`).toBeGreaterThanOrEqual(11);
      expect((await page.locator(".sl-picture").boundingBox())!.height, name).toBe(high);
    }
    expect(high, name).toBeGreaterThanOrEqual(226);
    expect(high, name).toBeLessThanOrEqual(290);
    expect(await linesSeen(page), name).toBeGreaterThanOrEqual(7);
    expect(await fits(page), name).toEqual([]);
    if (who === "guest") expect(await page.locator(".sl-tell").evaluate((e) => e.scrollHeight - e.clientHeight), name).toBeLessThanOrEqual(0);
    await expect(page.locator(".sl-film")).toContainText(words);
  }
});

test("an animation doesn't go on by itself when its topic is come back to", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await back(page).click();
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await expect(play(page)).toHaveText("Play");
  await page.waitForTimeout(1500);
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");
});

test("after a click on Start or Next Space plays; pressed with the keyboard they keep the focus", async ({ page }) => {
  await slides(page, animated);
  await page.goto(await review(page));
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await page.keyboard.press("Space");
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await expect(play(page)).toHaveText("Pause");
  await next(page).click();
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await page.keyboard.press("Space");
  await expect(topic(page)).toHaveText(STOPS[1][0]);
  await expect(play(page)).toHaveText("Pause");
  await next(page).focus();
  for (const [title] of STOPS.slice(2, 5)) {
    await page.keyboard.press("Enter");
    await expect(topic(page)).toHaveText(title);
    await expect(next(page)).toBeFocused();
  }
});

test("the keys can be switched off, and one that is held counts once", async ({ page }) => {
  await slides(page, animated);
  await page.goto(await review(page));
  await expect(next(page)).toBeVisible();
  await page.waitForLoadState("networkidle");                                      // the first press of one that is held is the one that counts
  await page.keyboard.down("ArrowRight");
  for (let i = 0; i < 4; i++) await page.keyboard.down("ArrowRight");
  await page.keyboard.up("ArrowRight");
  await expect(topic(page)).toHaveText(STOPS[0][0]);
  await page.keyboard.down("Space");
  await page.keyboard.down("Space");
  await page.keyboard.up("Space");
  await expect(play(page)).toHaveText("Pause");
  await expect(next(page)).toHaveAttribute("title", /\(→\)$/);
  await page.getByRole("button", { name: /^Review menu/ }).click();
  await page.getByRole("menuitemcheckbox", { name: /Single-key shortcuts/ }).click();
  await expect(next(page)).not.toHaveAttribute("title", /→/);
  await page.locator("h1").click();
  await page.keyboard.press("ArrowRight");
  await page.waitForTimeout(300);
  await expect(topic(page)).toHaveText(STOPS[0][0]);
});

test("a line that a topic speaks of has a quiet mark until something runs", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await expect(marked(page)).toHaveCount(1);
  await expect(lit(page)).toHaveCount(0);
  await expect.poll(() => inView(page, "marked")).toBe(true);
  await moment(page, 2).click();
  await expect(lit(page)).toHaveCount(1);
  await expect(marked(page)).toHaveCount(0);
});

test("the overview fits with six systems and its legend, and seven tabs whose names don't fit are numbers", async ({ page }) => {
  await slides(page, (v) => {
    const four = v.systems;
    v.systems = [...four, ...["storage/engine", "top level"].map((name, i) => ({ ...four[1], name, does: "Keeps what the others hand over, for as long as anybody may still ask for it", batches: [1 + i, 3, 4] }))];
    v.batches.push(...[5, 6, 7].map((n) => ({ ...v.batches[0], n, key: `more-${n}`, short: `One more batch, no. ${n}` })));
  });
  await page.goto(await review(page));
  const map = page.locator(".sl-map"), nav = tabs(page);
  expect(await map.evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(0);
  await expect(map.getByText("Green: you have reviewed it.")).toBeInViewport({ ratio: 1 });
  expect(await page.locator(".sl-list").evaluate((e) => e.scrollHeight - e.clientHeight)).toBeLessThanOrEqual(0);
  expect(await fits(page)).toEqual([]);
  await expect(nav).toHaveAttribute("data-more", "");                              // as numbers they fit
  await page.locator(".sl-list a").last().click();
  await expect(nav.locator("[aria-current]")).toBeInViewport({ ratio: 1 });
});

test("Start goes on with the first batch that isn't reviewed, and steps back when all are", async ({ page }) => {
  const base = await review(page);
  let done: string[] = [];
  await page.route("**/api/reviews/*/ticks", async (route) => {
    const res = await route.fetch(), j = await res.json();
    await route.fulfill({ response: res, json: { ...j, batches: done } });
  });
  let keys: string[] = [];
  await slides(page, (v) => { keys = v.batches.map((b) => b.key); });
  await page.goto(base);
  await expect(next(page)).toHaveAccessibleName("Start with Long writes refused");
  const stands = await next(page).boundingBox();
  done = [keys[0], keys[2]];
  await page.reload();
  await expect(next(page)).toHaveAccessibleName("Continue with Logger level");
  await next(page).click();
  await expect(topic(page)).toHaveText("No log level");
  done = keys;
  await page.goto(base);
  await expect(page.getByRole("heading", { name: "All 4 reviewed" })).toBeVisible();
  await expect(next(page)).toHaveAccessibleName("All 4 reviewed Look again");
  await expect(next(page)).toHaveClass(/quiet/);
  expect(await next(page).boundingBox()).toEqual(stands);
});

test("Next, Back and Play name their keys, and Next says all of where it goes", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1`);
  await expect(next(page)).toHaveAttribute("title", "Next: the solution, Long writes are refused and counted (→)");
  await expect(next(page)).toHaveAccessibleName("Next: the solution Long writes are refused and counted");
  await expect(back(page)).toHaveAttribute("title", "Back (←)");
  await expect(play(page)).toHaveAttribute("title", "Play the animation (Space)");
});

for (const name of ["light", "dark"] as const)
  test(`what is written on the line that runs is easy to read, and the clicked moment stays blue: ${name}`, async ({ page }) => {
    await slides(page, animated);
    await page.goto(`${await review(page)}/b/1#solution`);
    await theme(page, name);
    await moment(page, 2).click();                                               // the pointer stays on it
    const blue = await moment(page, 1).evaluate((e) => getComputedStyle(e, "::before").backgroundColor);
    expect(await moment(page, 2).evaluate((e) => getComputedStyle(e, "::before").backgroundColor)).toBe(blue);
    const low = await lit(page).evaluate((line) => {
      const rgb = (c: string) => c.match(/[\d.]+/g)!.map(Number);
      const light = (c: string) => { const [r, g, b] = rgb(c).map((x) => (x /= 255) <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
      const ratio = (a: string, b: string) => { const [x, y] = [light(a), light(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
      const under = getComputedStyle(line).backgroundColor, out: string[] = [], probe = document.createElement("span");
      line.append(probe);
      for (const e of [...line.querySelectorAll<HTMLElement>(".was, .no:not(.gone), .sg")]) { const r = ratio(getComputedStyle(e).color, under); if (r < 4.5) out.push(`${e.className} ${r.toFixed(2)}`); }
      for (const k of ["kw", "ty", "num", "str", "cm", "fn", "mc", "pp"]) { probe.className = `hl-${k}`; const r = ratio(getComputedStyle(probe).color, under); if (r < 4.5) out.push(`${k} ${r.toFixed(2)}`); }
      probe.remove();
      return out;
    });
    expect(low).toEqual([]);
  });

test("code this change reaches opens by itself when something was said in it", async ({ page }) => {
  await page.route(COMMENTS, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const res = await route.fetch(), j = await res.json();
    j.push({ id: 9001, review_id: 1, parent_id: null, author: "ana", body: "Is this one checked?", anchor_kind: "line", resolved: false, created_at: "2026-12-28T10:00:00", edited_at: null, ai_meta: null,
      anchor: { path: "//fixture/service/logger.c", line: 13, side: "new", text: "    if (uart_send(lg->uart, msg, len) != 0) {" } });
    await route.fulfill({ response: res, json: j });
  });
  await page.goto(`${await review(page)}/b/1`);
  const reached = change(page).getByRole("button", { name: /^Code this change reaches/ });
  await expect(reached).toHaveAttribute("aria-expanded", "true");
  await expect(reached).toContainText("1 comment");
  await expect(change(page)).toContainText("Is this one checked?");
  await reached.click();
  await expect(reached).toHaveAttribute("aria-expanded", "false");
});

test("writing pauses the animation, and the code stays where it is", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await play(page).click();
  await expect(play(page)).toHaveText("Pause");
  await page.locator('.gd-line[data-new="18"]').click();
  await expect(page.locator(".gd-thread .gd-box textarea")).toBeFocused();
  await expect(play(page)).toHaveText("Play");
  const at = async () => (await page.locator(".gd-thread .gd-box textarea").boundingBox())!.y, top = await at();
  await page.locator(".sl-bar").nth(3).evaluate((e) => (e as HTMLElement).click());               // as a screen reader presses it: the focus stays in the box
  await expect(moment(page, 4)).toHaveAttribute("aria-current", "step");
  await page.waitForTimeout(500);
  expect(Math.abs(await at() - top)).toBeLessThan(1);                                                    // on the screen, also when the note at a line above goes
});

test("Who calls it? asked while the callers are looked for is answered when they come", async ({ page }) => {
  let go = () => {};
  const wait = new Promise<void>((done) => { go = done; });
  await page.route("**/api/reviews/*/callers", async (route) => { await wait; await route.fallback(); });
  await slides(page, bare);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await stack(page).getByRole("button", { name: "Who calls it?" }).click();
  const who = page.locator(".sl-who");
  await expect(who).toContainText("Looking for the callers…");
  go();
  await expect(who).toContainText("2 functions outside tests are known to call uart_send().");
  await moment(page, 3).click();
  await expect(who).toHaveCount(0);
});

test("callers of older code never stand beside a new explanation", async ({ page }) => {
  let asked = 0, edit = (_: SlidesView) => {}, answer = 200;
  await slides(page, (v) => { bare(v); edit(v); });
  await page.route("**/api/reviews/*/callers", async (route) => { asked++; if (answer !== 200) await route.fulfill({ status: answer, json: { detail: "no" } }); else await route.fallback(); });
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page)).toContainText("Known callers: logger_write or logger_flush.");
  answer = 500;
  edit = (v) => { v.batches[0].issue!.title = "Told in other words"; v.batches[1].files[0].hunks[0].rows[0].text += " /* edited */"; };
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await page.getByRole("button", { name: "Show it" }).click();
  await tabs(page).getByRole("link", { name: SHORTS[0] }).click();
  await expect(topic(page)).toHaveText("Told in other words");
  await expect.poll(() => asked).toBe(2);
  await moment(page, 2).click();
  await expect(stack(page)).not.toContainText("Known caller");
});

test("a topic without a known path never moves the code while its callers are found", async ({ page }) => {
  await page.addInitScript(() => {
    const highs: number[] = ((window as any).highs = []);
    const look = () => { const e = document.querySelector<HTMLElement>(".sl-stack"); if (e && getComputedStyle(e).visibility === "visible") { const h = Math.round(e.getBoundingClientRect().height); if (highs.at(-1) !== h) highs.push(h); } requestAnimationFrame(look); };
    requestAnimationFrame(look);
  });
  await page.route("**/api/reviews/*/callers", async (route) => { await new Promise((done) => setTimeout(done, 80)); await route.fallback(); });
  await slides(page, (v) => { bare(v); v.batches[0].scene!.scene.now.steps.pop(); });
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  await expect(stack(page)).toContainText("Known callers: logger_write or logger_flush.");
  await expect.poll(() => page.evaluate(() => (window as any).highs.length)).toBeGreaterThan(0);       // its first frame may be on the way
  expect(await page.evaluate(() => (window as any).highs)).toHaveLength(1);
});

test("a very long name in the one row leaves room for what is known of its callers", async ({ page }) => {
  const name = "service_layer_forward_message_with_retry_and_backoff_until_the_device_has_answered";
  await known(page, (f) => Object.assign(f, { name, callers: [], more: 0, way: [], others: false, goes_on: false }));
  await slides(page, bare);
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(`${base}/b/1`);
    if (size.width < 821) await page.getByRole("button", { name: "Animation", exact: true }).click();
    await moment(page, 2).click();
    if (size.width < 821) await page.getByRole("button", { name: "Code", exact: true }).click();
    const box = (await stack(page).boundingBox())!, says = await stack(page).locator("p").evaluate((p) => {
      const all = document.createTreeWalker(p, NodeFilter.SHOW_TEXT), r = document.createRange();
      for (let t = all.nextNode(); t; t = all.nextNode()) if (/No known caller/.test(t.textContent!)) r.selectNodeContents(t);
      const { x, y, width, height } = r.getBoundingClientRect();
      return { x, y, width, height };
    });
    expect(says.x + says.width <= box.x + box.width && says.y >= box.y && says.y + says.height <= box.y + box.height, `${size.width}`).toBe(true);
    await expect(stack(page).locator("b")).toHaveAttribute("title", `${name}()`);
    expect(await fits(page)).toEqual([]);
  }
});

test("the one row has room for the callers it names", async ({ page }) => {
  await known(page, (f) => Object.assign(f, { more: 0, way: [], others: true, callers: [10, 11, 11].map((n, i) => ({ name: `caller_${i}_`.padEnd(n, "x"), path: "src/service.c", line: 40 + i, lines: 1 })) }));
  await slides(page, bare);
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(`${base}/b/1`);
    if (size.width < 821) await page.getByRole("button", { name: "Animation", exact: true }).click();
    await moment(page, 2).click();
    if (size.width < 821) await page.getByRole("button", { name: "Code", exact: true }).click();
    await expect(stack(page)).toContainText("Known callers: caller_0_");
    const out = await stack(page).evaluate((e) => { const p = e.querySelector("p")!.lastElementChild!.getBoundingClientRect(), r = e.getBoundingClientRect(); return [p.right - r.right, p.bottom - r.bottom]; });
    expect(Math.max(...out), `${size.width}`).toBeLessThanOrEqual(0);
  }
});

test("a path that is higher than its place says how many calls are above, and shows them", async ({ page }) => {
  await slides(page, (v) => { v.batches[0].scene = longest(); });
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(`${base}/b/1#solution`);
    if (size.width < 821) await page.getByRole("button", { name: "Animation", exact: true }).click();
    await moment(page, 2).click();
    if (size.width < 821) await page.getByRole("button", { name: "Code", exact: true }).click();
    const up = stack(page).getByRole("button", { name: /^\d more above$/ }), frames = stack(page).locator(".sl-frame");
    await expect(frames).toHaveCount(10);
    const n = await stack(page).evaluate((el) => { const top = el.getBoundingClientRect().top; return [...el.querySelectorAll(".sl-frame")].filter((f) => f.getBoundingClientRect().top < top - 1).length; });
    expect(n).toBeGreaterThan(0);
    await expect(up).toHaveText(`${n} more above`);
    if (size.width < 821) await expect.poll(async () => { if (await up.count()) await up.click({ timeout: 1000 }).catch(() => { /* it went */ }); return up.count(); }).toBe(0);     // a few at a time
    else await up.click();
    await expect(frames.first()).toBeInViewport({ ratio: 0.9 });
    await expect(up).toHaveCount(0);
  }
});

test("a way that was followed no further doesn't say that it forks", async ({ page }) => {
  const way = Array.from({ length: 6 }, (_, i) => ({ name: `f${i}`, path: "app/main.c", line: 11, lines: 1 }));
  await known(page, (f) => Object.assign(f, { way, goes_on: true, cut: f.side === "before", callers: way.slice(-1), more: 0 }));
  await slides(page, bare);
  await page.goto(`${await review(page)}/b/1`);
  await moment(page, 2).click();
  const dots = stack(page).getByRole("listitem").first();
  await expect(dots).toHaveText("…");
  await expect(dots).toHaveAttribute("title", "Another call leads here. Only the last 6 are shown.");
  await next(page).click();
  await moment(page, 2).click();
  await expect(dots).toHaveAttribute("title", "No single way is known from here up");
});

/** Makes the last batch's code changed lines that no batch holds, as they are when an explanation leaves some out. */
const strays = (v: SlidesView) => { v.stray = v.batches.pop()!.files; };
test("changed code that is in no batch has a stop of its own, which Next and the overview lead to", async ({ page }) => {
  await slides(page, strays);
  const base = await review(page);
  await forget(page);
  await page.goto(`${base}/b/3#solution`);
  await expect(next(page)).toHaveAccessibleName("Next Other changes");
  await next(page).click();
  await expect(page).toHaveURL(/\/b\/0$/);
  await expect(page.getByRole("heading", { level: 1, name: "Other changes" })).toBeVisible();
  await expect(page.locator(".sl-left")).toContainText("These changed lines are in no batch, and nothing explains them.");
  await expect(page.getByRole("button", { name: "Looks good" })).toHaveCount(0);
  await expect(tabs(page).getByRole("link")).toHaveText(["Overview", ...SHORTS.slice(0, 3), "Other changes"]);
  await expect(page.locator(".gd-line.a").first()).toBeVisible();
  await page.locator(".gd-line.a").first().click();                                // it is talked about like any other
  await page.locator(".gd-thread textarea").fill("Why three?");
  await page.locator(".gd-thread .gd-box").getByRole("button", { name: "Comment" }).click();
  await expect(page.locator(".gd-thread .thread")).toContainText("Why three?");
  await expect(tabs(page).getByRole("link", { name: "Other changes" })).toHaveAccessibleName("Other changes 1 open comment");
  await expect(next(page)).toHaveAccessibleName("Back to the overview 0 of 3 reviewed");
  await next(page).click();
  await expect(page.locator(".sl-list li").last()).toContainText("Changed code that is in no batch");
  await page.locator(".sl-list li").last().getByRole("link").click();
  await expect(page).toHaveURL(/\/b\/0$/);
  await back(page).click();
  await expect(page).toHaveURL(/\/b\/3#solution$/);
  await page.setViewportSize(SIZES[2]);
  await next(page).click();                                                        // on a phone its code is what it opens on
  await expect(page.locator(".gd-line.a").first()).toBeInViewport();
  await page.goto(`${base}#comments`);
  await page.getByRole("region", { name: "Other changes" }).getByRole("link", { name: /Why three/ }).click();
  await expect(page.locator("[data-comment]")).toBeFocused();
  await forget(page);
});
test("without stray code there is no stop for it", async ({ page }) => {
  await page.goto(`${await review(page)}/b/0`);
  await expect(page.getByText("There is no batch 0 here.")).toBeVisible();
});

/** Twelve batches, each named as long as a short name may be. */
const twelve = (v: SlidesView) => {
  const all = v.batches;
  v.batches = Array.from({ length: 12 }, (_, i) => ({ ...structuredClone(all[i % 4]), n: i + 1, key: `slide-${i}`, short: `Refused long writes ${String(i + 1).padStart(2, "0")}` }));
};
for (const size of SIZES)
  test(`twelve batches fit: their tabs are numbers but for the open one, at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    await slides(page, twelve);
    const base = await review(page);
    await forget(page);
    await page.goto(base);
    await expect(tabs(page).getByRole("link").nth(1)).toHaveAccessibleName("1 Refused long writes 01");
    await expect(tabs(page).getByRole("link").nth(1)).toHaveAttribute("title", /./);
    expect(await fits(page)).toEqual([]);
    await tabs(page).getByRole("link", { name: "Refused long writes 07" }).click();
    await expect(tabs(page).locator("[aria-current]")).toHaveText("Refused long writes 07");
    await expect(tabs(page).locator("[aria-current]")).toBeInViewport({ ratio: 0.95 });
    if (size.width > 1000) expect(await tabs(page).evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);      // all in sight
    else {                                                                          // those that aren't are told of
      await expect(tabs(page)).toHaveAttribute("data-more", "left right");
      await tabs(page).getByRole("link").last().click();
      await expect(tabs(page)).toHaveAttribute("data-more", "left");
    }
    const wide = await tabs(page).getByRole("link", { name: "Refused long writes 09" }).evaluate((e) => e.clientWidth);
    expect(wide).toBeLessThan(60);
    expect(wide).toBeGreaterThanOrEqual(24);
    expect(await fits(page)).toEqual([]);
  });

test("a function with a name of 80 characters, and a batch of 30 files, fit and can be read", async ({ page }) => {
  const NAME = "uart_send_everything_that_is_waiting_in_the_ring_buffer_of_the_first_channel_now".padEnd(80, "x");
  await slides(page, (v) => {
    animated(v);
    v.files["driver/uart.c"].functions!.forEach((f) => { if (f.name === "uart_send") f.name = NAME; });
    const b = v.batches[0], one = b.files[0];
    b.files = [one, ...Array.from({ length: 29 }, (_, i) => ({ ...structuredClone(one), path: `driver/a_rather_long_folder_name/channel_${i + 2}.c` }))];
  });
  await page.route("**/api/reviews/*/file?*uart.c*", async (route) => {
    const res = await route.fetch(), j = await res.json();
    j.functions.forEach((f: { name: string }) => { if (f.name === "uart_send") f.name = NAME; });
    await route.fulfill({ response: res, json: j });
  });
  await known(page, (f) => { f.name = NAME; });
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto("about:blank");
    await page.goto(`${base}/b/1#solution`);
    if (size.width < 821) await page.getByRole("button", { name: "Code", exact: true }).click();
    await expect(change(page)).toContainText("30 files");
    const uart = file(page, "driver/uart.c");
    await expect(uart.locator(".sl-fn")).toHaveAttribute("title", NAME);
    await uart.getByRole("button", { name: "Ask AI" }).click();
    await expect(page.locator(".gd-box textarea")).toHaveAttribute("placeholder", `Ask about ${NAME}()`);
    await stack(page).getByRole("button", { name: "Who calls it?" }).click();
    expect(await fits(page), `${size.width}`).toEqual([]);
    expect(await code(page).evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
    await page.locator(".gd-box").getByRole("button", { name: "Cancel" }).click();
    await file(page, "driver/a_rather_long_folder_name/channel_30.c").locator(".gd-line.a").first().scrollIntoViewIfNeeded();
    await expect(file(page, "driver/a_rather_long_folder_name/channel_30.c").locator("h3")).toHaveAttribute("title", /channel_30\.c/);
    await expect(file(page, "driver/a_rather_long_folder_name/channel_30.c").locator("h3")).toBeInViewport();
    expect(await file(page, "driver/a_rather_long_folder_name/channel_30.c").locator("h3").evaluate((e) => {       // where a path is cut its end can be read
      const [a, b] = [e.getBoundingClientRect(), e.firstElementChild?.getBoundingClientRect()];
      return !!b && Math.abs(a.right - b.right) < 2;
    })).toBe(true);
  }
});

test("a batch that only deletes files shows what went, and takes a comment on it", async ({ page }) => {
  await slides(page, (v) => {
    const b = v.batches[0], f = b.files[0];
    f.hunks = [{ cl: 101, rows: ["#include \"uart.h\"", "int uart_old(void) {", "    return 0;", "}"].map((text, i) => ({ old: i + 1, new: null, text, mark: "del" as const, cl: 101, marks: [] })) }];
    Object.assign(b, { files: [f], reached: [], scene: null });
    for (const t of [b.issue!, b.solution!]) t.lines = [];
  });
  await page.route("**/api/reviews/*/file?*uart.c*", async (route) => route.fulfill({ json: { before: "#include \"uart.h\"\nint uart_old(void) {\n    return 0;\n}\n", after: "", functions: [] } }));
  const base = await review(page);
  for (const size of SIZES) {
    await page.setViewportSize(size);
    await page.goto(`${base}/b/1#solution`);
    if (size.width < 821) await page.getByRole("button", { name: "Code", exact: true }).click();
    await expect(file(page, "driver/uart.c")).toContainText("+0 −4");
    await expect(page.locator(".gd-line.d")).toHaveCount(4);
    await page.locator(".gd-line.d").nth(2).click();
    await expect(page.locator(".gd-thread textarea")).toBeFocused();
    expect(await fits(page)).toEqual([]);
    await page.locator(".gd-thread").getByRole("button", { name: "Cancel" }).click();
  }
});

test("J and K go from moment to moment, also in Full size, and C comments on the line that stands out, or is read", async ({ page }) => {
  await slides(page, animated);
  await page.goto(`${await review(page)}/b/1#solution`);
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");
  await expect(moment(page, 1)).toHaveAttribute("title", /\(J, K\)/);
  await page.keyboard.press("j");
  await expect(moment(page, 2)).toHaveAttribute("aria-current", "step");
  await page.keyboard.press("j");
  await page.keyboard.press("k");
  await expect(moment(page, 2)).toHaveAttribute("aria-current", "step");
  await page.keyboard.press("k");
  await page.keyboard.press("k");
  await expect(moment(page, 1)).toHaveAttribute("aria-current", "step");         // there is none before it
  await page.getByRole("button", { name: "Full size" }).click();
  await page.keyboard.press("j");
  await expect.poll(() => inView(page)).toBe(true);
  const at = await lit(page).first().getAttribute("data-key");
  await page.waitForTimeout(400);
  await page.keyboard.press("c");
  const box = page.locator(".gd-thread").filter({ has: page.locator(".gd-box") });
  await expect(box).toHaveAttribute("data-thread", at!);
  await expect(box.locator("textarea")).toBeFocused();
  await expect(box.locator("textarea")).toHaveValue("");
  await page.keyboard.type("jck");                                                 // in a box they are letters
  await expect(box.locator("textarea")).toHaveValue("jck");
  await box.getByRole("button", { name: "Discard" }).click();
  await page.getByRole("button", { name: "Full size" }).click();
  await reviewMenu(page).then((m) => m.getByRole("menuitemcheckbox", { name: "Single-key shortcuts" }).click());
  await page.locator(".sl-slide").focus();
  const was = await page.locator('.sl-bar[aria-current="step"]').getAttribute("aria-label");
  for (const k of ["j", "k", "k", "c"]) await page.keyboard.press(k);
  await expect(page.locator(".gd-box")).toHaveCount(0);
  await expect(page.locator('.sl-bar[aria-current="step"]')).toHaveAttribute("aria-label", was!);
  await expect(moment(page, 1)).not.toHaveAttribute("title", /\(J, K\)/);
});

test("C comments on the line that is read where nothing runs", async ({ page }) => {
  await page.goto(`${await review(page)}/b/3#solution`);
  await expect(page.locator(".gd-line").first()).toBeVisible();
  await page.keyboard.press("c");
  await expect(page.locator(".gd-thread .gd-box textarea")).toBeFocused();
  await expect(page.locator(".gd-thread .gd-box")).toBeInViewport();
});
