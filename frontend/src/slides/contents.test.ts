import { describe, expect, it } from "vitest";
import type { CodeRow, FileRow, FnAt } from "../guided/types";
import { contentsOf, folds, functionsIn, reachedRows } from "./contents";
import type { Reached } from "./types";

const row = (mark: CodeRow["mark"], old: number | null, now: number | null): CodeRow => ({ old, new: now, text: "x", mark, cl: 7, marks: [] });
const file = (path: string, ...rows: CodeRow[]): FileRow => ({ path, also: [], hunks: [{ cl: 7, rows }] });
const fn = (name: string, side: FnAt["side"], first: number, last: number): FnAt => ({ name, side, first, last });

describe("the files of a batch and what they change", () => {
  const says = (f: FileRow, ...all: FnAt[]) => contentsOf([f], () => all)[0].functions.map((x) => `${x.name}|${x.more}|${x.at.side}:${x.at.line}`);
  it("names a function once, at its first new line, also where old lines come before that", () => {
    expect(says(file("a.c", row("", 9, 9), row("del", 10, null), row("add", null, 10), row("add", null, 11), row("other", 12, 12), row("add", null, 30)), fn("send", "before", 8, 20), fn("send", "after", 8, 21), fn("read", "after", 25, 40), fn("idle", "after", 50, 60)))
      .toEqual(["send||after:10", "read||after:30"]);
  });
  it("keeps two of one name apart, and says of one that is gone that it is old code", () => {
    expect(says(file("a.c", row("add", null, 3), row("add", null, 23)), fn("twice", "after", 1, 9), fn("twice", "after", 20, 29))).toEqual(["twice|line 1|after:3", "twice|line 20|after:23"]);
    expect(says(file("a.c", row("del", 3, null)), fn("gone", "before", 1, 9))).toEqual(["gone|old code|before:3"]);
    expect(says(file("a.c", row("del", 23, null)), fn("twice", "before", 1, 9), fn("twice", "before", 20, 29), fn("twice", "after", 1, 9), fn("twice", "after", 20, 28))).toEqual(["twice||before:23"]);
  });
  it("has a file without functions, and one without a line", () => {
    expect(contentsOf([file("notes.md", row("add", null, 4)), file("logo.png")], () => [])).toEqual([{ path: "notes.md", at: { path: "notes.md", side: "after", line: 4 }, functions: [] }, { path: "logo.png", at: null, functions: [] }]);
  });
});

describe("the code that a change reaches", () => {
  const at = (label: string, path: string, line: number, how = "names it", changed = false): Reached => ({ label, path, line, how, changed, rows: [], folds: [] });
  it("is one row for each function, the nearest outside the change first, and leaves no place out", () => {
    const all = [at("t", "tests/a.c", 1), at("own", "d/a.c", 2, "reads it", true), at("far", "z/f.c", 3), at("b", "d/b.c", 4, "result stored"), at("b", "d/b.c", 5), at("b", "d/b.c", 6), at("in", "d/a.c", 7), at("b", "z/f.c", 8)], rows = reachedRows(all, ["d/a.c"]);
    expect(rows.map((r) => `${r.label}:${r.places.length}:${r.how}`)).toEqual(["in:1:names it", "b:3:in 2 ways", "far:1:names it", "b:1:names it", "t:1:names it", "own:1:reads it"]);
    expect(rows.flatMap((r) => r.places).sort((a, b) => a.line! - b.line!)).toEqual(all);
  });
});

describe("a kind of the other places", () => {
  it("is folded only while it has many, so nothing is closed without a button that opens it", () => {
    expect([folds(5, 3, false), folds(5, 3, true)]).toEqual([{ many: true, open: false }, { many: true, open: true }]);
    expect([folds(3, 3, false), folds(1, 3, true)]).toEqual([{ many: false, open: true }, { many: false, open: true }]);         // it had more a moment ago
  });
});

describe("the functions of a file", () => {
  const called = (path: string) => ({ name: "wait", path, side: "after" as const, first: 3, last: 9, entry: "" as const, callers: [], more: 0, others: false, pointer: true, way: [], goes_on: false, cut: false });
  it("are those that the page came with, and of a file outside the change those whose callers were looked up", () => {
    const own = [fn("send", "after", 1, 9)], all = { included: {}, functions: [called("a.c"), called("b.c")] };
    expect(functionsIn(own, all, "a.c")).toBe(own);
    expect(functionsIn([], all, "b.c")).toEqual([fn("wait", "after", 3, 9)]);
    expect([functionsIn([], undefined, "b.c"), functionsIn([], null, "b.c"), functionsIn([], all, "c.c")]).toEqual([[], [], []]);
  });
});
