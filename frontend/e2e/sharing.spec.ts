/** What somebody other than its creator gets of a review (spec 2026-12-27-issue-then-solution §4): nothing before it is shared, then the review and
 * its code, and no page that is the creator's. */
import { expect, type Page } from "@playwright/test";
import { GUIDED, LARGE, login, sideways, startReview } from "./helpers";
import { COMMENTS, review, SIZES, test } from "./slides.helpers";

test.use({ baseURL: GUIDED, viewport: SIZES[1] });

const row = (page: Page, title: string) => page.locator(".rv-row", { hasText: title });
/** The addresses the page asked for that the server refused. */
const refusals = (page: Page) => {
  const all: string[] = [];
  page.on("response", (r) => { if (r.url().includes("/api/") && r.status() === 403) all.push(`${r.status()} ${new URL(r.url()).pathname}`); });
  return all;
};

test("a review is a draft until its creator shares it", async ({ page }) => {
  await login(page);
  const title = `A draft ${Date.now()}`;
  const made = await page.request.post("/api/reviews", { data: { cls: [101], title, design_context: "" } }), { id } = await made.json();
  await page.goto("/");
  await expect(row(page, title)).toContainText("Not shared");
  await login(page, "ana");
  await expect(row(page, title)).toContainText("Not shared");
  await expect(page.getByRole("button", { name: /^High risk/ })).toHaveCount(0);                              // a reviewer isn't told of any
  await row(page, title).click();
  for (const path of ["", "/explore", "/f/F1", "/changes"]) {
    await page.goto(`/r/${id}${path}`);
    await expect(page.getByRole("heading", { name: "Not shared" })).toBeVisible();
    await expect(page.locator("main")).toContainText("demo isn't sharing this review with its reviewers at the moment. When they do, it opens at this address.");
    await expect(page.locator("main")).not.toContainText(title);
  }
  await page.getByRole("link", { name: "All reviews" }).click();
  await expect(row(page, title)).toBeVisible();
  expect((await page.request.post(`/api/reviews/${id}/share`)).status()).toBe(403);

  await login(page);
  expect((await page.request.post(`/api/reviews/${id}/share`)).ok()).toBe(true);
  await login(page, "ana");
  await expect(row(page, title)).not.toContainText("Not shared");
  await row(page, title).click();
  await expect(page.getByRole("heading", { name: "Not shared" })).toHaveCount(0);
  await expect(page.locator("main")).toContainText(title);
});

test("who signs in from the link to a draft reads at once that it isn't shared, and gets it once it is, by coming back or by a reload", async ({ page, browser }) => {
  await login(page);
  for (const again of ["comes back", "reloads"] as const) {
    const { id } = await (await page.request.post("/api/reviews", { data: { cls: [101], title: `Followed ${again}`, design_context: "" } })).json();
    const theirs = await browser.newContext({ baseURL: GUIDED }), ana = await theirs.newPage(), closed = ana.getByRole("heading", { name: "Not shared" });
    await ana.goto(`/r/${id}`);
    await ana.getByLabel("P4 user").fill("ana");
    await ana.getByRole("button", { name: "Sign in" }).click();
    await expect(closed).toBeVisible();
    await expect(ana.getByLabel("P4 user")).toHaveCount(0);
    await ana.evaluate(() => window.dispatchEvent(new Event("focus")));                    // nothing is shared yet
    await expect(closed).toBeVisible();
    expect((await page.request.post(`/api/reviews/${id}/share`)).ok()).toBe(true);
    if (again === "reloads") await ana.reload(); else await ana.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(ana.locator("main")).toContainText(`Followed ${again}`);
    await expect(closed).toHaveCount(0);
    await theirs.close();
  }
});

test("a reviewer's Explore is the code of the change, and says nothing of what was found", async ({ page }) => {
  const mine = await review(page), id = mine.split("/").at(-1);
  const found = await (await page.request.get(`/api/reviews/${id}/findings`)).json() as { title: string }[];
  const told = await (await page.request.get(`/api/reviews/${id}/stories`)).json() as { stories: { title: string }[] };
  const base = await review(page, "ana"), refused = refusals(page);
  const quiet = async () => {
    const text = (await page.locator("main").innerText()).replaceAll("`", "");
    expect([...found, ...told.stories].map((x) => x.title.replaceAll("`", "")).filter((t) => text.includes(t))).toEqual([]);
    expect(text).not.toMatch(/finding|side effect|risk|stories|\bcheck/i);
  };
  await page.goto(`${base}/explore`);
  const contents = page.getByRole("complementary", { name: "Review contents" });
  await expect(contents.getByRole("heading", { level: 2 })).toHaveText([/Change set \(5 CLs\)/, /Files \(\d+\)/]);
  await expect(page.locator(".ws-page").getByRole("link", { name: "in the review" })).toHaveAttribute("href", base);
  await expect(page.getByRole("heading", { name: /^The map/ })).toBeVisible();
  await quiet();

  await page.goto(`${base}/explore?view=graph`);
  const flow = page.getByRole("region", { name: "Flow" });
  await expect(flow.locator(".ws-flow-pos")).toHaveText(/flow 1 of \d+/);
  await expect(flow.locator(".ws-flow-title")).not.toBeEmpty();
  await expect(flow.locator(".ws-flow-steps a").first()).toBeVisible();
  await expect(flow.getByRole("button", { name: /Explain|Comment|Ask AI/ })).toHaveCount(0);
  await quiet();
  await flow.locator(".ws-flow-steps a").first().click();
  const code = page.getByRole("complementary", { name: /^Code: / });
  await expect(code.locator(".bd-ln").first()).toBeVisible();
  await code.getByRole("tab", { name: "Neighbours" }).click();
  await expect(code.getByRole("region", { name: "Callers" })).toBeVisible();
  await quiet();

  await page.goto(`${base}/cl/105`);
  await expect(page.getByRole("heading", { name: /^CL 105/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Files in this CL" })).toBeVisible();
  await quiet();
  await page.goto(`${base}/i/files`);
  await expect(page).toHaveURL(new RegExp(`${base}/explore#files$`));
  await expect(contents.getByRole("link", { name: "Open uart.c's diff" })).toBeVisible();
  expect(refused).toEqual([]);
});

test("an old link to a finding, a check or a story says whose it is, and leads to the review", async ({ page }) => {
  const base = await review(page, "ana"), refused = refusals(page);
  for (const path of ["/f/F1", "/s/S1", "/walk/W1", "/i/findings", "/i/checks", "/findings", "/explore?open=finding:F1", "/explore?open=cause:K1", "/explore?check=c1", "/explore#findings"]) {
    await page.goto("about:blank");
    await page.goto(base + path);
    await expect(page.getByRole("heading", { name: "Only the review's creator sees this" }), path).toBeVisible();
    await expect(page.locator("main")).toContainText("goes to demo, who made the review");
  }
  await page.getByRole("link", { name: "Open the review" }).click();
  await expect(page).toHaveURL(new RegExp(`${base}$`));
  await expect(page.getByRole("navigation", { name: "Batches" })).toBeVisible();
  expect(refused).toEqual([]);
});

test("an old discussion of a finding is told without what it was on and closed, in the review and in Explore", async ({ page }) => {
  const base = await review(page, "ana");
  await page.route(COMMENTS, async (route) => {
    const res = await route.fetch(), one = { id: 9001, review_id: 1, parent_id: null, author: "bob", body: "Can this overflow?", anchor_kind: "hidden", anchor: {},
      created_at: "2026-10-28T10:00:00", edited_at: null, ai_meta: null };
    await route.fulfill({ response: res, json: [...await res.json(), one, { ...one, id: 9002, parent_id: 9001, author: "demo", body: "No, see above." }, { ...one, id: 9003, parent_id: 9001, author: "ana", body: "I thought so." }] });
  });
  await page.goto(`${base}#comments`);
  await expect(page.getByRole("link", { name: "Overview", exact: true })).toBeVisible();                        // no count of what is open beside it
  for (const at of [base, `${base}/explore`]) {
    if (at !== base) await page.goto(at);
    const said = page.locator("main div", { has: page.getByText("Can this overflow?") }).last();
    await expect(page.getByText("On something only the creator sees")).toBeVisible();
    await expect(said).toBeVisible();
    await expect(page.getByText("No, see above.")).toBeVisible();
    const thread = page.locator('.thread[data-root="9001"]');
    await expect(thread).toContainText("This discussion is closed, since only the creator sees what it is on.");
    await expect(thread.getByRole("button", { name: /Reply|Resolve|Reopen|edit/ })).toHaveCount(0);           // nor of their own words
    await expect(thread.getByRole("button", { name: "delete" })).toHaveCount(1);
  }
});

test("a creator edits only what they wrote since in an old discussion, and Undo brings no question of before", async ({ page }) => {
  const base = await review(page), comments = `/api${base.replace("/r/", "/reviews/")}/comments`;
  const key = (await (await page.request.get(comments.replace("comments", "slides"))).json()).batches[0].key, anchor = { key, title: "Uart", text: "Can it overflow?" };
  for (const body of ["Said before.", "Said since."]) expect((await page.request.post(comments, { data: { body, anchor_kind: "batch", anchor } })).ok()).toBe(true);
  await page.route(COMMENTS, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const res = await route.fetch(), all = await res.json();
    await route.fulfill({ response: res, json: all.map((c: { body: string; anchor: object }) => (c.body === "Said before." && !("text" in c.anchor && c.anchor.text === "") ? { ...c, kept: true, undo: { ...c.anchor, text: "" } } : c)) });
  });
  await page.goto(`${base}/b/1#solution`);                                         // what no topic says any more is with the last
  const thread = (text: string) => page.locator(".thread", { hasText: text });
  await expect(thread("Said since.").getByRole("button", { name: "edit" })).toBeVisible();
  await expect(thread("Said before.").getByRole("button", { name: "delete" })).toBeVisible();
  await expect(thread("Said before.").getByRole("button", { name: "edit" })).toHaveCount(0);
  await thread("Said before.").getByRole("button", { name: "delete" }).click();
  await expect(thread("Said before.")).toHaveCount(0);
  const sent = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/comments"));
  await page.getByRole("status").filter({ hasText: "Comment deleted" }).getByRole("button", { name: "Undo" }).click();
  expect((await sent).postDataJSON()).toMatchObject({ body: "Said before.", anchor_kind: "batch", anchor: { ...anchor, text: "" } });
  await expect(thread("Said before.")).toBeVisible();
});

test.describe("a change in parts", () => {
  test.use({ baseURL: LARGE });

  test("a reviewer opens each part by an address of their own, and one of the creator's leads back to the change", async ({ page }) => {
    const base = await startReview(page, "201 202"), id = base.split("/").at(-1), get = async (what: string) => (await page.request.get(`/api/reviews/${id}/${what}`)).json();
    expect((await page.request.post(`/api/reviews/${id}/share`)).ok()).toBe(true);
    const mine = (await get("overview")).clusters as { id: string; name: string }[];
    await login(page, "ana");
    const theirs = (await get("overview")).clusters as { id: string; name: string; nodes: string[] }[];
    expect(theirs.map((c) => c.name).sort()).toEqual(mine.map((c) => c.name).sort());
    expect(theirs.filter((c) => mine.some((m) => m.id === c.id))).toEqual([]);

    await page.goto(base);
    await page.getByRole("link", { name: "Open drv/uart" }).click();
    const part = theirs.find((c) => c.name === "drv/uart")!;
    await expect(page).toHaveURL(new RegExp(`${base}/c/${part.id}$`));
    await expect(page.locator(".bd-node").first()).toBeVisible();
    await expect(page.locator("main")).not.toContainText(part.id);
    let visitor = page.locator(".bd-home").first();
    for (let i = 0; i < 7 && !(await visitor.count()); i++) {
      await page.getByRole("link", { name: /^Next part:/ }).click();
      await expect(page.locator(".bd-node").first()).toBeVisible();
      visitor = page.locator(".bd-home").first();
    }
    const was = page.url();
    await visitor.press("Enter");                                                   // the legend may lie over it
    await expect(page).not.toHaveURL(was);
    await expect(page.locator(".bd-node").first()).toBeVisible();                    // its own part has a page

    await page.goto(`${base}/board?node=${part.nodes[0]}`);                           // an address from before the workspace
    await expect(page).toHaveURL(new RegExp(`${base}/c/${part.id}\\?open=${part.nodes[0]}$`));
    await page.evaluate(([key, cid]) => {                                             // what the browser kept from when the ids were the creator's
      const a = { place: { kind: "cluster", cid }, flow: 2, open: null, tab: "diff" };
      sessionStorage.setItem(key, JSON.stringify({ [`c:${cid}`]: a }));
    }, [`ct.ws.${id}.memory`, mine[0].id]);
    for (const at of [`/c/${mine[0].id}`, `/c/${mine[0].id}?flow=2`]) {
      await page.goto(base + at);
      await expect(page.locator(".ws-centre .banner")).toHaveText("This part isn't in this review. Whole change");
    }
    await page.locator(".ws-centre").getByRole("link", { name: "Whole change" }).last().click();
    await expect(page.getByRole("link", { name: "Open drv/uart" })).toBeVisible();
  });
});

for (const size of SIZES)
  test(`the pages of a review that isn't theirs fit ${size.width} px`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await review(page, "ana");
    await page.goto(`${base}/f/F1`);
    await expect(page.getByRole("link", { name: "Open the review" })).toBeInViewport();
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.route(/\/api\/reviews\/\d+$/, (r) => r.fulfill({ status: 403, json: { detail: "Not shared", creator: "a.person.with.a.long.name.and.no.break@workspace-of-theirs" } }));
    await page.goto(base);
    await expect(page.getByRole("link", { name: "All reviews" })).toBeInViewport();
    expect(await sideways(page)).toBeLessThanOrEqual(0);
  });

test("a change that could not be shown whole says so to a reviewer, with the way to all its code", async ({ page }) => {
  const id = await review(page, "ana");
  await page.route("**/api/reviews/*/board", async (r) => { const res = await r.fetch(); await r.fulfill({ response: res, json: { ...(await res.json()), partial: true } }); });
  await page.goto(`${id}/explore`);
  const says = page.getByText("some of its functions and flows are missing here");
  await expect(says).toBeVisible();
  await says.getByRole("link", { name: "Changes" }).click();
  await expect(page).toHaveURL(/\/changes$/);
});
