import { describe, expect, it } from "vitest";
import type { AnchorKind, ChangedFile, ClRow, Comment } from "../api";
import { anchorMatches } from "../components/Comments";
import { lineAnchor, onLine } from "../lib/anchors";
import { lineDiff } from "../board/codeRows";
import { actionOf, clDiff, clGroups, commentsAt, elsewhere, firstFile, namedFile, nextFile, offDiff, placeOf, sharedFolder, talk, talkAt, talkText, threadRows,
  tickKey, viewedText } from "./changes";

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

  it("names files from the folder they share", () => {
    expect(sharedFolder([file("//d/fw/a/x.c", 1), file("//d/fw/ab/y.c", 1)])).toBe("//d/fw/");
    expect(sharedFolder([file("//d/fw/a/x.c", 1)])).toBe("//d/fw/a/");
    expect(sharedFolder([file("//d/x.c", 1), file("//e/x.c", 1)])).toBe("");
    expect(sharedFolder([])).toBe("");
  });

  it("says what one CL did to a file several CLs touch", () => {
    const added = { ...file(LOG, 103, 104), action: "add" }, gone = { ...file(LOG, 103, 104), action: "delete" };
    expect(actionOf(added, { cl: 103, before: "", after: "a\n" })).toBe("add");
    expect(actionOf(added, { cl: 104, before: "a\n", after: "b\n" })).toBe("edit");
    expect(actionOf(gone, { cl: 104, before: "a\n", after: "" })).toBe("delete");
    expect(actionOf({ ...file(UART, 101), action: "move/add" }, { cl: 101, before: "", after: "a\n" })).toBe("move/add");
  });

  const drawn = (before: string, after: string) => clDiff(before, after).lines.map((l) => `${l.t}${l.n ?? l.o}${l.text}`);

  it("explains a diff with no differing line", () => {
    const endings = "Only line endings or the final newline changed.";
    expect(clDiff("a\r\nb\r\n", "a\nb\n")).toMatchObject({ note: endings, lines: [{ t: "=", n: 1 }, { t: "=", n: 2 }] });
    expect(clDiff("a\nb", "a\nb\n").note).toBe(endings);
    expect(clDiff("a\n", "a\n").note).toBe("This changelist left the file's text as it was.");
    expect(clDiff("", "")).toEqual({ lines: [], note: "No text to show: the file is empty or binary, or its content couldn't be read." });
    expect(clDiff("", "\n")).toMatchObject({ note: null, lines: [{ t: "+", text: "" }] });       // a blank line came
  });

  it("draws the lines the counts count when the endings change too, by the stored text's numbers", () => {
    const too = "Line endings changed too.";
    expect(drawn("a\r\nb\r\nc\r\n", "a\nB\nc\n")).toEqual(["=1a", "-2b", "+2B", "=3c"]);
    expect(clDiff("a\r\nb\r\nc\r\n", "a\nB\nc\n").note).toBe(too);
    expect(drawn("a\nb\nc", "A\nb\nc\n")).toEqual(["-1a", "+1A", "=2b", "=3c"]);
    expect(clDiff("a\nb\nc", "A\nb\nc\n").note).toBe(too);
    expect(clDiff("a\r\nb\r\n", "A\r\nb\r\n").note).toBeNull();
    expect(clDiff("", "a\r\n").note).toBeNull();
    expect(drawn("x\ry\nb\n", "x\ry\nB\n")).toEqual(["=1x\ry", "-2b", "+2B"]);             // a lone return ends no line here
  });

  it("counts the file diffs viewed, ignoring ticks on files no longer there", () => {
    const many = clGroups(cls, [file("//d/a.c", 101, 102, 103, 104, 105), file("//d/b.c", 101, 102, 103, 104)]);
    const ticks = { stories: [], checks: [], files: [tickKey({ depot: "//d/a.c", cl: 101 }), "101|//d/gone.c"] };
    expect(viewedText(many, ticks)).toBe("1 of 9 file diffs viewed");
    expect(viewedText(clGroups(cls, [files[1]]), null)).toBe("0 of 1 file diff viewed");
    expect(viewedText(clGroups(cls, []), ticks)).toBe("");
  });
});

describe("the file an address names", () => {
  const at = (path: string, q: string) => namedFile(clGroups(cls, files), path, new URLSearchParams(q));

  it("is the page's own file in its CL, and none it doesn't list", () => {
    expect(at("/", `file=${LOG}&cl=104`)).toEqual({ depot: LOG, cl: 104 });
    expect(at("/", `file=${LOG}&cl=101`)).toBeNull();
    expect(at("/", "")).toBeNull();
  });

  it("is an old address's file, in the CL it gives, else the last that changed it", () => {
    expect(at("/s/S1", `open=file:${LOG}:12`)).toEqual({ depot: LOG, cl: 105 });
    expect(at("/", `open=file:${LOG}&cl=103`)).toEqual({ depot: LOG, cl: 103 });
    expect(at("/", `open=file:${LOG}:3&cl=all`)).toEqual({ depot: LOG, cl: 105 });
    expect(at("/", `open=file:${LOG}&cl=101`)).toEqual({ depot: LOG, cl: 105 });
    expect(at("/cl/104", `open=file:${LOG}`)).toEqual({ depot: LOG, cl: 104 });       // as a CL's page opened it
    expect(at("/cl/104", `open=file:${LOG}&cl=all`)).toEqual({ depot: LOG, cl: 105 });
    expect(at("/", `file=${LOG}`)).toEqual({ depot: LOG, cl: 105 });                  // an address from before the workspace
    for (const q of ["open=file://d/gone.c", "open=N12", "open=finding:F1", "open=file:"]) expect(at("/", q), q).toBeNull();
  });
});

describe("how many comments there are", () => {
  it("counts each file's threads on the CL they show on, and those still open", () => {
    const done = { ...comment("line", lineAnchor(LOG, "new", 3)), resolved: true }, open = comment("file", { path: LOG, cl: 105 });
    const list = [done, open, comment("line", open.anchor, open.id), comment("line", lineAnchor(LOG, "old", 3, 104)), comment("review", {}), comment("story", { id: "S1" })];
    expect(Object.fromEntries(talkAt(list, files))).toEqual({ [`105|${LOG}`]: { n: 2, open: 1 }, [`104|${LOG}`]: { n: 1, open: 1 } });
    expect(talk(list)).toEqual({ n: 5, open: 4 });
    expect(talk([...list, comment("hidden", {})])).toEqual({ n: 6, open: 4 });            // a closed one is nobody's to answer
  });

  it("says the open ones only when some are resolved", () => {
    expect([{ n: 2, open: 2 }, { n: 1, open: 1 }, { n: 2, open: 1 }, { n: 1, open: 0 }].map(talkText))
      .toEqual(["2 comments", "1 comment", "2 comments, 1 open", "1 comment, 0 open"]);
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

  it("puts a file comment at the CL it names when that CL touches the file, else at the first", () => {
    expect(placeOf(comment("file", { path: LOG, cl: 105 }), files)).toEqual({ depot: LOG, cl: 105 });
    expect(placeOf(comment("file", { path: LOG, cl: 101 }), files)).toEqual({ depot: LOG, cl: 103 });
  });

  it("puts a file comment without a CL at the file's first CL, and no reply anywhere", () => {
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

  it("says what a comment made on the guided read was about, with its words", () => {
    const list = [comment("batch", { key: "k", title: "Long writes", text: "" }), comment("batch", { key: "k", title: "Long writes", text: "Is `x`\u202e right?" }),
      { ...comment("scene", { key: "k", act: "now", step: 1, text: "It is refused." }), gone: true },
      { ...comment("scene", { key: "k", act: "now", step: 1, text: "It is refused." }), gone: false }];
    expect(elsewhere(list, files).map((e) => e.about)).toEqual(["on the batch “Long writes”", "on the batch “Long writes”: “Is `x`‹U+202E› right?”",
      "On an earlier drawing: “It is refused.”", "on a step of the drawing: “It is refused.”"]);
  });

  it("puts every root comment in exactly one place", () => {
    const anchors: [AnchorKind, Record<string, unknown>][] = [
      ["story", { id: "S1" }], ["check", { key: "k" }], ["finding", { kind: "x", title: "t" }], ["flow", { id: "F1" }],
      ["function", { key: "f" }], ["chapter", { level: 0 }], ["review", {}],
      ["batch", { key: "k", title: "t", text: "" }], ["scene", { key: "k", act: "now", step: 0, text: "s" }],
      ["file", { path: LOG }], ["file", { path: LOG, cl: 104 }], ["file", { path: LOG, cl: 999 }], ["file", { path: UART }], ["file", { path: "//d/gone.h" }], ["file", { depot: LOG }],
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

describe("line comments the diff has no row for", () => {
  // CL 103 changes line 1, and CL 104 then removes line 3: a comment on the combined diff's old line 3 is placed at 103
  const first = lineDiff("a\nb\nc\nd\n", "A\nb\nc\nd\n");
  const place = (...list: Comment[]) => commentsAt(list, files, { depot: LOG, cl: 103 });

  it("lists one on a line a later CL removed, which is a context line here", () => {
    const removed = comment("line", lineAnchor(LOG, "old", 3)), drawn = comment("line", lineAnchor(LOG, "old", 1));
    const here = place(removed, drawn, comment("line", lineAnchor(LOG, "new", 3, 103)));
    expect(offDiff(here, first, "unified")).toEqual([{ root: here[0], about: "on old line 3" }]);
  });

  it("lists one past the file's end, and every one on a file with no lines", () => {
    const here = place(comment("line", lineAnchor(LOG, "new", 99, 103)), comment("line", lineAnchor(LOG, "new", 2, 103)));
    expect(offDiff(here, first, "unified").map((t) => t.about)).toEqual(["on line 99"]);
    expect(offDiff(here, [], "unified").map((t) => t.about)).toEqual(["on line 99", "on line 2"]);
  });

  it("lists none on a removed line, stacked or beside its replacement", () => {
    const here = place(comment("line", lineAnchor(LOG, "old", 1, 103)));
    expect(offDiff(here, first, "unified")).toEqual([]);
    expect(offDiff(here, first, "split")).toEqual([]);
  });

  it("keeps the rows of threads out of the folds", () => {
    const here = place(comment("line", lineAnchor(LOG, "new", 4, 103)), comment("file", { path: LOG }));
    expect([...threadRows(here, first)].map((i) => first[i].n)).toEqual([4]);
  });
});
