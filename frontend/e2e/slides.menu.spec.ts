import { expect, type Page, type Route } from "@playwright/test";
import { expectNamed, GUIDED, openAiUsage, reviewMenu, seen } from "./helpers";
import { fits, forget, next, review, SHORTS, SIZES, tabs, test } from "./slides.helpers";

/** The ⋯ menu of a review that opens as slides, and the review that its owner posts to Swarm (spec 2026-12-27-issue-then-solution §4 and §6). The
 * fake Swarm has one review, #7, for two of the changelists. */

test.use({ baseURL: GUIDED, viewport: SIZES[0] });
const HEADLINE = "Sending over 64 bytes to the UART now fails, and the failure is counted";
const api = (base: string, rest = "") => `/api${base.replace("/r/", "/reviews/")}${rest}`;
/** What the fake Swarm was sent about this review. */
const sent = async (page: Page, base: string): Promise<string[]> =>
  (await (await page.request.get("http://127.0.0.1:8797/api/v9/comments")).json()).comments.map((c: { body: string }) => c.body).filter((b: string) => b.endsWith(base));
const start = (page: Page) => page.getByRole("button", { name: "Post review to Swarm" });
const text = (page: Page, n = 7) => page.getByRole("group", { name: `Summary for Swarm review #${n}` });
/** The review with its changelists changed by `edit`. */
const cls = (page: Page, base: string, edit: (cls: { cl: number; swarm: any }[]) => void) => page.route(`**${api(base)}`, async (r) => {
  const res = await r.fetch(), j = await res.json();
  edit(j.cls);
  await r.fulfill({ response: res, json: j });
});

test("the menu holds what is about the review: its changes, all code, Swarm, notes, usage, keys and the design context", async ({ page }) => {
  const base = await review(page);
  await page.goto(base);
  await expect(page.getByRole("button", { name: "Review menu", exact: true })).toBeVisible();              // nothing drifted
  const labels = (await (await reviewMenu(page)).locator("li").allInnerTexts()).map((t) => t.replace(/[·✓].*/s, "").trim());
  expect(labels).toEqual(["Changes", "Explore all code", "Swarm…", ...labels.filter((t) => t === "Stage notes"), "AI calls used", "Single-key shortcuts", "Design context…", "Re-run", "Stop sharing…"]);
  await page.keyboard.press("Escape");
  await expect(await openAiUsage(page)).toContainText(/The explanation: [1-9]\d* of 40 calls in the review's last run\./);
  await page.goto(base);
  await (await reviewMenu(page)).getByRole("menuitem", { name: "Design context…" }).click();
  await expect(page.getByRole("dialog", { name: "Design context" })).toBeVisible();
  await page.keyboard.press("Escape");
  await (await reviewMenu(page)).getByRole("menuitem", { name: "Changes" }).click();
  await expect(page).toHaveURL(new RegExp(`${base}/changes$`));
  await page.goBack();
  await (await reviewMenu(page)).getByRole("menuitem", { name: "Explore all code" }).click();
  await expect(page).toHaveURL(new RegExp(`${base}/explore`));
});

test("a workspace with other versions of the files lights the dot, and says which", async ({ page }) => {
  const base = await review(page, "ana");
  await page.route(`**${api(base, "/drift")}`, (r) => r.fulfill({ json: [{ text: "//d/a.c (base #4, workspace #3)", files: [], kind: "behind", severity: "warn" },
    { text: "//d/b.c (base #4, workspace #5)", files: [], kind: "ahead", severity: "info" }] }));
  await page.goto(`${base}/b/1`);
  await expect(page.getByRole("button", { name: "Review menu (workspace drift)" })).toBeVisible();
  await (await reviewMenu(page)).getByRole("menuitem", { name: "Workspace drift · 1" }).click();
  const box = page.getByRole("dialog", { name: "Workspace drift" });
  await expect(box.getByRole("listitem")).toHaveText(["//d/a.c (base #4, workspace #3)"]);
  await expectNamed(page);
});

for (const size of SIZES)
  test(`Swarm… has every Swarm review once, with one Refresh and no second way to post, at ${size.width} by ${size.height}`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await review(page), asked: string[] = [];
    await cls(page, base, (all) => all.forEach((c) => { if (c.swarm) { c.swarm.state = "needsReview"; delete c.swarm.state_label; } }));
    await page.route("**/swarm/refresh", (r) => { asked.push(r.request().url().match(/cls\/(\d+)/)![1]); return asked.length === 3 ? r.fulfill({ status: 502, json: { detail: "Swarm did not answer" } }) : r.fulfill({ json: {} }); });
    await page.goto(`${base}/b/1`);
    await (await reviewMenu(page)).getByRole("menuitem", { name: "Swarm…" }).click();
    const box = page.getByRole("dialog", { name: "Swarm" });
    await expect(box).toBeFocused();
    await expect(box.getByRole("link", { name: "Review #7" })).toHaveCount(1);
    await expect(box).toContainText("Needs review");
    await expect(box).not.toContainText("needsReview");
    await expect(box).toContainText("CL 101 and CL 102");
    await expect(box).toContainText("No Swarm review");
    await expect(box.getByRole("button", { name: "Post summary link" })).toHaveCount(0);
    await box.getByRole("button", { name: "Refresh" }).click();                     // the one for all
    await expect(box.getByRole("alert")).toHaveText("Swarm did not answer");
    expect(asked.sort()).toEqual(["101", "102", "103", "104", "105"]);
    await box.getByRole("button", { name: "Refresh" }).click();
    await expect(box.getByRole("status")).toHaveText("Swarm state refreshed");
    expect(await fits(page)).toEqual([]);
    await page.keyboard.press("Escape");
    await expect(box).toHaveCount(0);
    await page.goto(base);
    await review(page, "ana");
    await page.goto(base);
    await (await reviewMenu(page)).getByRole("menuitem", { name: "Swarm…" }).click();
    await expect(box.getByRole("link", { name: "Review #7" })).toBeVisible();
    await expect(box.getByRole("button")).toHaveCount(0);                          // only its owner acts there
  });

test("while an explanation is being made the owner is told why nothing can be posted to Swarm", async ({ page }) => {
  await page.route("**/swarm/summary", (r) => r.fulfill({ status: 409, json: { detail: "The explanation of this review is being written. Post your review when it is there." } }));
  await page.goto(await review(page));
  await start(page).click();
  await expect(page.locator(".sl-list").getByRole("alert")).toHaveText("The explanation of this review is being written. Post your review when it is there.");
  await expect(text(page)).toHaveCount(0);
  await expect(start(page)).toBeVisible();
});

test("the owner reads the review before it is posted: what they marked and what they said, and what is sent is what was shown", async ({ page }) => {
  const base = await review(page), before = (await sent(page, base)).length;
  await forget(page);
  const { batches } = await (await page.request.get(api(base, "/slides"))).json();
  const say = (body: string) => page.request.post(api(base, "/comments"), { data: { body, anchor_kind: "review", anchor: {} } });
  for (const b of batches) await page.request.delete(api(base, `/ticks/batch/${b.key}`));
  await page.request.put(api(base, `/ticks/batch/${batches[0].key}`));
  await say("One question on the driver.");
  await page.goto(base);
  await expect(start(page)).toHaveCount(1);                                        // one Swarm review for two changelists
  await start(page).click();
  const box = text(page), pre = box.locator("pre");
  await expect(pre).toBeVisible();
  expect(await pre.innerText()).toContain(`${HEADLINE}\n\nReviewed by demo, 1 of 4 batches: ${SHORTS[0]}.\n\nOpen comments by demo:\n- On the whole review: One question on the driver.\n\nhttp`);
  await expect(next(page)).toBeInViewport({ ratio: 1 });
  expect(await fits(page)).toEqual([]);
  await box.getByRole("button", { name: "Cancel" }).click();
  await expect(start(page)).toBeFocused();
  expect(await sent(page, base)).toHaveLength(before);

  await start(page).click();
  await expect(pre).toBeVisible();
  await say("And one on the logger.");                                             // said meanwhile
  await box.getByRole("button", { name: /^Post( again)?$/ }).click();
  await expect(box).toContainText("It has changed since you read it.");
  await expect(pre).toContainText("And one on the logger.");
  expect(await sent(page, base)).toHaveLength(before);
  const shown = await pre.innerText();
  await seen(page);
  await box.getByRole("button", { name: /^Post( again)?$/ }).click();
  await expect(page.getByText("Posted to Swarm", { exact: true })).toBeVisible();
  expect((await sent(page, base)).slice(before)).toEqual([shown]);

  await start(page).click();
  await expect(box).toContainText("A summary was already posted there. Post again?");
  await box.getByRole("button", { name: "Post again" }).click();
  await expect.poll(async () => (await sent(page, base)).length).toBe(before + 2);
  await forget(page);
  await page.request.delete(api(base, `/ticks/batch/${batches[0].key}`));
  await review(page, "ana");
  await page.goto(base);
  await expect(tabs(page)).toBeVisible();
  await expect(page.getByRole("heading", { level: 1, name: HEADLINE })).toBeVisible();
  await expect(start(page)).toHaveCount(0);
});

test("with several Swarm reviews it asks which, and the box names the one that the server names", async ({ page }) => {
  const base = await review(page), posts: { swarm: number }[] = [];
  const on = (id: number) => ({ id, url: `http://swarm.invalid/${id}`, state: "needsReview", state_label: "Needs review", votes: {} });
  await cls(page, base, (all) => all.forEach((c) => { c.swarm = c.cl === 101 || c.cl === 102 ? on(55) : c.cl === 103 ? on(56) : null; }));
  let now = { text: "The text.", swarm: 56, url: "http://swarm.invalid/56", posted: false };
  await page.route("**/cls/103/swarm/summary", (r) => r.fulfill({ json: now }));
  await page.route("**/cls/103/swarm/post", (r) => {                               // never reaches a Swarm
    posts.push(r.request().postDataJSON());
    return posts.length === 1 ? r.fulfill({ status: 409, json: { detail: "it changed", ...(now = { ...now, swarm: 99, url: "http://swarm.invalid/99" }) } })
      : r.fulfill({ json: { comment_id: "1" } });
  });
  await page.goto(base);
  await expect(start(page)).toHaveCount(1);
  await start(page).click();
  const which = page.getByRole("group", { name: "To which Swarm review?" });
  await expect(which.getByRole("button")).toHaveText(["#55, for CL 101 and CL 102", "#56, for CL 103"]);
  await which.getByRole("button", { name: /^#56/ }).click();
  await expect(text(page, 56).getByRole("link", { name: "Swarm review #56" })).toHaveAttribute("href", "http://swarm.invalid/56");
  await text(page, 56).getByRole("button", { name: "Post", exact: true }).click();
  await expect(text(page, 99).getByRole("link", { name: "Swarm review #99" })).toHaveAttribute("href", "http://swarm.invalid/99");
  await expect(text(page, 99)).toContainText("It now goes to another Swarm review.");
  await text(page, 99).getByRole("button", { name: "Post", exact: true }).click();
  await expect(page.getByText("Posted to Swarm", { exact: true })).toBeVisible();
  expect(posts.map((p) => p.swarm)).toEqual([56, 99]);
  await start(page).click();                                                       // the next one is asked for anew
  await expect(which).toBeVisible();
});

for (const at of ["opened", "posted"])
  test(`the button goes when the review is ${at} after the changelist lost its Swarm review`, async ({ page }) => {
    const base = await review(page);
    let lost = false;
    await cls(page, base, (all) => { if (lost) all.forEach((c) => { c.swarm = null; }); });
    const gone = (r: Route) => (lost ? r.fulfill({ status: 409, json: { detail: "CL has no Swarm review" } }) : r.continue());
    await page.route("**/swarm/summary", gone);
    await page.route("**/swarm/post", gone);
    await page.goto(base);
    await expect(start(page)).toBeVisible();
    if (at === "posted") { await start(page).click(); await expect(text(page)).toBeVisible(); }
    lost = true;
    await (at === "posted" ? text(page).getByRole("button", { name: /^Post( again)?$/ }) : start(page)).click();
    await expect(start(page)).toHaveCount(0);
    await expect(text(page)).toHaveCount(0);
    await expect(page.locator(".sl-list").getByRole("alert")).toHaveText("CL has no Swarm review");        // why, where the button was
    lost = false;
    await page.goto(`${base}/cl/101`);
    const link = page.getByRole("button", { name: "Post summary link" });
    await link.waitFor();
    lost = true;
    await link.click();
    await expect(link).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Swarm", exact: true }).getByRole("alert")).toHaveText("CL has no Swarm review");
  });
