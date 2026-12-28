import { describe, expect, it } from "vitest";
import type { Act, Scene } from "../scenes/scene";
import { placed } from "./map";
import { FIRST, linesAt, linesOf, press, shownAt, valuesAt } from "./moment";
import type { SceneView, Stack } from "./types";

const now: Act = { things: [], steps: [
  { text: "A caller sends 100 bytes.", takes: 2, source: "illustration", values: [{ name: "len", value: "100", source: "illustration" }] },
  { text: "The driver refuses.", takes: 3, source: "code", runs: [{ line: 16, stack: "S1" }, { line: 18, after: 1, stack: "S1" }],
    values: [{ name: "err", value: "1", source: "code", after: 1 }] },
  { text: "The caller hears of it.", takes: 2, source: "code", runs: [{ line: null }], values: [{ name: "len", value: "0", source: "code" }] },
] };
const scene: Scene = { name: "One", pitch: "", layout: { kind: "graph" }, code: [{ path: "a.c", old: [10, 14], new: [10, 23] }], before: null, now, confirm: [] };
const S1: Stack = { id: "S1", side: "after", goes_on: false, included_by: "", frames: [{ name: "main", path: "m.c", line: 4 }, { name: "send", path: "a.c", line: null }] };
const view: SceneView = { scene, rows: [], key: "k", stacks: [S1], by: "" };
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
