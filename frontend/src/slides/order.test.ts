import { describe, expect, it } from "vitest";
import { backOf, nextOf, type Spot, stopsOf } from "./order";
import type { Slide, SlidesView, TopicView } from "./types";

const topic = (name: string, title: string): TopicView => ({ name, title, what: "", hit: "", quotes: [], inferred: false, lines: [], tag: "" });
const slide = (n: number, short: string, issue: string | null, solution: string | null): Slide => ({
  n, key: `slide-${n}`, title: `Batch ${n}`, short, kind: "fix", changelists: [], files: [], reached: [], scene: null, reviewed_by: [], points: null,
  more: null, issue: issue === null ? null : topic("The issue", issue), solution: solution === null ? null : topic("The solution", solution),
});
const view = (...batches: Slide[]): SlidesView => ({ role: "reviewer", headline: "", systems: [], passes: [], batches, files: {}, stray: [], notes: [] });
const OVERVIEW: Spot = { batch: null, topic: 0 };

const three = view(slide(1, "Long writes refused", "Every write looked like a success", "Long writes are refused"),
                   slide(2, "Logger level", null, "The logger gets a level"), slide(3, "Not explained", null, null));

/** Every stop from the overview on, by Next alone, until it is back. */
const walk = (v: SlidesView): Spot[] => {
  const out = [OVERVIEW];
  for (let at = nextOf(v, OVERVIEW).to; at.batch !== null; at = nextOf(v, at).to) out.push(at);
  return out;
};

describe("the one way through the review", () => {
  it("goes from the overview over every topic of every batch, and back to the overview", () => {
    const four = view(slide(1, "a", "x", "y"), slide(2, "b", "x", "y"));
    expect(walk(four)).toEqual([OVERVIEW, { batch: 1, topic: 0 }, { batch: 1, topic: 1 }, { batch: 2, topic: 0 }, { batch: 2, topic: 1 }]);
  });
  it("leads from a batch to the overview, not to one that is done, once all are reviewed", () => {
    const all = () => true, some = (key: string) => key !== "slide-3";
    expect(nextOf(three, { batch: 1, topic: 0 }, all)).toMatchObject({ to: { batch: 1, topic: 1 } });
    expect(nextOf(three, { batch: 1, topic: 1 }, all)).toMatchObject({ to: OVERVIEW, first: "Back to the overview" });
    expect(nextOf(three, { batch: 1, topic: 1 }, some)).toMatchObject({ to: { batch: 2, topic: 0 }, first: "Next batch" });
  });
  it("stops once at a batch with one topic, and once at a batch nothing explains", () => {
    expect(walk(three)).toEqual([OVERVIEW, { batch: 1, topic: 0 }, { batch: 1, topic: 1 }, { batch: 2, topic: 0 }, { batch: 3, topic: 0 }]);
  });
  it("goes back over the same stops, the other way round", () => {
    const stops = walk(three);
    expect(backOf(three, OVERVIEW)).toBeNull();
    stops.slice(1).forEach((at, i) => expect(backOf(three, at)).toEqual(stops[i]));
  });
  it("says what comes, in two lines", () => {
    const said = (at: Spot, done = 0) => { const { first, second } = nextOf(three, at, (key) => Number(key.slice(6)) <= done); return [first, second]; };
    expect(said(OVERVIEW)).toEqual(["Start with", "Long writes refused"]);
    expect(said({ batch: 1, topic: 0 })).toEqual(["Next: the solution", "Long writes are refused"]);
    expect(said({ batch: 1, topic: 1 })).toEqual(["Next batch", "Logger level"]);
    expect(said({ batch: 2, topic: 0 })).toEqual(["Next batch", "Not explained"]);
    expect(said({ batch: 3, topic: 0 })).toEqual(["Back to the overview", "0 of 3 reviewed"]);
    expect(said({ batch: 3, topic: 0 }, 2)).toEqual(["Back to the overview", "2 of 3 reviewed"]);
    expect(said({ batch: 3, topic: 0 }, 3)).toEqual(["Back to the overview", "All 3 reviewed"]);
  });
  it("goes on with the first batch that isn't reviewed, and when all are offers another look", () => {
    const from = (...done: number[]) => nextOf(three, OVERVIEW, (key) => done.includes(Number(key.slice(6))));
    expect(from(1)).toEqual({ to: { batch: 2, topic: 0 }, first: "Continue with", second: "Logger level" });
    expect(from(2, 3)).toEqual({ to: { batch: 1, topic: 0 }, first: "Continue with", second: "Long writes refused" });
    expect(from(1, 2, 3)).toEqual({ to: { batch: 1, topic: 0 }, first: "All 3 reviewed", second: "Look again", quiet: true });
  });
});

it("ends with the changed code that is in no batch, which nobody has to review", () => {
  const v = { ...three, stray: [{ path: "a.c", also: [], hunks: [{ cl: 7, rows: [] }, { cl: 3, rows: [] }, { cl: 7, rows: [] }] }] };
  expect(stopsOf(three)).toBe(three.batches);
  expect(stopsOf(v).at(-1)).toMatchObject({ n: 0, short: "Other changes", files: v.stray, changelists: [{ cl: 3 }, { cl: 7 }] });
  expect(nextOf(v, { batch: 3, topic: 0 })).toEqual({ to: { batch: 0, topic: 0 }, first: "Next", second: "Other changes" });
  expect(nextOf(v, { batch: 0, topic: 0 })).toEqual({ to: OVERVIEW, first: "Back to the overview", second: "0 of 3 reviewed" });
  expect(backOf(v, { batch: 0, topic: 0 })).toEqual({ batch: 3, topic: 0 });
  expect(nextOf(v, OVERVIEW, () => true)).toMatchObject({ first: "All 3 reviewed", to: { batch: 1 } });
  expect(nextOf({ ...v, batches: [] }, OVERVIEW)).toMatchObject({ to: { batch: 0 }, first: "Start with" });
});
