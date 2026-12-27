import { describe, expect, it } from "vitest";
import type { AnchorKind, Comment } from "../api";
import { Drafts, hereKey, type Shelf } from "../lib/drafts";
import type { Mark } from "../reading/types";
import { aboutBatch, aboutHere, batchAnchor, cut, findRow, indexRows, lineOf, placeOf, rowAnchor, rowKey, spoken } from "./anchors";
import { askedOn, countLeft, doneOf, leftOpen, nothingLeft } from "./end";
import type { ChapterView, CodeRow, FileAt, OpenRow, QuestionRow, ReadView } from "./types";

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
const question = (text: string, checks: string[] = [], at = "question-1"): QuestionRow => ({ at, text, checks, about: [], cites: null });
const chapter = (n: number, more: Partial<ChapterView> = {}) => ({
  n, key: `k${n}`, title: `Batch ${n}`, why: { reasons: [], disputes: [], open: [], asked_more: 0 }, groups: [], also: [], questions: [], loose: [],
  changes: [], ...more }) as unknown as ChapterView;
const code = (path: string, ...rows: CodeRow[]) => ({ title: "", sets: [], code: [{ path, label: "", side: "after", cls: [], others: [], rows, folds: [], missing: [] }] }) as never;
const read = (...chapters: ChapterView[]) => ({ chapters, unlisted: [], unjudged: [], stray: [], files, checklist: [] }) as unknown as ReadView;
const mark = (more: Partial<Mark> = {}): Mark => ({ key: "", user: "ana", at: "2026-01-01T00:00:00Z", source_line: "", changed: false, ...more });

describe("where a comment stands on the page", () => {
  const v = read(chapter(1, { questions: [question("Right?")] }), chapter(2, { groups: [code("main.c", row({ new: 31, text: "send();" }))] }));
  const index = indexRows(v);
  it("is its line, in the first batch that shows it", () => {
    expect(placeOf(comment("line", { path: MAIN, side: "new", line: 31, text: "send();" }), v, index)).toEqual({ n: 2 });
    expect(placeOf(comment("line", { path: MAIN, side: "new", line: 31 }), v, index)).toEqual({ n: 2 });
  });
  it("is nowhere when the line isn't shown, or says something else now", () => {
    expect(placeOf(comment("line", { path: MAIN, side: "new", line: 32 }), v, index)).toBeNull();
    expect(placeOf(comment("line", { path: MAIN, side: "new", line: 31, text: "recv();" }), v, index)).toBeNull();
  });
  it("is its batch, while that says what it said", () => {
    expect(placeOf(comment("batch", { key: "k1", title: "t", text: "Right?" }), v, index)).toEqual({ n: 1 });
    expect(placeOf(comment("batch", { key: "gone", title: "t", text: "Right?" }), v, index)).toBeNull();
  });
  it("is nowhere for a comment on a drawing, which the page doesn't show, or on what only Explore shows", () => {
    for (const kind of ["scene", "story", "check", "file", "review"] as const) expect(placeOf(comment(kind, { key: "k1" }), v, index), kind).toBeNull();
  });
  it("is told of one that has none, with the text it was about", () => {
    expect(aboutHere(comment("line", { path: LOG, side: "new", line: 7, text: "  lg->level\u202e = 2;" }))).toBe("on logger.c:7, “lg->level‹U+202E› = 2;”");
    expect(aboutHere(comment("batch", { key: "k", title: "Long writes", text: "Right?" }))).toBe("on the batch “Long writes”: “Right?”");
    expect(aboutHere(comment("scene", { key: "k", act: "now", step: 1, text: "It is refused." }, { gone: true }))).toBe("On an earlier drawing: “It is refused.”");
    expect(aboutHere(comment("scene", { key: "k", act: "now", step: 1, text: "It is refused." }, { gone: false }))).toBe("on a step of the drawing: “It is refused.”");
    expect(aboutHere(comment("review", {}))).toBe("on the whole review");
    for (const kind of ["story", "flow", "chapter", "finding", "function", "check"] as const) expect(aboutHere(comment(kind, {})), kind).toBe("made in Explore");
  });
  it("finds the row a question cites, by the numbers of the version it names", () => {
    const gone = row({ old: 9, mark: "del" }), w = chapter(1, { groups: [code("main.c", row({ old: 9, new: 12 }), gone)] });
    expect(findRow(w, { path: "main.c", side: "after", line: 12 })?.row.new).toBe(12);
    expect(findRow(w, { path: "main.c", side: "before", line: 9 })?.row).toBe(gone);         // the removed line, not one that came to stand there
    expect(findRow(w, { path: "main.c", side: "after", line: 99 })).toBeNull();
    expect(findRow(w, null)).toBeNull();
  });
  it("on a batch keeps the batch's title and the words", () => {
    expect(batchAnchor(chapter(1), "Right?")).toEqual({ key: "k1", title: "Batch 1", text: "Right?" });
    expect(aboutBatch(chapter(1), "Right?")(comment("batch", { key: "k1", title: "older", text: "Right?" }))).toBe(true);
    expect(aboutBatch(chapter(1), "Right?")(comment("batch", { key: "k1", title: "t", text: "" }))).toBe(false);
  });
});

describe("the words of a chapter that comments stand under", () => {
  const why = (asked: string[], asked_in: number[]) => ({ reasons: [{}], disputes: [], asked_more: 0,
    open: [{ text: "Not said: who noticed.", asked: asked.map((text) => ({ text, ai: true })), asked_in }] }) as unknown as ChapterView["why"];
  it("aren't those of a question that is asked in another batch", () => {
    expect([...spoken(chapter(1, { why: why(["Why now?"], []) }))]).toEqual(["Why now?"]);
    expect([...spoken(chapter(2, { why: why([], [1]) }))]).toEqual([]);                  // what was said there is listed at its foot
    expect([...spoken(chapter(2, { why: why([], []) }))]).toEqual(["Why this change exists"]);
  });
});

describe("what is left open", () => {
  const list: OpenRow[] = [
    { n: 1, at: "place-1", kind: "place", verdict: "side_effect", asks: "", text: "It exits.", path: "m.c", line: 3, checks: ["p"] },
    { n: 1, at: "question-1", kind: "question", verdict: null, asks: "", text: "Right?", path: "", line: null, checks: ["q1", "q2"] },
    { n: 1, at: "question-2", kind: "question", verdict: null, asks: "", text: "Enough?", path: "", line: null, checks: [] },
    { n: 2, at: "also-1", kind: "also", verdict: null, asks: "", text: "one", path: "m.c", line: 3, checks: ["a"] },
    { n: 2, at: "untested-1", kind: "other", verdict: null, asks: "", text: "No test calls it.", path: "", line: null, checks: ["t1", "t2"] }];
  const v = { ...read(chapter(1, { questions: [question("Right?", ["q1", "q2"]), question("Enough?", [], "question-2")] }),
    chapter(2)), checklist: list };
  const rows = (marks: Record<string, Mark>, comments: Comment[] = []) => leftOpen(v, marks, comments).rows.map((r) => r.row.at);
  const settled = { q1: mark(), q2: mark(), a: mark() };
  it("isn't nothing while a side effect or a function without a test is, though all questions are settled", () => {
    const asked = comment("batch", { key: "k1", title: "", text: "Enough?" }, { resolved: true });
    expect(nothingLeft(leftOpen(v, settled, [asked]))).toBe(false);
    expect(nothingLeft(leftOpen(v, { ...settled, p: mark(), t1: mark(), t2: mark() }, [asked]))).toBe(true);
  });
  it("is every row with an open check, in the server's order", () => {
    expect(rows({})).toEqual(["place-1", "question-1", "question-2", "also-1", "untested-1"]);
    expect(rows({ q1: mark(), a: mark(), t1: mark(), p: mark({ changed: true }) })).toEqual(["place-1", "question-1", "question-2", "untested-1"]);
  });
  it("holds a question without checks settled once all that was asked on it is resolved", () => {
    const on = (resolved: boolean) => comment("batch", { key: "k1", title: "", text: "Enough?" }, { resolved });
    const line = comment("line", { path: MAIN, question: "Enough?", batch: "k1" }, { resolved: true });
    expect(rows(settled, [on(false), line])).toContain("question-2");
    expect(rows(settled, [on(true), line])).not.toContain("question-2");
  });
  it("doesn't take a line's comment for one on the same question of another batch", () => {
    const line = comment("line", { path: MAIN, question: "Enough?", batch: "k2" }, { resolved: true });
    expect([askedOn(v.chapters[0], "Enough?", [line]).length, askedOn(v.chapters[1], "Enough?", [line]).length]).toEqual([0, 1]);
    expect(rows(settled, [line])).toContain("question-2");
  });
  it("counts what is done of rows alike", () => {
    expect(doneOf({ checks: ["a", "b", "c"] }, { a: mark(), b: mark({ changed: true }) })).toBe(1);
  });
  it("has a finding nobody judged, until its check or, without one, Explore settles it", () => {
    const f = { finding: "F1", text: "It fans out.", path: "a.h", line: null, state: "open" as "open" | "ack" };
    const w = { ...v, unjudged: [{ ...f, at: "unjudged-1", checks: [] }, { ...f, finding: "F2", at: "unjudged-2", checks: ["u"] }], checklist: [1, 2].map((i) => (
      { n: 0, at: `unjudged-${i}`, kind: "unjudged", verdict: null, asks: "", text: f.text, path: f.path, line: null, checks: i > 1 ? ["u"] : [] }) as OpenRow) };
    const ats = (marks: Record<string, Mark>) => leftOpen(w, marks, []).rows.map((r) => r.row.at);
    expect(ats({})).toEqual(["unjudged-1", "unjudged-2"]);
    expect(ats({ u: mark() })).toEqual(["unjudged-1"]);
    w.unjudged = w.unjudged.map((x) => ({ ...x, state: "ack" }));
    expect(ats({})).toEqual(["unjudged-2"]);
  });
  it("has what was asked about a question or a place at its row, while that is open, and not again under the comments", () => {
    const asked = comment("batch", { key: "k1", title: "", text: "Right?" }), done = comment("batch", asked.anchor, { resolved: true });
    const l = leftOpen(v, {}, [asked, done]);
    expect(l.rows.find((r) => r.row.at === "question-1")!.asked).toEqual([asked]);
    expect([l.comments, countLeft(l)]).toEqual([[], 5]);
    const after = leftOpen(v, { q1: mark(), q2: mark() }, [asked]);              // settled, but nobody answered
    expect(after.comments).toEqual([{ root: asked, n: 1 }]);
  });
  it("is every comment nobody resolved, with the batch it is in", () => {
    const open = comment("batch", { key: "k2", title: "", text: "" }), lost = comment("batch", { key: "gone", title: "", text: "" });
    const all = [open, lost, comment("review", {}, { resolved: true }), comment("batch", open.anchor, { parent_id: open.id })];
    expect(leftOpen(v, {}, all).comments.map((c) => [c.n, c.root.id])).toEqual([[2, open.id], [null, lost.id]]);
    expect(nothingLeft(leftOpen(read(), {}, []))).toBe(true);
    expect(nothingLeft(leftOpen(read(), {}, all))).toBe(false);
  });
});

describe("drafts", () => {
  const shelf = () => { const m = new Map<string, string>(); return { m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, t: string) => void m.set(k, t), removeItem: (k: string) => void m.delete(k) } satisfies Shelf & { m: Map<string, string> }; };
  const at = { path: LOG, side: "new", line: 7 };
  it("come back with their boxes after a reload, to the person who wrote them", () => {
    const s = shelf(), d = new Drafts("1.ana", s), box = d.open("line", at, "");
    d.write(box.key, "Why two?");
    d.write("reply:4", "Because");
    const again = new Drafts("1.ana", s);
    expect(again.boxes().map((b) => [b.kind, b.anchor])).toEqual([["line", at]]);
    expect([again.text(box.key), again.text("reply:4")]).toEqual(["Why two?", "Because"]);
    expect(new Drafts("1.bob", s).boxes()).toEqual([]);
    expect(new Drafts("2.ana", s).boxes()).toEqual([]);
  });
  it("are one box for one place, whatever the order of its fields, whose words stay when it is opened again", () => {
    const d = new Drafts("1.ana", shelf()), box = d.open("line", at, "Right?");
    expect(d.open("line", { line: 7, side: "new", path: LOG }, "Right?\n\nProblem: ").key).toBe(box.key);
    expect(d.text(box.key)).toBe("Right?\n\nProblem: ");   // nothing was written yet
    d.write(box.key, "Mine");
    d.open("line", at, "Right?");
    expect([d.boxes().length, d.text(box.key)]).toEqual([1, "Mine"]);
  });
  it("go when they are sent or given up, and a box nobody wrote in goes with the page", () => {
    const s = shelf(), d = new Drafts("1.ana", s), a = d.open("line", at, ""), b = d.open("batch", { key: "k" }, "Right?");
    d.write(a.key, "Mine");
    d.tidy();
    expect(d.boxes().map((x) => x.key)).toEqual([a.key]);
    d.drop(a.key);
    expect([d.boxes(), d.text(a.key), d.text(b.key), s.m.size]).toEqual([[], undefined, undefined, 0]);
  });
  it("whose place is gone stay in their box when they are cleared, until the page opens anew", () => {
    const d = new Drafts("1.ana", shelf()), box = d.open("line", at, ""), none = () => null, left = d.open("batch", { key: "k" }, "Right?");
    d.write(box.key, "Mine");
    d.write(box.key, "");
    expect(d.unplaced(none).map((b) => b.key)).toEqual([box.key]);         // the other was only opened: nothing of the reader's is in it
    d.write(box.key, "Better");
    expect(d.text(box.key)).toBe("Better");
    d.write(box.key, "");
    d.tidy();
    expect([d.unplaced(none), d.text(left.key)]).toEqual([[], undefined]);
  });
  it("written on the Changes page come back at their lines after a reload", () => {
    const s = shelf(), d = new Drafts("1.ana", s);
    d.write(hereKey("line", at), "Why two?");
    d.write(hereKey("file", { path: LOG, cl: 105 }), "Whole file");
    const again = new Drafts("1.ana", s);
    expect(again.here("line")).toEqual([at]);
    expect(again.text(hereKey("line", { line: 7, side: "new", path: LOG }))).toBe("Why two?");
    again.write(hereKey("line", at), "");
    expect(again.here("line")).toEqual([]);
  });
  it("work without a storage, or with one that holds nonsense", () => {
    const broken: Shelf = { getItem: () => { throw new Error("no"); }, setItem: () => { throw new Error("full"); }, removeItem: () => { throw new Error("no"); } };
    const d = new Drafts("1.ana", broken), box = d.open("line", at, "");
    d.write(box.key, "Mine");
    expect(d.text(box.key)).toBe("Mine");
    for (const bad of ["{", "[]", "null", '{"boxes":[{"kind":"evil"}],"texts":{"a":1}}'])
      expect(new Drafts("1.ana", { ...shelf(), getItem: () => bad }).boxes()).toEqual([]);
  });
  it("stand in the first place on the page that holds them, or the one they were opened in while it is there", () => {
    const d = new Drafts("1.ana", shelf()), box = d.open("line", at, "");
    d.write(box.key, "Mine");
    const place = () => "p", keys = (boxes: { key: string }[]) => boxes.map((b) => b.key);
    expect(keys(d.unplaced(place))).toEqual([box.key]);
    const one = d.hold(["p"]), two = d.hold(["q", "p"]);
    expect([keys(d.boxesIn(one.id, place)), keys(d.boxesIn(two.id, place)), keys(d.unplaced(place))]).toEqual([[box.key], [], []]);
    d.open("line", at, "", two.id);
    expect([keys(d.boxesIn(one.id, place)), keys(d.boxesIn(two.id, place))]).toEqual([[], [box.key]]);
    two.release();
    expect(keys(d.boxesIn(one.id, place))).toEqual([box.key]);
    one.release();
    expect(keys(d.unplaced(place))).toEqual([box.key]);
  });
});
