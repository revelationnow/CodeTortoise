import { describe, expect, it } from "vitest";
import type { Act, Scene } from "../scenes/scene";
import { type Called, calledAt, calledOn, type Callers } from "./callers";
import { placed } from "./map";
import { FIRST, linesAt, linesOf, press, shownAt, valuesAt } from "./moment";
import { anyPath, reachAt, readReach } from "./reach";
import type { SceneView, Stack } from "./types";

const now: Act = { things: [], steps: [
  { text: "A caller sends 100 bytes.", takes: 2, source: "illustration", values: [{ name: "len", value: "100", source: "illustration" }] },
  { text: "The driver refuses.", takes: 3, source: "code", runs: [{ line: 16, stack: "S1" }, { line: 18, after: 1, stack: "S1" }],
    values: [{ name: "err", value: "1", source: "code", after: 1 }] },
  { text: "The caller hears of it.", takes: 2, source: "code", runs: [{ line: null }], values: [{ name: "len", value: "0", source: "code" }] },
] };
const scene: Scene = { name: "One", pitch: "", layout: { kind: "graph" }, code: [{ path: "a.c", old: [10, 14], new: [10, 23] }], before: null, now, confirm: [] };
const S1: Stack = { id: "S1", side: "after", goes_on: false, included_by: "", frames: [{ name: "main", path: "m.c", line: 4 }, { name: "send", path: "a.c", line: null }] };
const view: SceneView = { scene, rows: [], key: "k", stacks: [S1], by: "", tag: "" };
const at = (m: typeof FIRST) => { const s = shownAt(now, m); return { step: s.step, t: s.t }; };

describe("playing", () => {
  it("stands at the end of a step, and plays on from the step's beginning", () => {
    expect(at(FIRST)).toEqual({ step: 0, t: 2 });
    const second = press(now, FIRST, { do: "go", step: 1 }, false);
    expect(at(second)).toEqual({ step: 1, t: 5 });
    const plays = press(now, second, { do: "play" }, false);
    expect(plays).toEqual({ t: 2, playing: true, still: false });
    expect(at(press(now, plays, { do: "tick", seconds: 0.5 }, false))).toEqual({ step: 1, t: 2.5 });
  });
  it("ends on the last step, from where Play starts over", () => {
    const end = press(now, { t: 6.9, playing: true, still: false }, { do: "tick", seconds: 0.2 }, false);
    expect(end).toEqual({ t: 5, playing: false, still: true });
    expect(at(end)).toEqual({ step: 2, t: 7 });
    expect(press(now, end, { do: "play" }, false).t).toBe(0);
  });
  it("goes from step to step without the movement between them, for whoever asked for less of it", () => {
    const plays = press(now, FIRST, { do: "play" }, true);
    expect(at(plays)).toEqual({ step: 0, t: 2 });
    expect(at(press(now, plays, { do: "tick", seconds: 2.1 }, true))).toEqual({ step: 1, t: 5 });
  });
  it("stands where it was paused", () => {
    const m = { t: 2.5, playing: true, still: false };
    expect(at(press(now, m, { do: "pause" }, false))).toEqual({ step: 1, t: 2.5 });
  });
});

describe("beside the picture", () => {
  const lines = (m: typeof FIRST) => { const s = shownAt(now, m); return linesAt(view, "now", s.told, s.t); };
  it("has the line that runs, with the calls that led there", () => {
    expect(lines(FIRST)).toEqual({ lines: [], stack: null, ran: false });
    expect(lines({ t: 2.5, playing: true, still: false })).toEqual({ lines: [{ path: "a.c", side: "after", line: 16 }], stack: S1, ran: true });
    expect(lines(press(now, FIRST, { do: "go", step: 1 }, false)).lines).toEqual([{ path: "a.c", side: "after", line: 18 }]);
    expect(lines(press(now, FIRST, { do: "go", step: 2 }, false))).toEqual({ lines: [], stack: null, ran: true });
    expect(linesOf(view, "now").map((l) => l.line)).toEqual([16, 18]);
    expect(linesOf(view, "before")).toEqual([]);
  });
  it("lists every value from the start, and what a step changed with what it was", () => {
    const of = (step: number) => { const s = shownAt(now, press(now, FIRST, { do: "go", step }, false)); return valuesAt(now, s.step, s.told, s.t).map((v) => [v.name, v.value, v.was]); };
    expect(of(0)).toEqual([["len", "100", null], ["err", "", null]]);
    expect(of(1)).toEqual([["len", "100", null], ["err", "1", ""]]);
    expect(of(2)).toEqual([["len", "0", "100"], ["err", "1", null]]);
  });
});

describe("the map", () => {
  const sys = (...names: string[]) => names.map((name) => ({ name, does: "", batches: [] })), pass = (src: string, dst: string) => ({ src, dst, text: `${src} to ${dst}` });
  it("keeps the order it gets while neighbours are all that is joined", () => {
    const { cells, joins, rest } = placed(sys("a", "b", "c"), [pass("a", "b"), pass("c", "a")]);
    expect(cells.map((c) => c.name)).toEqual(["a", "b", "c"]);
    expect(joins.map((j) => [j.from, j.to])).toEqual([[0, 1], [2, 0]]);
    expect(rest).toEqual([]);
  });
  it("puts joined parts next to each other, and tells the rest", () => {
    const { cells, joins } = placed(sys("a", "b", "c", "d"), [pass("a", "d"), pass("b", "c")]);
    expect(joins).toHaveLength(2);
    expect(cells).toHaveLength(4);
    expect(placed(sys("a", "b"), [pass("a", "b"), pass("b", "a"), pass("a", "x")]).rest.map((p) => p.dst)).toEqual(["a", "x"]);
  });
});

it("knows which functions a line names, of its own file first", () => {
  const f = (name: string, path: string, first = 1, side: "before" | "after" = "after") => ({ name, path, side, first, last: first + 5 }) as Called;
  const all: Callers = { included: {}, functions: [f("send", "a.c", 1), f("send", "a.c", 9), f("send", "b.c"), f("ns::flush", "b.c"), f("open", "x.c"), f("open", "y.c"), f("send", "a.c", 1, "before")] };
  const on = (text: string, path = "a.c", side: "before" | "after" = "after") => calledOn(all, { path, side, line: 3 }, text).map((x) => `${x.path}:${x.first}`);
  expect(on("  if (send(1) || send (2)) free(p);")).toEqual(["a.c:1", "a.c:9"]);
  expect([on("return flush(send(x));", "b.c"), on("open(1);"), on("send = 1;"), on("send(1);", "a.c", "before")]).toEqual([["b.c:1", "b.c:1"], ["x.c:1", "y.c:1"], [], ["a.c:1"]]);
});

describe("how a line is reached", () => {
  const fn = (over: Partial<Called>): Called => ({ name: "send", path: "a.c", side: "after", first: 10, last: 23, entry: "", callers: [], more: 0, others: false, pointer: true, way: [], goes_on: false, cut: false, ...over });
  const all = (...functions: Called[]) => ({ functions, included: {} });
  const bare: SceneView = { ...view, scene: { ...scene, now: { ...now, steps: now.steps.map((s) => ({ ...s, runs: s.runs?.map(({ stack: _, ...r }) => r) })) } } };
  const reach = (v: SceneView, m: typeof FIRST, known: Callers | null) => { const s = shownAt(v.scene.now, m); return reachAt(v, "now", s.told, s.t, known); };
  const step = (n: number) => press(now, FIRST, { do: "go", step: n }, false);
  it("goes by the scene's own path, first and last where nothing runs", () => {
    expect(reach(view, FIRST, null)).toMatchObject({ when: "first", stack: S1, at: { line: 16 }, found: false });
    expect(reach(view, step(1), null)).toMatchObject({ when: "now", stack: S1, at: { line: 18 } });
    expect(reach(view, step(2), null)).toMatchObject({ when: "last", stack: S1, at: { line: 18 } });
  });
  it("shows what was found where the scene names none, as found, and claims nothing where several call it", () => {
    const way = [{ name: "main", path: "m.c", line: 4, lines: 1 }], one = all(fn({ callers: way, way }));
    expect(reach(bare, step(1), one)).toMatchObject({ found: true, stack: { frames: [...way, { name: "send", path: "a.c", line: null }] } });
    expect(anyPath(bare, "now", one)).toBe(true);
    const two = all(fn({ callers: [...way, ...way] }));
    expect(reach(bare, step(1), two)).toMatchObject({ found: false, stack: null, called: { name: "send" } });
    expect([anyPath(bare, "now", two), anyPath(bare, "now", null), reach(bare, FIRST, two)]).toEqual([false, false, null]);
  });
  it("tells the inner of two functions that hold a line, in its own version", () => {
    const f = all(fn({}), fn({ name: "inner", first: 15, last: 17 }), fn({ name: "old", side: "before", first: 1, last: 99 }));
    expect(calledAt(f, { path: "a.c", side: "after", line: 16 })?.name).toBe("inner");
    expect(calledAt(f, { path: "b.c", side: "after", line: 16 })).toBeNull();
  });
  it("is told of the function that is read too, whose callers may be unknown", () => {
    const at = { path: "a.c", side: "after" as const, line: 18 }, way = [{ name: "main", path: "m.c", line: 4, lines: 1 }], one = all(fn({ callers: way, way }));
    expect(readReach(at, "send", one)).toMatchObject({ at, still: true, found: true, stack: { frames: [...way, { name: "send", path: "a.c", line: null }] } });
    expect(readReach(at, "send", null)).toMatchObject({ still: true, found: false, stack: { goes_on: false, frames: [{ name: "send", path: "a.c", line: null }] } });
  });
});
