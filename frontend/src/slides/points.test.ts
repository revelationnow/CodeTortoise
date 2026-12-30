import { describe, expect, it } from "vitest";
import type { Spot } from "./order";
import { KIND_LABEL } from "../reading/checks";
import { saysOf } from "./kinds";
import { backPoint, became, fixesSaid, isDone, isSettled, itemAt, itemsOf, listOf, marked, nextPoint, openPlaces, placesSaid, spotOfItem, tally, waits, withDone, worstOf } from "./points";
import type { More, Point, PointKind, Slide, SlidesView } from "./types";

const point = (key: string, kind: PointKind, more: Partial<Point> = {}): Point => ({ key, kind, title: `Title ${key}`, what: "", hit: "", ask: "", reads: [], lines: [], checks: [], known: [],
  scene: null, state: "open", by: "", said: "", again: false, cl: null, about: "", sign: "", note: "", shown: "", ...more });
const NOTHING: More = { rows: [], effects: [], unjudged: [], look: [], left_out: [], unknown: [], marked: [], taken_out: [] };
const row = (check: string) => ({ at: "", check, text: check, path: "a.c", line: 1 });
const slide = (n: number, points: Point[], more: Partial<More> = {}): Slide => ({ n, key: `slide-${n}`, title: "", short: `Batch ${n}`, kind: "fix", changelists: [], files: [], reached: [],
  issue: null, solution: null, scene: null, reviewed_by: [], points, more: { ...NOTHING, ...more } });
const view = (...batches: Slide[]): SlidesView => ({ role: "creator", headline: "", systems: [], passes: [], batches, files: {}, stray: [], notes: [] });
const OVERVIEW: Spot = { batch: null, topic: 0 }, none = () => false, all = () => true;

const v = view(slide(1, [point("a", "check"), point("b", "note")], { rows: [{ label: "Hazard", rows: [row("k1"), row("k2")], shown: 2, at: "", text: "" }] }), slide(2, []),
               slide(3, [point("c", "fix"), point("d", "reason")]));

describe("the creator's way", () => {
  it("goes over every point, then the places no point holds, batch by batch, and passes only a batch with nothing", () => {
    const out: Spot[] = [], said: string[] = [];
    let n = nextPoint(v, OVERVIEW, none)!;
    expect(n.to).toEqual({ batch: 3, topic: 0 });          // the most harmful is where it starts
    n = { ...n, to: { batch: 1, topic: 0 } };
    for (; n.to.batch !== null; n = nextPoint(v, n.to, none)!) { out.push(n.to); said.push(`${n.first}|${n.second}`); }
    expect(out).toEqual([{ batch: 1, topic: 0 }, { batch: 1, topic: 1 }, { batch: 1, topic: 2 }, { batch: 3, topic: 0 }, { batch: 3, topic: 1 }]);
    expect(said).toEqual(["Start with|Batch 3", "Next point, 2 of 2|Title b", "Next|Other places", "Next batch|Batch 3", "Next point, 2 of 2|Title d"]);
    expect([n.first, n.second]).toEqual(["Back to the overview", "3 still open"]);
    out.forEach((at, i) => expect(backPoint(v, at)).toEqual(out[i - 1] ?? OVERVIEW));
  });
  it("leads from the overview to what is open, by its harm and then by its batch, whatever was read, then to what nobody read", () => {
    const from = (read: string[]) => { const { to, first, second } = nextPoint(v, OVERVIEW, (id) => read.includes(id))!; return [to.batch, to.topic, first, second]; };
    expect(from([])).toEqual([3, 0, "Start with", "Batch 3"]);
    expect(from(["a", "c"])).toEqual([3, 0, "Continue with", "Batch 3"]);
    const after = (keys: string[], checks: string[] = []) => { const w = marked(keys.reduce((w, key) => became(w, { key, state: "fine", by: "ana", said: "", again: false, sign: "s", note: "" }), v), checks, true); const n = nextPoint(w, OVERVIEW, (id) => id === "a")!; return [n.to.batch, n.to.topic, n.second]; };
    expect(after(["c"])).toEqual([1, 0, "Batch 1"]);
    expect(after(["c", "a"])).toEqual([3, 1, "Title d"]);
    expect(after(["c", "a", "d"])).toEqual([1, 2, "Other places"]);
    expect(after(["c", "a", "d"], ["k1", "k2"])).toEqual([1, 1, "Title b"]);               // the note, which nobody read
    const two = view(slide(1, [point("x", "check")]), slide(2, [point("y", "check"), point("z", "fix")]));
    expect(listOf(two).map((x) => x.item.id)).toEqual(["z", "x", "y"]);
    const done = marked(["a", "c", "d"].reduce((w, key) => became(w, { key, state: "fine", by: "ana", said: "", again: false, sign: "s", note: "" }), v), ["k1", "k2"], true);
    expect(nextPoint(done, OVERVIEW, all)).toMatchObject({ first: "Everything is settled", second: "Look again", quiet: true });
    expect(nextPoint(done, { batch: 3, topic: 1 }, all)!.second).toBe("Everything is settled");
    const promise = became(done, { key: "c", state: "fixing", by: "ana", said: "", again: false, sign: "s", note: "" });
    expect(nextPoint(promise, OVERVIEW, all)).toMatchObject({ first: "1 to fix", second: "Look again", quiet: true });          // no open work, and not settled
    expect(nextPoint(promise, { batch: 3, topic: 1 }, all)!.second).toBe("1 to fix");
  });
  it("leads on from a batch with nothing to settle, from the changes in none back, and nowhere without a point", () => {
    expect(nextPoint(v, { batch: 2, topic: 0 }, none)!.to).toEqual({ batch: 3, topic: 0 });
    expect([nextPoint(v, { batch: 0, topic: 0 }, none)!.to, backPoint(v, { batch: 0, topic: 0 })]).toEqual([OVERVIEW, OVERVIEW]);
    expect(nextPoint(view(slide(1, [])), OVERVIEW, none)).toBeNull();
  });
  it("names an item in the address by its key, so that it is found when others come before it", () => {
    expect([0, 1, 2].map((i) => spotOfItem(v.batches[0], i))).toEqual([undefined, "b", "more"]);
    expect(["b", "more", "gone", undefined].map((s) => itemAt(v.batches[0], s))).toEqual([1, 2, 0, 0]);
  });
});

describe("what is still to settle", () => {
  it("is counted by kind; a note is nothing to settle, and one that will be fixed is answered", () => {
    expect(tally([point("a", "fix"), point("b", "check"), point("c", "check"), point("d", "reason"), point("e", "note")])).toBe("1 to fix, 2 to check, 1 reason missing");
    expect(tally([point("a", "fix", { state: "fixing" }), point("d", "reason"), point("e", "reason")])).toBe("2 reasons missing");
    expect(tally([])).toBe("");
    // what they said they'd fix has a count of its own, in other words beside what they said nothing of
    const fixing = [point("a", "fix", { state: "fixing" }), point("b", "check", { state: "fixing" })];
    expect([fixesSaid(fixing), fixesSaid([...fixing, point("c", "check")]), fixesSaid([...fixing, point("c", "fix")]), fixesSaid([point("c", "fix")])]).toEqual(["2 to fix", "2 to fix", "2 you’ll fix", ""]);
    const items = itemsOf(slide(1, [...fixing, point("c", "fix"), point("d", "fix", { state: "fine" })]));
    expect([items.map(isDone), items.map(waits)]).toEqual([[false, false, false, true], [false, false, true, false]]);
    expect([worstOf(v.batches[0]), worstOf(v.batches[1]), worstOf(v.batches[2])]).toEqual(["check", null, "fix"]);
  });
  it("lists the most harmful first, notes after them, and the places last", () => {
    expect(listOf(v).map((x) => x.item.id)).toEqual(["c", "a", "d", "b", "slide-1|more"]);
  });
  it("counts places by what a press settles, and what was settled in Explore", () => {
    const u = (finding: string, state: "open" | "ack", checks: string[] = []) => ({ at: "", finding, text: "", path: "", line: null, checks, state });
    const m = { ...NOTHING, unjudged: [u("F1", "open"), u("F2", "ack"), u("F3", "open", ["x", "y"])], unknown: [{ at: "", text: "Why 64?", checks: [] }], marked: ["x"] };
    expect([openPlaces(m), openPlaces({ ...m, marked: ["x", "y"] })]).toEqual([2, 1]);
    expect(itemsOf(slide(1, [], m))[0].title).toBe("Other places: 2 to look over, 1 only to know");
    expect([placesSaid([m]), placesSaid([m, null, m]), placesSaid([{ ...m, unjudged: [u("F2", "ack")] }]), placesSaid([{ ...NOTHING, unknown: m.unknown }]), placesSaid([NOTHING, null])])
      .toEqual(["2 to look over, 1 only to know", "4 to look over, 2 only to know", "all looked over, 1 only to know", "1 only to know", ""]);
    expect(itemsOf(slide(1, [], { look: ["the build"] })).map((i) => [i.title, waits(i)])).toEqual([["What the AI left out", false]]);
  });
});

it("calls a batch settled when nothing in it waits, and never one that nobody could explain", () => {
  const told = { name: "The solution" } as Slide["solution"], done = point("a", "fix", { state: "fine" });
  expect(isSettled({ ...slide(1, [point("a", "fix", { state: "fixing" })]), solution: told })).toBe(false);
  expect([{ ...slide(1, [done]), solution: told }, slide(1, []), { ...slide(1, [point("a", "fix")]), solution: told }, { ...slide(1, [], { rows: [{ label: "", rows: [row("k")], shown: 1, at: "", text: "" }] }), solution: told }].map(isSettled)).toEqual([true, false, false, false]);
});

it("says what may be wrong instead of the tool's names, and keeps a name it doesn't know", () => {
  const kinds = [...Object.values(KIND_LABEL), "Not judged"];
  expect(kinds.filter((k) => saysOf(k) === k)).toEqual([]);
  expect(new Set(kinds.map(saysOf)).size).toBe(kinds.length);
  expect(saysOf("Something new")).toBe("Something new");
});

describe("a page that stays while something is done", () => {
  it("takes what became of its points and checks from a newer explanation, and none of its words", () => {
    const next = view(slide(1, [point("a", "check", { title: "Another title", state: "fine", by: "ana", said: "Meant so." })], { rows: v.batches[0].more!.rows, marked: ["k2"] }));
    const now = withDone(marked(v, ["k1"], true), next);
    expect(now.batches[0].points!.map((p) => [p.title, p.state, p.by, p.said])).toEqual([["Title a", "fine", "ana", "Meant so."], ["Title b", "open", "", ""]]);
    expect(now.batches[0].more!.marked).toEqual(["k2"]);
    expect(now.batches[2]).toEqual(v.batches[2]);
  });
});
