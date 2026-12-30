import { describe, expect, it } from "vitest";
import { Drafts, hereKey } from "../lib/drafts";
import { answerKey, dropStored, reasonKey } from "./answers";
import { lacksSaid } from "./lacks";
import type { Point, Quote, SceneView, Slide, SlidesView, TopicView } from "./types";

const topic = (tag: string): TopicView => ({ name: "The issue", title: "", what: "", hit: "", quotes: [], inferred: false, lines: [], tag });
const slide = (issue: TopicView | null, solution: TopicView | null, scene: { by: string } | null = null) => ({ issue, solution, scene: scene as SceneView | null }) as Slide;
const view = (...batches: Slide[]) => ({ batches }) as unknown as SlidesView;

describe("what the creator is told before they share", () => {
  it("counts the batches that nothing explains, though their creator answered, and the animations that nobody confirmed", () => {
    expect(lacksSaid(view(slide(topic("a"), topic("b"), { by: "ana" })))).toBe("");
    expect(lacksSaid(view(slide(topic("a"), topic("b"), { by: "" }), slide(topic(""), null), slide(null, topic("c"))))).toBe("1 batch has no explanation. You haven’t confirmed 1 animation.");
    expect(lacksSaid(view(slide(topic("a"), null), slide(null, null), slide(topic(""), null)))).toBe("2 batches have no explanation.");
    expect(lacksSaid(view(slide(null, null)))).toBe("Nothing explains this change.");
  });
});

describe("the creator's words that the server has", () => {
  it("are no drafts, though nobody heard that they arrived; others stay", () => {
    const d = new Drafts("1.ana", null), quote = (kind: Quote["kind"], about: string) => ({ cl: 7, kind, about });
    const keys = [reasonKey(7, "trigger"), reasonKey(7, "", "p1"), answerKey(quote("", "all callers")), reasonKey(8, "trigger"), hereKey("point", { key: "p2", on: "fine" }), hereKey("point", { key: "p3", on: "fine" })];
    keys.forEach((k) => d.write(k, "It leaked. "));
    const points = [{ key: "p1", state: "answered", said: "It leaked." }, { key: "p2", state: "fine", said: "It leaked." }, { key: "p3", state: "open", said: "" }] as Point[];
    dropStored(d, points, [{ cl: 7, kind: "trigger", text: "It leaked." }, { cl: 7, kind: "", text: "It leaked." }, { cl: 8, kind: "trigger", text: "It was slow." }]);
    expect(keys.map((k) => d.text(k) !== undefined)).toEqual([false, false, false, true, false, true]);
  });
  it("on one kind of question share the key of the point that asks it", () => {
    expect(answerKey({ cl: 7, kind: "origin", about: "" })).toBe(reasonKey(7, "origin", "p1"));
  });
});
