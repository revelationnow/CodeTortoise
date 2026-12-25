import { describe, expect, it } from "vitest";
import type { Comment } from "../api";
import { codeItems, lineDiff, lineKey, plainLines, type Side } from "../board/codeRows";
import { foldRuns } from "../board/fold";
import { onLine } from "../lib/anchors";
import { fileThreads, othersText } from "./fileThreads";

const PATH = "//d/logger.c";
let id = 0;
const on = (side: Side, line: number, cl?: number | null, parent_id: number | null = null) =>
  ({ id: ++id, parent_id, anchor_kind: "line", anchor: { path: PATH, side, line, ...(cl === undefined ? {} : { cl }) } }) as unknown as Comment;

/** Twenty lines, "l1" to "l20", with some replaced, and those given as null left out. */
const text = (change: Record<number, string | null>) =>
  Array.from({ length: 20 }, (_, i) => (i + 1 in change ? change[i + 1] : `l${i + 1}`)).filter((l) => l !== null).map((l) => `${l}\n`).join("");
// CL 103 removes line 5 and changes line 2, CL 104 changes line 2 again and brings line 5 back, CL 105 changes line 18
const T0 = text({}), T1 = text({ 2: "one", 5: null }), T2 = text({ 2: "two" }), T3 = text({ 2: "two", 18: "three" });
const MANY = { cls: [103, 104, 105], steps: { 103: [T0, T1], 104: [T1, T2], 105: [T2, T3] } as Record<number, string[]>, all: [T0, T3] };
const ONE = { cls: [101], steps: { 101: [T0, T1] } as Record<number, string[]>, all: [T0, T1] };
type Review = typeof MANY;

/** The ids of the threads the panel draws under a line, as FileDiff and CodeView do, for each time one is drawn. */
function drawn(r: Review, comments: Comment[], cl: number | null, mode: "unified" | "split", folded: boolean) {
  const lines = lineDiff(...(cl === null ? r.all : r.steps[cl]) as [string, string]);
  const at = fileThreads(comments, PATH, r.cls, cl, lines, mode);
  const keys = new Set(comments.filter((c) => c.parent_id === null && onLine(c, PATH, c.anchor.side as Side, c.anchor.line as number, cl, r.cls))
    .map((c) => lineKey(c.anchor.side as Side, c.anchor.line as number)));
  const runs = folded ? foldRuns(lines, [], at.rows) : [{ kind: "show", start: 0, end: lines.length }];
  const ids = runs.filter((run) => run.kind === "show").flatMap((run) => codeItems(lines.slice(run.start, run.end), mode, [], keys))
    .flatMap((i) => (i.kind === "thread" ? comments.filter((c) => c.parent_id === null && onLine(c, PATH, i.side, i.no, cl, r.cls)).map((c) => c.id) : []));
  return { ids, ...at };
}

describe("where a file's line threads are in the full review", () => {
  for (const [name, r] of [["one CL", ONE], ["three CLs", MANY]] as const)
    for (const mode of ["unified", "split"] as const)
      for (const folded of [true, false])
        it(`are each on a line, listed under the diff or named by the picker, once (${name}, ${mode}, ${folded ? "changes" : "full file"})`, () => {
          const comments = (["new", "old"] as const).flatMap((side) => [1, 2, 5, 11, 18, 20, 99].flatMap((line) =>
            [undefined, null, ...r.cls, 999].map((cl) => on(side, line, cl))));
          comments.push({ ...on("new", 1), anchor: { depot: PATH, cl: r.cls[0], side: "old", line: 2 } }, { ...on("new", 1), anchor: { path: PATH } });
          for (const cl of [null, ...r.cls]) {
            const at = drawn(r, comments, cl, mode, folded);
            for (const c of comments) {
              const home = r.cls.includes(c.anchor.cl as number) ? (c.anchor.cl as number) : null;
              const places = at.ids.filter((i) => i === c.id).length + at.off.filter((o) => o.root === c).length;
              const said = at.others.filter((o) => o.roots.includes(c)).map((o) => o.cl);
              expect(places + said.length, JSON.stringify([cl, c.anchor])).toBe(1);
              if (said.length) {                             // and is there, once, when that diff is picked
                expect(said).toEqual([home]);
                const there = drawn(r, comments, home, mode, folded);
                expect(there.ids.filter((i) => i === c.id).length + there.off.filter((o) => o.root === c).length).toBe(1);
              }
            }
          }
        });

  const all = lineDiff(T0, T3);
  const place = (c: Comment) => {
    const at = drawn(MANY, [c], null, "split", true);
    return at.ids.length ? "line" : at.off.length ? at.off[0].about : at.others.map((o) => othersText(o)).join();
  };

  it("draws the last CL's new lines and the first CL's old ones with all CLs together, as those are its texts", () => {
    expect(place(on("new", 18, 105))).toBe("line");
    expect(place(on("new", 9, 105))).toBe("line");                                  // an unchanged line, unfolded for it
    expect(place(on("old", 2, 103))).toBe("line");                                  // beside its replacement
    for (const c of [on("new", 2, 103), on("new", 2, 104), on("old", 2, 104)]) expect(place(c)).toBe(`1 comment on CL ${c.anchor.cl}'s diff`);
    expect(place(on("old", 18, 105))).toBe("1 comment on CL 105's diff");
    expect(place(on("old", 5, 103))).toBe("1 comment on CL 103's diff");            // removed there, but back in the end
  });

  it("names what a CL's own diff leaves out, all CLs' too", () => {
    const list = [on("new", 18), on("new", 18, 105), on("new", 2, 103), on("new", 3, 103), on("old", 2, 104)];
    const at = fileThreads([...list, on("new", 2, 103, list[2].id)], PATH, MANY.cls, 104, lineDiff(T1, T2), "unified");
    expect(at.others.map(othersText)).toEqual(["1 comment on all CLs' diff", "2 comments on CL 103's diff", "1 comment on CL 105's diff"]);
    expect(at.off).toEqual([]);
  });

  it("lists what no diff of the file draws, with the line it was on", () => {
    const list = [on("new", 99), on("old", 5), on("new", 3, 999), { ...on("new", 1), anchor: { path: PATH } } as Comment];
    const at = fileThreads(list, PATH, MANY.cls, null, all, "unified");
    expect(at.off.map((o) => o.about)).toEqual(["on line 99", "on old line 5", "on line 3 of CL 999", "on this file"]);
    expect(fileThreads([on("new", 1, 101)], PATH, [], null, plainLines("a\n"), "unified").off.map((o) => o.about)).toEqual(["on line 1 of CL 101"]);
  });
});
