import { describe, expect, it } from "vitest";
import { offerOf } from "../guided/state";
import { withDone } from "./points";
import { changedAt, isOff, sceneSays, withScene } from "./scenes";
import type { SceneRow, Scenes, SceneView, SlidesView } from "./types";

const row = (more: Partial<SceneRow> = {}): SceneRow => ({ slide: "s", point: "", key: "k", state: "", by: "", wish: "", undo: false, tag: "t", drawing: false, why: "", ...more });
const how = (more: Partial<Scenes> = {}): Scenes => ({ on: true, left: 20, needs: 4, of: 20, scenes: [], ...more });
const at = { how: how(), here: "own", fresh: "", point: false, by: "", me: "ana" } as const;
const says = (r: SceneRow | undefined, more: object = {}) => { const s = sceneSays({ ...at, row: r, ...more }); return [s.text, s.first.join(), s.menu.join()]; };

describe("what the creator reads of an animation, and can do", () => {
  it("goes by what was done with it", () => {
    expect(says(row())).toEqual(["Suggested by AI. You haven't confirmed it.", "use", "wish,other,remove"]);
    expect(says(row({ state: "used", by: "ana", undo: true }))).toEqual(["Confirmed by you.", "", "wish,other,remove,undo"]);
    expect(says(row({ state: "used", by: "bo", undo: true }))[0]).toBe("Confirmed by bo.");
    expect(says(row({ state: "redrawn", undo: true, wish: "Show 65 bytes" }))).toEqual(["Changed as you asked: Show 65 bytes", "use,undo", "wish,other,remove"]);
    expect(says(row({ state: "redrawn", undo: true }))[0]).toBe("This is another idea, as you asked.");
    expect(says(row({ state: "removed", undo: true }), { here: "none" })).toEqual(["You removed the animation.", "undo", ""]);
    expect(says(undefined, { here: "none" })).toEqual(["No animation", "", ""]);
  });
  it("offers nothing while it is drawn, and then the new one", () => {
    expect(says(row({ drawing: true }))).toEqual(["Drawing it again", "", ""]);
    expect(says(row({ drawing: true, key: "" }), { here: "none", point: true })).toEqual(["Drawing it", "", ""]);
    expect(says(row({ state: "redrawn", undo: true }), { fresh: "new" })).toEqual(["The new animation is ready.", "show", ""]);
    expect(says(row(), { fresh: "new", here: "none", point: true })[0]).toBe("The animation is ready.");
  });
  it("says why nothing came, and takes nothing away that could be done before", () => {
    expect(says(row({ why: "The AI can't be reached." }))).toEqual(["The AI can't be reached.", "use", "wish,other,remove"]);
    expect(says(row({ why: "No.", state: "redrawn", undo: true }))).toEqual(["No.", "use", "wish,other,remove,undo"]);
  });
  it("has nothing to confirm on a point, and one button where that has none", () => {
    expect(says(row({ point: "p" }), { point: true })).toEqual(["Suggested by AI. Only you see it.", "", "wish,other,remove"]);
    expect(says(undefined, { point: true, here: "none" })).toEqual(["No animation", "animate", ""]);
    expect(says(undefined, { point: true, here: "batch" })).toEqual(["This shows the whole batch.", "animate", ""]);
    expect(says(row({ point: "p", state: "redrawn" }), { point: true })[0]).toBe("Suggested by AI. Only you see it.");       // its first drawing
  });
  it("offers nothing of the model where none are drawn, and tells when the calls are used", () => {
    expect(says(row(), { how: how({ on: false }) })).toEqual(["Suggested by AI. You haven't confirmed it.", "use", "remove"]);
    expect(says(undefined, { how: how({ on: false }), point: true, here: "none" })[1]).toBe("");
    const spent = sceneSays({ ...at, row: row(), how: how({ left: 3 }) });
    expect(spent.off).toBe("This review has used its AI calls for changing animations.");
    expect([...spent.first, ...spent.menu].filter((d) => isOff(spent, d))).toEqual(["wish", "other"]);
  });
  it("offers nothing until the server has told how things are", () => {
    expect(says(undefined, { how: null, by: "ana" })).toEqual(["Confirmed by you.", "", ""]);
  });
});

const scene = (name: string, by = "") => ({ key: "k", by, scene: { name }, rows: [], stacks: [] }) as unknown as SceneView;
const view = (a: SceneView | null, b: SceneView | null = null) => ({ role: "reviewer", headline: "", batches: [{ key: "s", scene: a, points: null, more: null }, { key: "t", scene: b, points: null, more: null }] }) as unknown as SlidesView;

describe("another drawing on the page", () => {
  it("is an offer, whose words fit one that was changed or taken away, too", () => {
    expect(offerOf(view(null), view(scene("A")))).toBe("scenes");
    expect([offerOf(view(scene("A")), view(scene("B"))), offerOf(view(scene("A")), view(null))]).toEqual(["changed", "changed"]);
    expect(offerOf(view(scene("A")), view(scene("A", "ana")))).toBeNull();
  });
  it("comes to one place alone", () => {
    const had = view(scene("A"), scene("C")), now = view(scene("B"), scene("D"));
    expect(changedAt(had, now)).toEqual([{ slide: "s", point: "" }, { slide: "t", point: "" }]);
    expect(changedAt(withScene(had, now, { slide: "s", point: "" }), now)).toEqual([{ slide: "t", point: "" }]);
    expect(withScene(had, now, { slide: "gone", point: "" })).toBe(had);
  });
  it("leaves the name of who confirmed the first with that one", () => {
    const names = (v: SlidesView) => v.batches.map((b) => b.scene!.by);
    expect(names(withDone(view(scene("A"), scene("C")), view(scene("A", "ana"), scene("D", "ana"))))).toEqual(["ana", ""]);
    expect(names(withDone(view(scene("A", "ana"), scene("C")), view(scene("A"), scene("C"))))).toEqual(["", ""]);
  });
});
