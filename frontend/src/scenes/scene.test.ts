import { describe, expect, it, test } from "vitest";
import { type Act, at, length, outdented, type Row, running, type Scene, shownCode, starts, upTo, values, whereOf } from "./scene";
import type { Sample } from "./samples";

const samples = Object.entries(import.meta.glob<Sample>("./samples/*.json", { eager: true, import: "default" }))
  .map(([path, s]) => [path.replace(/.*\/|\.json/g, ""), s.scene] as [string, Scene]);
const acts = samples.flatMap(([name, s]) =>
  [["Before", s.before] as const, ["Now", s.now] as const].flatMap(([a, act]) => act ? [[`${name}, ${a}`, act] as [string, Act]] : []));
const scene = (name: string) => samples.find(([n]) => n === name)![1];
const things = (act: Act, t: number) => Object.fromEntries(at(act, t));

/** An act of one-second steps, each with the moves given. */
const act = (things: Act["things"], ...moves: NonNullable<Act["steps"][0]["moves"]>[]): Act =>
  ({ things, steps: moves.map((m) => ({ text: "It moves.", takes: 1, source: "code", moves: m })) });

it("finds the six samples", () => expect(samples).toHaveLength(6));

test.each(acts)("a moment is the same however it is reached: %s", (_, a) => {
  for (let t = 0; t <= length(a); t += 0.25) {
    const alone = structuredClone([at(a, t), running(a, t), values(a, t)]);
    at(a, t + 5); running(a, t + 5); values(a, t + 5);
    expect([at(a, t), running(a, t), values(a, t)]).toEqual(alone);
  }
});

test("steps start where the one before ends", () => {
  const a = scene("rebase-graph").before!;
  expect(starts(a).map((t) => Math.round(t * 1000) / 1000)).toEqual([0, 2.6, 5.6, 8.4, 10.4]);
  expect(length(a)).toBeCloseTo(13);
});

describe("things", () => {
  const box = { id: "a", kind: "box", at: "0,0" } as const, bar = { id: "b", kind: "bar", at: "x", shown: false } as const;

  it("go from one slot to the next", () => {
    const a = act([box], [{ thing: "a", after: 0.2, takes: 0.6, do: "go", to: "3,1" }]);
    expect(things(a, 0.1).a).toMatchObject({ at: "0,0", along: 1, opacity: 1 });
    expect(things(a, 0.5).a).toMatchObject({ from: "0,0", at: "3,1", along: 0.5 });
    expect(things(a, 0.8).a).toMatchObject({ at: "3,1", along: 1 });
    expect(things(a, 0.8).a.from).toBeUndefined();
  });

  it("fade in and out, and are born again", () => {
    const a = act([{ ...box, shown: false }], [{ thing: "a", after: 0.5, takes: 0.4, do: "appear" }],
      [{ thing: "a", takes: 0.4, do: "disappear" }], [{ thing: "a", after: 0.5, takes: 0, do: "appear" }]);
    expect(things(a, 0.4).a.opacity).toBe(0);
    expect(things(a, 0.7).a.opacity).toBeCloseTo(0.5);
    expect(things(a, 0.7).a.born).toBe(0.5);
    expect(things(a, 1.2).a.opacity).toBeCloseTo(0.5);
    expect(things(a, 1.6).a.opacity).toBe(0);
    expect(things(a, 2.5).a).toMatchObject({ opacity: 1, born: 2.5 });
  });

  it("grow to the moment the last growth ends, across a step's border too", () => {
    const a = act([bar], [{ thing: "b", after: 0.4, takes: 0, do: "appear" }, { thing: "b", after: 0.4, takes: 0.6, do: "grow" }],
      [{ thing: "b", takes: 0.5, do: "grow" }]);
    expect(things(a, 0.7).b.grown).toBeCloseTo(0.3);
    expect(things(a, 1).b.grown).toBeCloseTo(0.6);
    expect(things(a, 1.25).b.grown).toBeCloseTo(0.85);
    expect(things(a, 2).b.grown).toBeCloseTo(1.1);
  });

  it("take the defaults that a scene leaves out", () => {
    expect(things(act([{ id: "a", kind: "box" }], []), 0).a).toMatchObject({ label: "", look: "plain", at: "", opacity: 1 });
  });

  it("ignore a move of a thing there isn't", () => {
    expect(() => at(act([box], [{ thing: "q", do: "appear" }]), 1)).not.toThrow();
  });
});

test("the end of a step shows its last move done, and none of the next step's", () => {
  const a = scene("rebase-disk").before!, end = upTo(a, 3);
  expect(at(end, length(end)).get("names")).toMatchObject({ label: "points to Y′", look: "plain" });
  expect(at(a, length(end)).get("names")).toMatchObject({ label: "points to Y′ (Z is lost)", look: "bad" });
});

test("two actors run two lines at once", () => {
  const a = scene("radio-lanes").before!;
  expect(running(a, 1.5)).toEqual([{ actor: "A", excerpt: 0, line: 5, thing: "a-data-1" }, { actor: "B", excerpt: 0, line: 5, thing: "b-data-1" }]);
});

test("nothing runs until a line does, and then until the next", () => {
  const a = scene("rebase-graph").before!;
  expect(running(a, 1)).toEqual([]);
  expect(running(a, 2)).toEqual([{ actor: "", excerpt: 0, line: 1, thing: "" }]);
  expect(running(a, 9)).toEqual([{ actor: "", excerpt: 0, line: null, thing: "" }]);
});

test("a value stands, with its source, since the moment it changed", () => {
  const a = scene("rebase-graph").before!, tip = (t: number) => values(a, t).find((v) => v.name === "tip");
  expect(tip(1)).toEqual({ actor: "", name: "tip", value: "C", source: "illustration", since: 0 });
  expect(tip(5)).toMatchObject({ value: "X′", source: "code" });
  expect(tip(5)!.since).toBeCloseTo(3.65);
});

describe("the indentation all rows share is left out", () => {
  const cases: [string, string[], string[]][] = [
    ["tabs", ["\t\tif (a)", "\t\t\tb();", "\t\tc();"], ["if (a)", "    b();", "c();"]],
    ["spaces", ["    if (a)", "      b();"], ["if (a)", "  b();"]],
    ["blank rows don't count", ["\t\ta();", "", "  ", "\t\tb();"], ["a();", "", "", "b();"]],
    ["tabs with a few spaces after or before", ["\ta();", "  \tb();", "\t  c();"], ["a();", "b();", "  c();"]],
    ["four spaces beside tabs mean that a tab stands for eight", ["    while (a) {", "\tb();", "\t    c();", "\t\td();"], ["while (a) {", "    b();", "        c();", "            d();"]],
    ["a row at the edge keeps all as it is", ["int f()", "{", "\ta();", "}"], ["int f()", "{", "    a();", "}"]],
    ["what stands within a row stays", ["\ta;\t/* b */  "], ["a;\t/* b */  "]],
    ["none", [], []], ["only blank rows", ["\t", ""], ["", ""]],
  ];
  test.each(cases)("%s", (_, rows, shown) => expect(outdented(rows)).toEqual(shown));
});

test("excerpts of one file keep how deep they stand in it, and a tab is as wide in all of them", () => {
  const row = (excerpt: number, text: string): Row => ({ excerpt, old: null, new: 1, text });
  const code = ["a.c", "b.c", "a.c"].map((path) => ({ path, old: null, new: [1, 1] as [number, number] }));
  const rows = [row(0, "\tif (one)"), row(1, "\t\tother();"), row(2, "\t\tinner();"), row(2, "")];
  expect(shownCode(code, rows).map((e) => e.map((r) => r.text))).toEqual([["if (one)"], ["other();"], ["    inner();", ""]]);
  rows[0].text = "    if (one)";                    // four spaces beside the other box's tabs
  rows[2].text = "\tinner();";
  const shown = shownCode(code, rows);
  expect(shown.map((e) => e.map((r) => r.text))).toEqual([["if (one)"], ["other();"], ["    inner();", ""]]);
  expect(shown[0][0]).toEqual({ ...rows[0], text: "if (one)" });
});

test.each<[string, [number, number] | null, [number, number] | null]>([
  ["Line 5", [5, 5], [5, 5]], ["Lines 5 to 7", [5, 7], [5, 7]], ["Line 5 before, lines 6 to 7 now", [5, 5], [6, 7]],
  ["Lines 5 to 7 before", [5, 7], null], ["Line 9 now", null, [9, 9]],
])("where an excerpt stands is said: %s", (said, old, now) => expect(whereOf({ path: "a.c", old, new: now })).toBe(said));
