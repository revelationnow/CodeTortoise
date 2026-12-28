import { describe, expect, it } from "vitest";
import type { AnchorKind, Comment } from "../api";
import { aboutBatch, aboutHere, batchAnchor, cut, type Index, lineOf, rowAnchor, rowKey, shownLine } from "./anchors";
import type { CodeRow, FileAt } from "./types";

const LOG = "//d/logger.c", UART = "//d/uart.c", MAIN = "//d/main.c";
const row = (more: Partial<CodeRow>): CodeRow => ({ old: null, new: null, text: "x;", mark: "", cl: null, marks: [], ...more });
/** 103 and 105 change logger.c; 105 wrote line 7 anew, and puts two lines above what 103 left as its line 9. */
const files: Record<string, FileAt> = {
  "logger.c": { depot: LOG, cls: [103, 105], maps: { 103: { new: [[1, 1, 6], [9, 11, 3]], old: [[1, 1, 20]] }, 105: { new: [[1, 1, 30]], old: [[1, 1, 6], [8, 7, 9]] } } },
  "uart.c": { depot: UART, cls: [101], maps: {} },
  "main.c": { depot: MAIN, cls: [], maps: {} },
};

describe("a line's comment", () => {
  it("belongs to the changelist that last wrote the line, by the line's number in that one's own diff", () => {
    expect(rowAnchor("logger.c", row({ new: 7, mark: "add", cl: 105, text: "lg->level = 2;" }), files))
      .toEqual({ path: LOG, cl: 105, side: "new", line: 7, text: "lg->level = 2;" });
    expect(rowAnchor("logger.c", row({ new: 12, mark: "other", cl: 103 }), files)).toMatchObject({ cl: 103, side: "new", line: 10 });
    expect(rowAnchor("uart.c", row({ new: 5, mark: "add", cl: 101 }), files)).toMatchObject({ cl: 101, side: "new", line: 5 });
  });
  it("on a removed line belongs to the changelist that removed it, on its old side", () => {
    expect(rowAnchor("logger.c", row({ old: 8, mark: "del", cl: 105 }), files)).toMatchObject({ path: LOG, cl: 105, side: "old", line: 9 });
  });
  it("on unchanged code, or where nobody knows who wrote it, belongs to the file's text", () => {
    expect(rowAnchor("main.c", row({ old: 30, new: 31 }), files)).toEqual({ path: MAIN, side: "new", line: 31, text: "x;" });
    expect(rowAnchor("logger.c", row({ new: 23, mark: "add" }), files)).toEqual({ path: LOG, side: "new", line: 23, text: "x;" });
    expect(rowAnchor("logger.c", row({ old: 4, mark: "del" }), files)).toEqual({ path: LOG, side: "old", line: 4, text: "x;" });
  });
  it("is found at its line again, wherever it was written", () => {
    for (const [path, r] of [["logger.c", row({ new: 7, mark: "add", cl: 105 })], ["logger.c", row({ new: 12, mark: "add", cl: 103 })],
      ["logger.c", row({ old: 8, mark: "del", cl: 105 })], ["uart.c", row({ new: 5, mark: "add", cl: 101 })], ["main.c", row({ new: 31 })]] as [string, CodeRow][])
      expect(lineOf(rowAnchor(path, r, files), files), JSON.stringify(r)).toBe(rowKey(path, r));
    expect(lineOf({ path: LOG, cl: 103, side: "new", line: 5 }, files)).toBe("logger.c|new|5");         // made on the Changes page
    expect(lineOf({ depot: LOG, cl: null, side: "new", line: 5 }, files)).toBe("logger.c|new|5");
  });
  it("is nowhere once a later changelist wrote the line anew, or where the file or the changelist is gone", () => {
    expect(lineOf({ path: LOG, cl: 103, side: "new", line: 7 }, files)).toBeNull();
    expect(lineOf({ path: LOG, cl: 99, side: "new", line: 5 }, files)).toBeNull();
    expect(lineOf({ path: "//d/gone.c", side: "new", line: 5 }, files)).toBeNull();
    expect(lineOf({ path: LOG }, files)).toBeNull();
  });
  it("cuts what it keeps of a very long line to what the server takes, never through a character", () => {
    expect(cut("ab😀", 3)).toBe("ab");
    expect(cut("a\ud83d", 9)).toBe("a\ufffd");             // half a character can't be stored
    expect((rowAnchor("main.c", row({ new: 1, text: "x".repeat(9000) }), files).text as string).length).toBe(4000);
  });
});

let id = 0;
const comment = (anchor_kind: AnchorKind, anchor: Record<string, unknown>, more: Partial<Comment> = {}) =>
  ({ id: ++id, parent_id: null, author: "bob", body: "b", anchor_kind, anchor, resolved: false, ...more }) as Comment;

describe("where a comment stands on the page", () => {
  const index: Index = new Map([["main.c|new|31", { text: "send();", n: 2 }]]);
  it("is its line, if that still says what it said", () => {
    expect(shownLine({ path: MAIN, side: "new", line: 31, text: "send();" }, files, index)).toBe("main.c|new|31");
    expect(shownLine({ path: MAIN, side: "new", line: 31 }, files, index)).toBe("main.c|new|31");
    expect(shownLine({ path: MAIN, side: "new", line: 32 }, files, index)).toBeNull();
    expect(shownLine({ path: MAIN, side: "new", line: 31, text: "recv();" }, files, index)).toBeNull();
  });
  it("is told of one that has none, with the text it was about", () => {
    expect(aboutHere(comment("line", { path: LOG, side: "new", line: 7, text: "  lg->level\u202e = 2;" }))).toBe("on logger.c:7, “lg->level‹U+202E› = 2;”");
    expect(aboutHere(comment("batch", { key: "k", title: "Long writes", text: "Right?" }))).toBe("on the batch “Long writes”: “Right?”");
    expect(aboutHere(comment("scene", { key: "k", act: "now", step: 1, text: "It is refused." }, { gone: true }))).toBe("On an earlier drawing: “It is refused.”");
    expect(aboutHere(comment("scene", { key: "k", act: "now", step: 1, text: "It is refused." }, { gone: false }))).toBe("on a step of the drawing: “It is refused.”");
    expect(aboutHere(comment("review", {}))).toBe("on the whole review");
    for (const kind of ["story", "flow", "chapter", "finding", "function", "check"] as const) expect(aboutHere(comment(kind, {})), kind).toBe("made in Explore");
    expect(aboutHere(comment("hidden", {}))).toBe("On something only the creator sees");
  });
  it("on a batch keeps the batch's title and the words", () => {
    const one = { key: "k1", title: "Batch 1" };
    expect(batchAnchor(one, "Right?")).toEqual({ key: "k1", title: "Batch 1", text: "Right?" });
    expect(aboutBatch(one, "Right?")(comment("batch", { key: "k1", title: "older", text: "Right?" }))).toBe(true);
    expect(aboutBatch(one, "Right?")(comment("batch", { key: "k1", title: "t", text: "" }))).toBe(false);
  });
});
