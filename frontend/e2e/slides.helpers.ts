/** What the browser tests of the slides share (spec 2026-12-27-issue-then-solution §3): one review for all the tests of a worker, served with what a
 * test changes in it, and the parts of the page. The words are the fake model's (backend/tests/scripted_llm.py). */
import { expect, type Page } from "@playwright/test";
import type { SlidesView } from "../src/slides/types";
import { login, test as base } from "./helpers";
import { LONG_WRITE } from "./slides.scenes";

/** `test` of helpers.ts, which fails when a page throws an error that nothing caught, whatever else is right. */
export const test = base.extend<{ thrown: void }>({
  thrown: [async ({ context }, use) => {
    const all: string[] = [];
    context.on("weberror", (e) => all.push(String(e.error().stack ?? e.error())));
    await use();
    expect(all, "errors that the page threw").toEqual([]);
  }, { auto: true }],
});

export const SIZES = [{ width: 1280, height: 720 }, { width: 1440, height: 900 }, { width: 390, height: 760 }];
export const DESKTOP = SIZES.slice(0, 2);
export const SHORTS = ["Long writes refused", "Logger level", "UART struct grows", "Engine steps by 3"];
/** Every stop between two looks at the overview, and what Next says there. */
export const STOPS = [
  ["Every write looked like a success", "Next: the solution Long writes are refused and counted"], ["Long writes are refused and counted", "Next batch Logger level"],
  ["No log level", "Next: the solution The logger gets a level"], ["The logger gets a level", "Next batch UART struct grows"],
  ["Registers were signed", "Next: the solution The UART struct grows, and registers become unsigned"],
  ["The UART struct grows, and registers become unsigned", "Next batch Engine steps by 3"],
  ["Steps were too short", "Next: the solution The engine steps by 3, not 2"], ["The engine steps by 3, not 2", "Back to the overview 0 of 4 reviewed"],
];

let made: Promise<string> | null = null;
/** The demo's changelists reviewed, with the read made; one review for all the tests of a worker. */
export async function review(page: Page, user = "demo"): Promise<string> {
  await login(page, "demo");
  made ??= (async () => {
    const res = await page.request.post("/api/reviews", { data: { cls: [101, 102, 103, 104, 105], title: "UART overflow", design_context: "" } });
    expect(res.ok()).toBe(true);
    const { id } = await res.json();
    await expect.poll(async () => (await (await page.request.get(`/api/reviews/${id}`)).json()).guided, { timeout: 90_000 }).toMatchObject({ state: "ready", read: true });
    await page.request.get(`/api/reviews/${id}/callers`);                         // which are found last, while the slides can be read
    expect((await page.request.post(`/api/reviews/${id}/share`)).ok()).toBe(true);
    return `/r/${id}`;
  })();
  const base = await made;
  if (user !== "demo") await login(page, user);
  return base;
}

/** What the page asks for: as the reader gets it, and for the review's creator as a reviewer would. */
export const SLIDES = /\/api\/reviews\/\d+\/slides(\?as=reviewer)?$/, COMMENTS = /\/api\/reviews\/\d+\/comments(\?as=reviewer)?$/;

/** Serves the review's slides with `edit` applied, whole each time. */
export async function slides(page: Page, edit: (v: SlidesView) => void) {
  await page.route(SLIDES, async (route) => {
    const { "if-none-match": _, ...headers } = route.request().headers();
    const res = await route.fetch({ headers }), j = await res.json();
    edit(j);
    await route.fulfill({ response: res, json: j });
  });
}
export const animated = (v: SlidesView) => { v.batches[0].scene = LONG_WRITE; };

/** `n` lines more at the top of uart.c, in the slides and in the file. */
export async function longer(page: Page, n: number) {
  const top = Array.from({ length: n }, (_, i) => `/* line ${i + 1} */`), up = (x: number | null) => (x === null ? null : x + n);
  await slides(page, (v) => {
    const b = v.batches[0];
    for (const f of b.files) for (const h of f.hunks) for (const r of h.rows) { r.old = up(r.old); r.new = up(r.new); }
    for (const t of [b.issue!, b.solution!]) for (const l of t.lines) l.line += n;
    for (const r of b.reached) if (r.path === "driver/uart.c") { r.line = up(r.line); for (const x of r.rows) { x.old = up(x.old); x.new = up(x.new); } }
  });
  await page.route("**/api/reviews/*/file?*uart.c*", async (route) => {
    const res = await route.fetch(), j = await res.json(), add = (t: string) => `${top.join("\n")}\n${t}`;
    await route.fulfill({ response: res, json: { ...j, before: add(j.before), after: add(j.after), functions: j.functions?.map((f: any) => ({ ...f, first: f.first + n, last: f.last + n })) } });
  });
}

export const tabs = (page: Page) => page.getByRole("navigation", { name: "Batches" });
export const next = (page: Page) => page.locator(".sl-next"), back = (page: Page) => page.getByRole("button", { name: "Back", exact: true });
export const topic = (page: Page) => page.locator('.sl-topic > button[aria-expanded="true"] b');
export const change = (page: Page) => page.getByRole("region", { name: "The change" });
export const file = (page: Page, path: string) => change(page).getByRole("region", { name: path, exact: true });
export const code = (page: Page) => page.locator(".sl-scroll");
export const lit = (page: Page) => page.locator(".gd-line.lit:not([aria-hidden])"), marked = (page: Page) => page.locator(".gd-line.marked:not([aria-hidden])");
export const play = (page: Page) => page.locator(".sl-play"), moment = (page: Page, n: number) => page.getByRole("button", { name: new RegExp(`^Moment ${n} of `) });
export const stack = (page: Page) => page.getByRole("region", { name: "Call stack", exact: true }), when = (page: Page) => stack(page).locator("h3 + small");
/** Who calls the function that a file's header names: the first one in sight that names any. */
export const asksWho = (page: Page) => page.locator(".sl-file .sl-head .sl-whob:not(.none)").first();
export const said = (page: Page) => page.locator(".sl-said");
export const theme = (page: Page, name: "light" | "dark") => page.evaluate((t) => { document.documentElement.dataset.theme = t; }, name);

/** Nothing but the panels scrolls, and nothing sticks out of the window. */
export const fits = (page: Page) => page.evaluate(() => {
  const out: string[] = [], el = document.scrollingElement!;
  if (el.scrollHeight > innerHeight || el.scrollWidth > innerWidth) out.push(`the page is ${el.scrollWidth} by ${el.scrollHeight}`);
  for (const sel of ["main", ".sl-slide", ".sl-overview", ".sl-right", ".sl-dock", ".sl-next", ".sl-film", ".sl-change"])
    for (const e of document.querySelectorAll<HTMLElement>(sel)) {
      const b = e.getBoundingClientRect();
      if (b.width && (b.right > innerWidth + 0.5 || b.bottom > innerHeight + 0.5 || b.left < -0.5 || b.top < -0.5)) out.push(`${sel} is outside`);
      if (sel !== ".sl-next" && b.width && getComputedStyle(e).overflowY !== "auto" && e.scrollHeight > e.clientHeight + 1) out.push(`${sel} is ${e.scrollHeight} high in ${e.clientHeight}`);
    }
  return out;
});
/** Another size, and the page drawn in it: the window has that size before the page is told of it (`resize`), and until then the page stands as it was
 * laid out for the one before. Nobody sees that, for it is told and laid out anew before the next frame is drawn. */
export async function resized(page: Page, size: { width: number; height: number }) {
  await page.setViewportSize(size);
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
}
/** The first lit line, or the marked one, stands wholly in the part of the code that can be seen. */
export const inView = (page: Page, which = "lit") => page.evaluate((which) => {
  const l = document.querySelector(`.gd-line.${which}:not([aria-hidden])`)?.getBoundingClientRect(), box = document.querySelector(".sl-scroll")!.getBoundingClientRect();
  return !!l && l.top >= box.top && l.bottom <= box.bottom;
}, which);
/** How many whole lines of code can be read between the file's header and the call stack. */
export const linesSeen = (page: Page) => page.evaluate(() => {
  const { top, bottom } = document.querySelector(".sl-scroll")!.getBoundingClientRect(), high = document.querySelector<HTMLElement>(".gd-line")!.offsetHeight;
  return Math.floor((bottom - top - document.querySelector<HTMLElement>(".sl-head")!.offsetHeight) / high);
});

/** Serves what is known of uart_send()'s callers with `edit` applied. */
export const known = (page: Page, edit: (f: any) => void) => page.route("**/api/reviews/*/callers", async (route) => {
  const res = await route.fetch(), j = await res.json();
  j.functions.filter((f: any) => f.name === "uart_send").forEach(edit);
  await route.fulfill({ response: res, json: j });
});
/** The scene without call paths of its own. */
export const bare = (v: SlidesView) => {
  const s = structuredClone(LONG_WRITE);
  for (const act of [s.scene.before!, s.scene.now]) for (const step of act.steps) for (const r of step.runs ?? []) delete r.stack;
  v.batches[0].scene = s;
};
export const MAIN = { name: "main", path: "app/main.c", line: 11 };

/** Takes away all that was said in the review of this worker's tests, which only its owner may do. */
export async function forget(page: Page) {
  if (!made) return;
  await login(page, "demo");
  const id = (await made).split("/").at(-1);
  const all: { id: number; parent_id: number | null }[] = await (await page.request.get(`/api/reviews/${id}/comments`)).json();
  for (const c of all) if (c.parent_id === null) await page.request.delete(`/api/comments/${c.id}?answers=${all.filter((x) => x.parent_id === c.id).map((x) => x.id).join(",")}`);
}
