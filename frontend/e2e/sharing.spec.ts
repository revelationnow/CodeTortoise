/** What somebody other than its creator gets of a review (spec 2026-12-27-issue-then-solution §4): nothing before it is shared, then the review and
 * its code, and no page that is the creator's. */
import { expect, type Page } from "@playwright/test";
import { GUIDED, login, sideways } from "./helpers";
import { review, SIZES, test } from "./slides.helpers";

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
  await expect(row(page, title)).toContainText("Not shared yet");
  await login(page, "ana");
  await expect(row(page, title)).toContainText("Not shared yet");
  await expect(page.getByRole("button", { name: /^High risk/ })).toHaveCount(0);                              // a reviewer isn't told of any
  await row(page, title).click();
  for (const path of ["", "/explore", "/f/F1", "/changes"]) {
    await page.goto(`/r/${id}${path}`);
    await expect(page.getByRole("heading", { name: "Not shared yet" })).toBeVisible();
    await expect(page.locator("main")).toContainText("demo hasn't shared this review with its reviewers.");
    await expect(page.locator("main")).not.toContainText(title);
  }
  await page.getByRole("link", { name: "All reviews" }).click();
  await expect(row(page, title)).toBeVisible();
  expect((await page.request.post(`/api/reviews/${id}/share`)).status()).toBe(403);

  await login(page);
  expect((await page.request.post(`/api/reviews/${id}/share`)).ok()).toBe(true);
  await login(page, "ana");
  await expect(row(page, title)).not.toContainText("Not shared yet");
  await row(page, title).click();
  await expect(page.getByRole("heading", { name: "Not shared yet" })).toHaveCount(0);
  await expect(page.locator("main")).toContainText(title);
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

test("an old discussion of a finding is told without what it was on, in the review and in Explore", async ({ page }) => {
  const base = await review(page, "ana");
  await page.route("**/api/reviews/*/comments", async (route) => {
    const res = await route.fetch(), one = { id: 9001, review_id: 1, parent_id: null, author: "bob", body: "Can this overflow?", anchor_kind: "hidden", anchor: {}, resolved: false,
      created_at: "2026-10-28T10:00:00", edited_at: null, ai_meta: null };
    await route.fulfill({ response: res, json: [...await res.json(), one, { ...one, id: 9002, parent_id: 9001, author: "demo", body: "No, see above." }] });
  });
  await page.goto(`${base}#comments`);
  for (const at of [base, `${base}/explore`]) {
    if (at !== base) await page.goto(at);
    const said = page.locator("main div", { has: page.getByText("Can this overflow?") }).last();
    await expect(page.getByText("On something only the creator sees")).toBeVisible();
    await expect(said).toBeVisible();
    await expect(page.getByText("No, see above.")).toBeVisible();
  }
});

for (const size of SIZES)
  test(`the pages of a review that isn't theirs fit ${size.width} px`, async ({ page }) => {
    await page.setViewportSize(size);
    const base = await review(page, "ana");
    await page.goto(`${base}/f/F1`);
    await expect(page.getByRole("link", { name: "Open the review" })).toBeInViewport();
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.route(/\/api\/reviews\/\d+$/, (r) => r.fulfill({ status: 403, json: { detail: "Not shared yet", creator: "a.person.with.a.long.name.and.no.break@workspace-of-theirs" } }));
    await page.goto(base);
    await expect(page.getByRole("link", { name: "All reviews" })).toBeInViewport();
    expect(await sideways(page)).toBeLessThanOrEqual(0);
  });
