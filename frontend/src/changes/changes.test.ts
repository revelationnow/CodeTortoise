import { describe, expect, it } from "vitest";
import type { AnchorKind, ChangedFile, ClRow, Comment } from "../api";
import { anchorMatches } from "../components/Comments";
import { lineAnchor, onLine } from "../lib/anchors";
import { clGroups, commentsAt, elsewhere, firstFile, nextFile, placeOf, tickKey, viewedText } from "./changes";

const UART = "//d/uart.c", LOG = "//d/logger.c";
const cl = (n: number) => ({ cl: n }) as ClRow;
const cls = [101, 102, 103, 104, 105].map(cl);                     // 102 changed no file
const file = (depot: string, ...nums: number[]) => ({ depot, cls: nums }) as ChangedFile;
const files = [file(LOG, 103, 104, 105), file(UART, 101)];

let id = 0;
const comment = (anchor_kind: AnchorKind, anchor: Record<string, unknown>, parent_id: number | null = null) =>
  ({ id: ++id, parent_id, anchor_kind, anchor }) as Comment;

describe("the changelists and their files", () => {
  const groups = clGroups(cls, files);

  it("follows the CLs' order, repeats a file under each CL and keeps a CL with no files", () => {
    expect(groups.map((g) => [g.cl.cl, g.files.map((f) => f.file.depot)])).toEqual(
      [[101, [UART]], [102, []], [103, [LOG]], [104, [LOG]], [105, [LOG]]]);
    expect(groups[3].files[0]).toEqual({ file: files[0], at: { depot: LOG, cl: 104 }, add: null, rem: null });
  });

  it("gives each CL its own line counts", () => {
    const counted = { ...files[0], per_cl: [{ cl: 103, add: 2, rem: 0 }, { cl: 104, add: 5, rem: 1 }] };
    const g = clGroups(cls, [counted]);
    expect(g[3].files[0]).toMatchObject({ add: 5, rem: 1 });
    expect(g[2].files[0]).toMatchObject({ add: 2, rem: 0 });
    expect(g[4].files[0]).toMatchObject({ add: null, rem: null });
  });

  it("goes through the files in order, over CLs with none, and stops after the last", () => {
    expect(firstFile(groups)).toEqual({ depot: UART, cl: 101 });
    expect(nextFile(groups, { depot: UART, cl: 101 })).toEqual({ depot: LOG, cl: 103 });
    expect(nextFile(groups, { depot: LOG, cl: 103 })).toEqual({ depot: LOG, cl: 104 });
    expect(nextFile(groups, { depot: LOG, cl: 105 })).toBeNull();
    expect(nextFile(groups, { depot: LOG, cl: 999 })).toBeNull();
    expect(firstFile(clGroups(cls, []))).toBeNull();
  });

  it("counts the file diffs viewed, ignoring ticks on files no longer there", () => {
    const many = clGroups(cls, [file("//d/a.c", 101, 102, 103, 104, 105), file("//d/b.c", 101, 102, 103, 104)]);
    const ticks = { stories: [], checks: [], files: [tickKey({ depot: "//d/a.c", cl: 101 }), "101|//d/gone.c"] };
    expect(viewedText(many, ticks)).toBe("1 of 9 file diffs viewed");
    expect(viewedText(clGroups(cls, [files[1]]), null)).toBe("0 of 1 file diff viewed");
    expect(viewedText(clGroups(cls, []), ticks)).toBe("");
  });
});

describe("where a comment shows", () => {
  it("puts a line comment on its CL's diff, or on the first or last CL's for the combined diff", () => {
    expect(placeOf(comment("line", lineAnchor(UART, "new", 18)), files)).toEqual({ depot: UART, cl: 101 });
    expect(placeOf(comment("line", lineAnchor(LOG, "new", 12)), files)).toEqual({ depot: LOG, cl: 105 });
    expect(placeOf(comment("line", lineAnchor(LOG, "old", 12)), files)).toEqual({ depot: LOG, cl: 103 });
    expect(placeOf(comment("line", lineAnchor(LOG, "new", 12, 104)), files)).toEqual({ depot: LOG, cl: 104 });
    expect(placeOf(comment("line", lineAnchor(LOG, "new", 12, 999)), files)).toBeNull();
  });

  it("reads the old {depot, cl, side, line} shape", () => {
    expect(placeOf(comment("line", { depot: LOG, cl: 104, side: "new", line: 3 }), files)).toEqual({ depot: LOG, cl: 104 });
    expect(placeOf(comment("line", { depot: LOG, cl: null, side: "old", line: 3 }), files)).toEqual({ depot: LOG, cl: 103 });
  });

  it("puts a file comment at the file's first CL, and no reply anywhere", () => {
    expect(placeOf(comment("file", { path: LOG }), files)).toEqual({ depot: LOG, cl: 103 });
    expect(placeOf(comment("line", lineAnchor(LOG, "new", 12), 1), files)).toBeNull();
  });

  it("says what each comment no file shows was about", () => {
    const list = [comment("story", { id: "S1" }), comment("check", { key: "k" }), comment("finding", { kind: "x", title: "t" }),
      comment("flow", { id: "F1" }), comment("function", { key: "f" }), comment("chapter", { level: 1 }),
      comment("line", lineAnchor(LOG, "new", 12, 999)), comment("file", { path: "//d/gone.h" }),
      comment("review", {}), comment("line", lineAnchor(UART, "new", 1)), comment("story", { id: "S1" }, 1)];
    expect(elsewhere(list, files).map((e) => [e.root, e.about])).toEqual(
      ["on a story", "on a check", "on a finding", "on a flow", "on a function", "on a layer", "on logger.c:12", "on gone.h"]
        .map((about, i) => [list[i], about]));
  });

  it("puts every root comment in exactly one place", () => {
    const anchors: [AnchorKind, Record<string, unknown>][] = [
      ["story", { id: "S1" }], ["check", { key: "k" }], ["finding", { kind: "x", title: "t" }], ["flow", { id: "F1" }],
      ["function", { key: "f" }], ["chapter", { level: 0 }], ["review", {}],
      ["file", { path: LOG }], ["file", { path: UART }], ["file", { path: "//d/gone.h" }], ["file", { depot: LOG }],
      ...[LOG, UART, "//d/unchanged.h"].flatMap((p) => ["new", "old"].flatMap((side): [AnchorKind, Record<string, unknown>][] =>
        [undefined, null, p === LOG ? 104 : 101, 999].flatMap((n): [AnchorKind, Record<string, unknown>][] => [
          ["line", { path: p, side, line: 4, ...(n === undefined ? {} : { cl: n }) }],
          ["line", { depot: p, side, line: 4, ...(n === undefined ? {} : { cl: n }) }]]))),
      ["line", { path: LOG }],                                                       // no line: no diff draws it
    ];
    const roots = anchors.map(([kind, anchor]) => comment(kind, anchor));
    const all = [...roots, ...roots.map((r) => comment(r.anchor_kind, r.anchor, r.id))];
    const diffs = clGroups(cls, files).flatMap((g) => g.files.map((f) => f.at));
    const off = elsewhere(all, files).map((e) => e.root.id);
    for (const root of roots) {
      const shown = diffs.filter((at) => commentsAt(all, files, at).some((c) => c.id === root.id));
      const places = shown.length + (root.anchor_kind === "review" ? 1 : 0) + off.filter((i) => i === root.id).length;
      expect(places, JSON.stringify([root.anchor_kind, root.anchor])).toBe(1);
    }
  });
});

describe("the comments of one file's diff", () => {
  it("are what today's matching accepts there, with replies, and leaves the comments as they were", () => {
    const combined = comment("line", lineAnchor(LOG, "new", 12)), m1 = comment("line", { depot: LOG, cl: null, side: "new", line: 3 });
    const own = comment("line", lineAnchor(LOG, "new", 7, 105)), other = comment("line", lineAnchor(LOG, "old", 2));
    const reply = comment("line", combined.anchor, combined.id), whole = comment("file", { path: LOG });
    const list = [combined, m1, own, other, reply, whole, comment("review", {})];
    const before = structuredClone(list);

    const at105 = commentsAt(list, files, { depot: LOG, cl: 105 });
    expect(at105.map((c) => c.id)).toEqual([combined.id, m1.id, own.id, reply.id]);
    expect(onLine(at105[0], LOG, "new", 12, 105)).toBe(true);
    expect(onLine(at105[1], LOG, "new", 3, 105)).toBe(true);
    expect(at105[2]).toBe(own);
    expect(list).toEqual(before);

    const at103 = commentsAt(list, files, { depot: LOG, cl: 103 });
    expect(at103.map((c) => c.id)).toEqual([other.id, whole.id]);
    expect(onLine(at103[0], LOG, "old", 2, 103)).toBe(true);
    expect(anchorMatches(at103[1], "file", { path: LOG })).toBe(true);
  });
});
