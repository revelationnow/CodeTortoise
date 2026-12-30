import { describe, expect, it } from "vitest";
import { Drafts, hereKey } from "../lib/drafts";
import { answerKey, dropStored, reasonKey, stands } from "./answers";
import { lacksSaid, unsureSaid } from "./lacks";
import type { Point, Quote, SceneView, Slide, SlidesView, TopicView } from "./types";

const topic = (tag: string): TopicView => ({ name: "The issue", title: "", what: "", hit: "", quotes: [], inferred: false, lines: [], tag });
const slide = (issue: TopicView | null, solution: TopicView | null, scene: { by: string } | null = null) => ({ issue, solution, scene: scene as SceneView | null }) as Slide;
const view = (...batches: Slide[]) => ({ batches }) as unknown as SlidesView;

describe("what the creator is told before they share", () => {
  it("counts the batches that nothing explains, though their creator answered", () => {
    expect(lacksSaid(view(slide(topic("a"), topic("b"), { by: "ana" })))).toBe("");
    expect(lacksSaid(view(slide(topic("a"), topic("b"), { by: "" }), slide(topic(""), null), slide(null, topic("c"))))).toBe("1 batch has no explanation.");
    expect(lacksSaid(view(slide(topic("a"), null), slide(null, null), slide(topic(""), null)))).toBe("2 batches have no explanation.");
    expect(lacksSaid(view(slide(null, null)))).toBe("Nothing explains this change.");
  });
  it("says what reviewers read at the animations that the creator didn't confirm", () => {
    const some = (...by: string[]) => view(...by.map((by) => slide(topic("a"), topic("b"), { by })), slide(topic("a"), topic("b")));
    expect([some("ana"), some("", "ana"), some("", "", "")].map(unsureSaid)).toEqual(["", "Reviewers will read “Not confirmed by the creator” at 1 animation.", "Reviewers will read “Not confirmed by the creator” at 3 animations."]);
  });
});

describe("the creator's words that the server has", () => {
  it("are no drafts, though nobody heard that they arrived; others stay", () => {
    const d = new Drafts("1.ana", null), quote = (kind: Quote["kind"], about: string) => ({ cl: 7, kind, about });
    const keys = [reasonKey(7, "trigger"), reasonKey(7, "", "p1"), answerKey(quote("", "all callers")), reasonKey(8, "trigger"), hereKey("point", { key: "p2", on: "fine" }), hereKey("point", { key: "p3", on: "fine" })];
    keys.forEach((k) => d.write(k, "It leaked. "));
    const points = [{ key: "p1", state: "answered", said: "It leaked." }, { key: "p2", state: "fine", said: "It leaked." }, { key: "p3", state: "open", said: "" }] as Point[];
    dropStored(d, points, [{ cl: 7, kind: "trigger", about: "", text: "It leaked." }, { cl: 7, kind: "", about: "all callers", text: "It leaked." }, { cl: 8, kind: "trigger", about: "", text: "It was slow." }]);
    expect(keys.map((k) => d.text(k) !== undefined)).toEqual([false, false, false, true, false, true]);
  });
  it("on other words of the same description are no answer to these, though they say the same", () => {
    const d = new Drafts("1.ana", null), mine = answerKey({ cl: 7, kind: "", about: "all callers" }), point = reasonKey(7, "", "p9");
    d.write(mine, "Nearly."); d.write(point, "Nearly.");
    const stored = [{ cl: 7, kind: "" as const, about: "counts from 1", text: "Nearly." }];
    dropStored(d, [{ key: "p9", state: "open", said: "" }], stored);
    dropStored(d, [], stored);                             // nor when the point isn't known
    expect([d.text(mine), d.text(point)]).toEqual(["Nearly.", "Nearly."]);
    dropStored(d, [{ key: "p9", state: "answered", said: "Nearly." }], [{ ...stored[0], about: "all callers" }]);
    expect([d.text(mine), d.text(point)]).toEqual([undefined, undefined]);
  });
  it("stand in the issue when it quotes them: words of a description that was changed since have no place there", () => {
    const quote = { cl: 7, kind: "", about: "all callers", by: "ana", text: "Nearly." } as Quote, issue = { ...topic("a"), quotes: [quote] };
    const at = (about: Point["about"]) => ({ cl: 7, about, said: "Nearly. " }) as Point;
    expect([stands(slide(issue, null), at("")), stands(slide(topic("a"), null), at("")), stands(slide(null, null), at("")), stands(slide(null, null), at("trigger"))]).toEqual([true, false, false, true]);
  });
  it("on one kind of question share the key of the point that asks it", () => {
    expect(answerKey({ cl: 7, kind: "origin", about: "" })).toBe(reasonKey(7, "origin", "p1"));
  });
});
