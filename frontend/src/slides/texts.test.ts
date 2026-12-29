import { describe, expect, it } from "vitest";
import { offerOf } from "../guided/state";
import { READING } from "./order";
import { spotOf, textWishKey, wishesOn } from "./places";
import { changedTexts, textReady, textRowAt, textSays, withText } from "./texts";
import type { Scenes, Slide, SlidesView, TextRow, TopicView } from "./types";

const row = (more: Partial<TextRow> = {}): TextRow => ({ slide: "s", batch: "B1", topic: "issue", tag: "t", undo: false, step: "", writing: false, ready: "", asked: "", why: "", short: "", gone: "", ...more });
const how = (more: Partial<Scenes> = {}): Scenes => ({ on: true, left: 20, needs: 4, of: 20, scenes: [], writes: true, writing_needs: 2, texts: [], ...more });
const at = { how: how(), tag: "t", there: "t", shared: true };
const all = (r: TextRow | undefined, more: object = {}) => textSays({ ...at, row: r, ...more });
const says = (r: TextRow | undefined, more: object = {}) => { const s = all(r, more); return [s.text, s.first.join(), s.menu.join()]; };

describe("what the creator reads of a text, and can do", () => {
  it("has nothing to say of one that nobody touched, and lets them ask for another", () => {
    expect(says(row())).toEqual(["", "", "again"]);
    expect(says(row({ undo: true }))).toEqual(["", "", "again,undo"]);
    expect(says(row(), { how: null })).toEqual(["", "", ""]);
    expect(says(undefined, { tag: "", there: "" })).toEqual(["", "", ""]);            // no model wrote it
  });
  it("offers nothing while it is written, and gives a sign of life", () => {
    expect(says(row({ writing: true, undo: true }))).toEqual(["Writing it again. You can go on meanwhile.", "", ""]);
    expect(all(row({ writing: true })).lives).toBe(true);
  });
  it("tells of a new text that reviewers have the old one until it is shown", () => {
    expect(says(row({ ready: "n" }))).toEqual(["A new text is ready. Reviewers keep this one until you press Show it.", "show", "again"]);
    expect(says(row({ ready: "n", undo: true }), { shared: false })).toEqual(["A new text is ready.", "show", "again,undo"]);
    expect(all(row({ ready: "n" })).waits).toBe(true);
  });
  it("has no Show it of its own while a new explanation is offered with one", () => {
    expect(says(row({ ready: "n" }), { there: null })).toEqual(["A new text is ready. It is in the new explanation.", "", "again"]);
  });
  it("says why nothing came, and that this text stays", () => {
    const s = all(row({ why: "The new text was not right when it was checked.", short: "The new text was wrong" }));
    expect([s.text, s.full]).toEqual(["The new text was wrong, so this text stays.", "The new text was not right when it was checked. This text stays."]);
    const untrue = "The code shown says otherwise, so this text stays.";
    expect(all(row({ why: untrue, short: "The code shown says otherwise" }))).toMatchObject({ text: untrue, full: untrue, menu: ["again"] });
  });
  it("tells that a rewrite went, and why", () => {
    const gone = "The code was changed, so your rewritten text is gone.";
    expect(says(row({ gone }))).toEqual([gone, "", "again"]);
  });
  it("says that the calls are used, and leaves Undo", () => {
    const s = all(row({ undo: true }), { how: how({ left: 1 }) });
    expect([s.off, s.menu]).toEqual(["This review has used its AI calls for changing animations and texts.", ["again", "undo"]]);
    expect(says(row({ undo: true }), { how: how({ writes: false }) })).toEqual(["", "", "undo"]);
  });
  it("goes by the text on the screen", () => {
    expect(says(row({ tag: "n" }), { there: "n" })).toEqual(["This text has changed.", "update", ""]);
    expect(says(row({ tag: "n", ready: "m" }), { there: "t" })).toEqual(["This text has changed.", "", ""]);        // the page hasn't got it yet
    expect(says(row({ tag: "n" }), { there: null })).toEqual(["This is the text from before. The present one is in the new explanation.", "", ""]);
    expect(says(undefined, { there: null })[0]).toBe("This is the text from before. There is a new explanation.");
  });
});

const topic = (name: string, title: string): TopicView => ({ name, title, what: "", hit: "", quotes: [], inferred: false, lines: [], tag: title });
const slide = (n: number, issue: string, solution: string) => ({ n, key: `slide-${n}`, short: `S${n}`, issue: topic("The issue", issue), solution: topic("The solution", solution), scene: null, files: [], reached: [], points: null, reviewed_by: [] }) as unknown as Slide;
const view = (...batches: Slide[]) => ({ role: "reviewer", headline: "", batches, stray: [], files: {}, notes: [] }) as unknown as SlidesView;
const was = view(slide(1, "Lost", "Kept"), slide(2, "Slow", "Fast")), now = view(slide(1, "Lost", "Kept longer"), slide(2, "Slow", "Fast"));

describe("a text among the slides", () => {
  it("is offered as an update that takes nobody from their slide", () => {
    expect(offerOf(was, now)).toBe("texts");
    expect(offerOf(was, view(slide(1, "Lost", "Kept longer"), { ...slide(2, "Slow", "Fast"), key: "slide-9" }))).toBe("read");
    expect(changedTexts(was, now)).toEqual([{ slide: "slide-1", topic: "solution" }]);
  });
  it("is put in place alone", () => {
    const both = view(slide(1, "Lost at last", "Kept longer"), slide(2, "Slow", "Fast"));
    expect(withText(was, both, { slide: "slide-1", topic: "solution" })).toEqual(now);
    expect(withText(was, view(slide(3, "x", "y")), { slide: "slide-1", topic: "issue" })).toBe(was);
  });
  it("is found by its slide, and in a new explanation by what it says", () => {
    const rows = how({ texts: [row({ slide: "slide-1" }), row({ slide: "slide-1", topic: "solution" }), row({ slide: "new", topic: "solution", tag: "Fast" })] });
    expect(textRowAt(rows, { slide: "slide-1", topic: "solution" }, "x")).toBe(rows.texts[1]);
    expect(textRowAt(rows, { slide: "slide-2", topic: "solution" }, "Fast")).toBe(rows.texts[2]);
    expect(textRowAt(rows, { slide: "slide-2", topic: "issue" }, "Fast")).toBeUndefined();
  });
  it("that is ready elsewhere is told with its batch", () => {
    const rows = how({ texts: [row({ slide: "slide-2", ready: "n", topic: "solution" })] });
    expect(textReady(rows, was, null)).toEqual({ text: "Your new text for S2 is ready.", batch: 2, topic: "solution" });
    expect(textReady(rows, was, { slide: "slide-2", topic: "issue" })?.batch).toBe(2);
    expect(textReady(rows, was, { slide: "slide-2", topic: "solution" })).toBeNull();
  });
  it("keeps what was said of it, and is unread when it is another", () => {
    const on = { key: "slide-1", title: "", text: "The issue: Lost" }, other = view(slide(1, "Gone", "Kept"));
    expect(spotOf("batch", on, other, new Map())).toEqual({ batch: 1, topic: 0 });
    expect(spotOf("batch", on, other, new Map(), true)).toEqual({ batch: 1, topic: 0 });
    const ids = (v: SlidesView) => READING.stopsIn(v.batches[0]).map((x) => x.id);
    expect([ids(was)[0] === ids(now)[0], ids(was)[1] === ids(now)[1]]).toEqual([true, false]);
  });
  it("tells of a wish that wasn't sent, with its topic", () => {
    const written = [{ key: textWishKey({ slide: "slide-2", topic: "solution" }), text: "Shorter." }];
    expect(wishesOn({ ...was, role: "creator" }, written)).toMatchObject([{ noun: "wish", at: { batch: 2, topic: 1, side: "reviewers" }, anchor: { text: "The solution" } }]);
    expect(wishesOn(was, written)[0].at).toEqual({ batch: 2, topic: 1 });
  });
});
