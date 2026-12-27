import { describe, expect, it } from "vitest";
import { withFiles } from "./anchors";
import { asBatch, fnsOf, headsOf, isOwn, linesOf, pairs, stretches, wholeFile } from "./diff";
import type { Run } from "../board/fold";
import type { CodeRow, FnAt } from "./types";

const row = (more: Partial<CodeRow>): CodeRow => ({ old: null, new: null, text: "", mark: "", cl: null, marks: [], ...more });
const before = [..."abcdefghijklmnopqrstuvwxyz"], after = [...before.slice(0, 5), "F", ...before.slice(6, 20), "new", ...before.slice(20)];
const del = row({ old: 6, text: "f", mark: "del", cl: 1 }), add = row({ new: 6, text: "F", mark: "add", cl: 1 }), more = row({ new: 21, text: "new", mark: "add", cl: 2 });
const show = (rows: CodeRow[]) => rows.map((r) => `${r.old ?? ""}${{ add: "+", del: "-", other: "~", "": "=" }[r.mark]}${r.new ?? ""}${r.text}`);

describe("a file's whole diff", () => {
  const whole = wholeFile([del, add, more], before, after)!;
  it("has every line, the changed ones as the read has them", () => {
    expect(show(whole).slice(4, 8)).toEqual(["5=5e", "6-f", "+6F", "7=7g"]);
    expect(whole).toHaveLength(28);
    expect(whole[5]).toBe(del);
  });
  it("is of an added, a removed or an empty file too", () => {
    expect(show(wholeFile([row({ new: 1, text: "a", mark: "add" })], [], ["a"])!)).toEqual(["+1a"]);
    expect(show(wholeFile([row({ old: 1, text: "a", mark: "del" })], ["a"], [])!)).toEqual(["1-a"]);
    expect(wholeFile([], [], [])).toEqual([]);
  });
  it("isn't made of texts that are no longer those of the read", () => {
    expect(wholeFile([del, add], before, after)).toBeNull();
    expect(wholeFile([del, { ...add, text: "G" }, more], before, after)).toBeNull();
    expect(wholeFile([del, add, more], before.slice(0, 20), after)).toBeNull();
    expect(wholeFile([row({ new: 40, text: "x", mark: "add" })], ["a"], ["a"])).not.toBeNull();       // a line past the end changes nothing drawn
  });
  it("keeps other batches' lines marked as theirs, what they removed too", () => {
    expect(show(asBatch(whole, new Set([more]))).slice(4, 8)).toEqual(["5=5e", "6~f", "~6F", "7=7g"]);
    expect(asBatch(whole, new Set([more])).filter(isOwn)).toEqual([more]);
  });
  it("is broken where the server breaks lines", () => { expect(linesOf("a\r\nb\rc\n\nd\n")).toEqual(["a", "b", "c", "", "d"]); });
  it("folds what is unchanged between two stretches, but no line with a comment", () => {
    const runs = stretches(whole, [], new Set());
    expect(runs.map((r) => [r.kind, r.start, r.end])).toEqual([["show", 0, 10], ["gap", 10, 18], ["show", 18, 28]]);
    expect(stretches(whole, [], new Set([14])).filter((r) => r.kind === "gap")).toEqual([]);
  });
});

describe("what stands above a stretch", () => {
  const whole = wholeFile([del, add, more], before, after)!, runs = stretches(whole, [], new Set());
  const fns: FnAt[] = [{ name: "one", side: "after", first: 2, last: 12 }, { name: "two", side: "after", first: 15, last: 26 }];
  it("is its function, and the changelist where it isn't the one above", () => {
    expect([...headsOf(whole, runs, fnsOf(whole, fns)).values()]).toEqual([{ fns: ["one"], cl: 1 }, { fns: ["two"], cl: 2 }]);
    const same = whole.map((r) => (r.cl ? { ...r, cl: 1 } : r));
    expect([...headsOf(same, runs, fnsOf(same, fns)).values()]).toEqual([{ fns: ["one"], cl: 1 }, { fns: ["two"], cl: undefined }]);
    expect([...headsOf(same, runs, fnsOf(same, [])).values()]).toEqual([{ fns: [], cl: 1 }]);
    expect([...headsOf(same, runs, fnsOf(same, []), true).values()]).toEqual([{ fns: [], cl: 1 }, { fns: [], cl: 1 }]);
  });
  it("names a second changelist where its lines begin", () => {
    const rows = [row({ old: 1, new: 1 }), row({ new: 2, mark: "add", cl: 1 }), row({ new: 3, mark: "add", cl: 2 })];
    expect([...headsOf(rows, [{ kind: "show", start: 0, end: 3 }], fnsOf(rows, []))]).toEqual([[0, { fns: [], cl: 1 }], [2, { fns: [], cl: 2 }]]);
  });
  it("is the function a removed line stood in, not the one that begins after it", () => {
    const rows = [row({ old: 1, mark: "del" }), row({ old: 2, new: 1 })], at = (fn: FnAt) => headsOf(rows, [{ kind: "show", start: 0, end: 2 }], fnsOf(rows, [fn])).get(0)!.fns;
    expect(at({ name: "next", side: "after", first: 1, last: 5 })).toEqual([]);
    expect(at({ name: "gone", side: "before", first: 1, last: 1 })).toEqual(["gone"]);
  });
  it("is the innermost of those round a line", () => {
    const at = (r: CodeRow, ...some: [string, FnAt["side"], number, number][]) =>
      fnsOf([r, row({ old: 9, new: 5 })], some.map(([name, side, first, last]) => ({ name, side, first, last })))(0);
    expect(at(row({ new: 4, mark: "add" }), ["in", "after", 3, 5], ["out", "after", 1, 9], ["was", "before", 4, 4])).toBe("in");
    expect(at(row({ old: 8, mark: "del" }), ["next", "after", 5, 6], ["out", "after", 1, 9])).toBe("out");
    expect(at(row({ old: 8, mark: "del" }), ["out", "after", 1, 9], ["was", "before", 7, 9])).toBe("was");
  });
  it("is worked out for the rows drawn, no more", () => {
    const rows = Array.from({ length: 1000 }, (_, i) => row({ new: i + 1, mark: "add", cl: i < 600 ? 1 : 2 })), asked: number[] = [];
    const some: Run[] = [{ kind: "show", start: 0, end: 300 }, { kind: "gap", start: 300, end: 500 }, { kind: "show", start: 500, end: 1000 }];
    expect([...headsOf(rows, some, (i) => { asked.push(i); return "f"; }, false, 350).keys()]).toEqual([0, 500]);
    expect([asked.length, Math.max(...asked)]).toEqual([350, 549]);
  });
  it("is quickly there for a file of 100,000 removed lines, and at once when a fold or a box opens in it", () => {
    const rows = Array.from({ length: 100_000 }, (_, i) => row({ old: i + 1, mark: "del", cl: 1 }));
    const fns = Array.from({ length: 2000 }, (_, k): FnAt => ({ name: `f${k}`, side: "before", first: k * 50 + 1, last: k * 50 + 48 }));
    const all: Run[] = [{ kind: "show", start: 0, end: rows.length }], start = performance.now();
    const nameAt = fnsOf(rows, fns), heads = headsOf(rows, all, nameAt);
    const took = performance.now() - start;
    expect(heads.get(0)!.fns).toHaveLength(2000);
    expect(took).toBeLessThan(1500);                       // a walk to the end of the run for each line: 10 s
    const again = performance.now();
    for (let i = 0; i < 200; i++) headsOf(rows, all, nameAt, false, 400);
    expect(performance.now() - again).toBeLessThan(200);
  });
});

describe("side by side", () => {
  it("puts what was removed beside what was added", () => {
    const rows = [row({ old: 1, new: 1 }), row({ old: 2, mark: "del" }), row({ old: 3, mark: "del" }), row({ new: 2, mark: "add" }), row({ new: 3, mark: "other" }),
      row({ new: 4, mark: "add" }), row({ old: 4, new: 5 })];
    expect(pairs(rows, 0, 7)).toEqual([[0, 0], [1, 3], [2, 4], [null, 5], [6, 6]]);
    const theirs = [row({ old: 1, mark: "other" }), row({ new: 1, mark: "other" }), row({ old: 2, new: 2 }), row({ old: 3, mark: "other" }), row({ old: 4, new: 3 })];
    expect(pairs(theirs, 0, 5)).toEqual([[0, 1], [2, 2], [3, null], [4, 4]]);      // what another batch removed is on the left, by its old number
  });
});

it("knows the lines of a file whose text is here", () => {
  const index = withFiles(new Map([["a.c|new|1", { text: "x", n: 3 }]]), new Map([["a.c", { after: ["x", "y"], n: 2 }]]));
  expect([index.get("a.c|new|1"), index.get("a.c|new|2"), index.get("a.c|new|3"), index.has("a.c|old|2"), index.has("b.c|new|1")])
    .toEqual([{ text: "x", n: 3 }, { text: "y", n: 2 }, undefined, false, false]);
});
