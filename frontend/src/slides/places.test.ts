import { describe, expect, it } from "vitest";
import type { Comment } from "../api";
import { commentOf, isOpen, mayShow, openIn, spotOf, thingOf, unsentIn, notSent, wishesOn, wishKey } from "./places";
import type { Slide, SlidesView, TopicView } from "./types";

const topic = (name: string, title: string): TopicView => ({ name, title, what: "", hit: "", quotes: [], inferred: false, lines: [], tag: "" });
const slide = (n: number, issue: TopicView | null, solution: TopicView | null) => ({ n, key: `slide-${n}`, short: `S${n}`, issue, solution }) as Slide;
const view = { stray: [], batches: [slide(1, topic("The issue", "Lost"), topic("The solution", "Kept")), slide(2, null, null)],
  files: { "src/a.c": { depot: "//d/src/a.c", cls: [], maps: {}, functions: [] } } } as unknown as SlidesView;
const index = new Map([["src/a.c|new|3", { text: "x = 1;", n: 1 }], ["src/a.c|old|3", { text: "x = 0;", n: 1 }], ["src/a.c|new|9", { text: "", n: 2 }], ["src/a.c|new|11", { text: "", n: null }]]);
const at = (kind: string, anchor: Record<string, unknown>, own?: boolean) => { const s = spotOf(kind, anchor, view, index, own); return s && [s.batch, s.topic]; };
const line = (n: number, side = "new", text?: string) => ({ path: "//d/src/a.c", side, line: n, ...(text === undefined ? {} : { text }) });

describe("where a comment stands", () => {
  it("with the other changes when it is on one that no batch has", () => {
    const v = { ...view, stray: [{ path: "src/a.c", also: [], hunks: [] }] };
    expect(spotOf("line", line(11), v, new Map([["src/a.c|new|11", { text: "", n: 0 }]]))).toEqual({ batch: 0, topic: 0 });
  });
  it("a line of the code before with the issue, any other with the solution", () => {
    expect([at("line", line(3)), at("line", line(3, "old")), at("line", line(9))]).toEqual([[1, 1], [1, 0], [2, 0]]);
  });
  it("nowhere when its line is gone, says something else, or is in no batch", () => {
    expect([at("line", line(4)), at("line", line(3, "new", "x = 7;")), at("line", line(11))]).toEqual([null, null, null]);
  });
  it("on the topic that it names, whatever that says by now, else on the batch's last, where a draft has none", () => {
    const on = (key: string, text: string) => ({ key, title: "t", text });
    expect(at("batch", on("slide-1", "The issue: Lost"))).toEqual([1, 0]);
    expect(at("batch", on("slide-1", "The issue: Gone"))).toEqual([1, 0]);
    expect(at("batch", on("slide-1", "Why: Gone"))).toEqual([1, 1]);
    expect(at("batch", on("slide-1", "Why: Gone"), true)).toBeNull();
    expect(at("batch", on("slide-9", "The issue: Lost"))).toBeNull();
  });
  it("nowhere when it is on the review, a file, or a thing of Explore's", () => {
    for (const kind of ["review", "file", "finding", "scene"]) expect(at(kind, { key: "slide-1" })).toBeNull();
  });
  it("is named by its line or its topic", () => {
    expect(thingOf({ anchor_kind: "line", anchor: line(3, "old") } as unknown as Comment, view)).toBe("a.c, old line 3");
    expect(thingOf({ anchor_kind: "batch", anchor: { text: "The issue: Lost" } } as unknown as Comment, view)).toBe("The issue");
  });
});

it("leads the creator to the point whose animation shows a line that no other does, and to the batch's for one that only that shows", () => {
  const scene = (path: string) => ({ scene: { code: [{ path, old: null, new: [4, 4] }] }, rows: [{ excerpt: 0, old: null, new: 4, text: "x" }] });
  const point = (key: string, own: unknown) => ({ key, title: key, kind: "check", scene: own });
  const s = { n: 1, key: "slide-1", files: [{ path: "a.c" }], scene: scene("of/batch.c"), points: [point("p1", scene("of/one.c")), point("p2", scene("of/two.c")), point("p3", null)], more: null } as unknown as Slide;
  const v = { role: "creator", stray: [], batches: [s], files: Object.fromEntries(["a.c", "of/one.c", "of/two.c", "of/batch.c"].map((p) => [p, { depot: `//d/${p}`, cls: [], maps: {}, functions: [] }])) } as unknown as SlidesView;
  const to = (path: string) => spotOf("line", { path: `//d/${path}`, side: "new", line: 4 }, v, new Map([[`${path}|new|4`, { text: "x", n: 1 }]]))?.topic;
  expect(["a.c", "of/one.c", "of/two.c", "of/batch.c"].map(to)).toEqual([0, 0, 1, 2]);
});

it("shows a reviewer comments on what a review tells everybody, and the creator those on findings too", () => {
  const one = (anchor_kind: string) => ({ anchor_kind }) as Comment, kinds = ["line", "file", "review", "batch", "scene", "finding", "check", "story", "flow", "chapter", "function", "hidden", "of a later version"];
  expect(kinds.filter((k) => mayShow(one(k), "reviewer"))).toEqual(["line", "file", "review", "batch", "scene", "hidden"]);
  expect(kinds.filter((k) => mayShow(one(k), "creator"))).toEqual(kinds);
});

it("counts what is open and unsent in a batch, and what no batch shows", () => {
  const root = {} as Comment, one = { batch: 1, topic: 0 }, draft = (text: string, at: typeof one | null) => ({ key: "k", kind: "line", anchor: {}, text, at });
  const p = { deleted: [], roots: [{ root, open: true, at: one }, { root, open: false, at: one }, { root, open: true, at: null }], drafts: [draft("a", null), draft("", one), draft("b", { batch: 2, topic: 1 }), draft("c", null)] };
  expect([openIn(p, 1), openIn(p, null), openIn(p, 2), ...[unsentIn(p, 1), unsentIn(p, null), unsentIn(p, 2), unsentIn(p, 2, 0), unsentIn(p, 2, 1)].map((d) => d.length)]).toEqual([1, 1, 0, 0, 2, 1, 0, 1]);
});

it("says what isn't sent by what it is", () => {
  expect(notSent([{ noun: "reason" }])).toBe("1 reason not sent");
  expect(notSent([{}, {}, { noun: "sentence" }])).toBe("1 sentence, 2 comments not sent");
  expect(notSent([{ noun: "wish" }])).toBe("1 wish not sent");
  expect(notSent([{ noun: "wish" }, { noun: "wish" }])).toBe("2 wishes not sent");
  expect(notSent([])).toBe("");
});

it("takes a question that the AI answered for done, until a person goes on", () => {
  const c = (author: string, body: string, more: object = {}) => ({ author, body, resolved: false, ai_meta: null, ...more }) as Comment, asks = c("ana", "@tortoise why?");
  const told = c("tortoise", "Since.", { ai_meta: { pending: false } });
  expect([isOpen(asks, [told]), isOpen(c("ana", "Why?"), [told]), isOpen(asks, []), isOpen(asks, [told, c("ana", "No.")])]).toEqual([false, true, true, true]);
  expect([{ pending: true }, { pending: false, error: "over the budget" }].map((ai_meta) => isOpen(asks, [c("tortoise", "…", { ai_meta })]))).toEqual([true, true]);
  expect(isOpen(c("ana", "Why?", { resolved: true }), [])).toBe(false);
  expect(isOpen(c("ana", "Why?", { anchor_kind: "hidden" }), [])).toBe(false);           // closed for whoever gets it so
});

it("reads the comment an address names", () => {
  expect(["comment-12", "line-comment-3", "solution", undefined].map(commentOf)).toEqual([12, 3, null, null]);
});

describe("where a comment stands for the creator", () => {
  const point = (key: string) => ({ key, title: "Lost", kind: "check", state: "open", checks: [], lines: [] });
  const own = { ...view, role: "creator", batches: [{ ...view.batches[0], points: [point("point-a"), point("point-b")], more: null }, view.batches[1]] } as unknown as SlidesView;
  it("puts one on a point at that point, for the creator alone", () => {
    expect(spotOf("point", { key: "point-b" }, own, new Map())).toEqual({ batch: 1, topic: 1 });
    expect(spotOf("point", { key: "point-gone" }, own, new Map())).toBeNull();
    expect(spotOf("point", { key: "point-b" }, view, new Map())).toBeNull();
    expect(mayShow({ anchor_kind: "point" } as Comment, "creator")).toBe(true);
    expect(mayShow({ anchor_kind: "point" } as Comment, "reviewer")).toBe(false);
  });
  it("sends one on a topic to the reviewers' side, and doesn't count it on this one", () => {
    const at = spotOf("batch", { key: "slide-1", text: "The solution: Kept" }, own, new Map());
    expect(at).toEqual({ batch: 1, topic: 1, side: "reviewers" });
    expect(openIn({ deleted: [], roots: [{ root: {} as Comment, at, open: true }], drafts: [] }, 1)).toBe(0);
  });
});

it("tells of a wish for an animation where that stands, and of one for a point only on its creator's side", () => {
  const written = ["", "p2", "gone"].map((point) => ({ key: wishKey({ slide: "slide-1", point }), text: `for ${point}` }));
  const creators = { ...view, role: "creator", batches: [{ ...view.batches[0], points: [{ key: "p1", title: "One" }, { key: "p2", title: "Two" }] }, view.batches[1]] } as unknown as SlidesView;
  expect(wishesOn({ ...view, role: "reviewer" }, written).map((d) => [d.text, d.at])).toEqual([["for ", { batch: 1, topic: 1 }]]);
  expect(wishesOn(creators, written).map((d) => [d.text, d.at])).toEqual([["for ", { batch: 1, topic: 1, side: "reviewers" }], ["for p2", { batch: 1, topic: 1 }]]);
});
