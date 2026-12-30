import { describe, expect, it } from "vitest";
import { lineOf, rowAnchor } from "../guided/anchors";
import { offerOf, putIn } from "../guided/state";
import type { CodeRow } from "../guided/types";
import { withDone } from "./points";
import { changedAt, isOff, nameOf, readyElsewhere, rowAt, sceneSays, withScene } from "./scenes";
import type { SceneRow, Scenes, SceneView, SlidesView } from "./types";

const row = (more: Partial<SceneRow> = {}): SceneRow => ({ slide: "s", point: "", key: "k", state: "", by: "", wish: "", undo: false, tag: "t", step: "", drawing: false, ready: "", asked: "", why: "", short: "", ...more });
const how = (more: Partial<Scenes> = {}): Scenes => ({ on: true, left: 20, needs: 4, of: 20, scenes: [], writes: true, writing_needs: 2, texts: [], ...more });
const at = { how: how(), here: "own", tag: "t", there: "t", point: false, by: "", me: "ana", shared: true } as const;
const NOT = { here: "none", tag: "", there: "" };          // no animation on the screen
const all = (r: SceneRow | undefined, more: object = {}) => sceneSays({ ...at, row: r, ...more });
const says = (r: SceneRow | undefined, more: object = {}) => { const s = all(r, more); return [s.text, s.first.join(), s.menu.join()]; };
const SPENT = "This review has used its AI calls for changing animations and texts.";

describe("what the creator reads of an animation, and can do", () => {
  it("goes by what was done with it", () => {
    expect(says(row())).toEqual(["Suggested by AI. If you press nothing, reviewers get it, marked as not confirmed.", "use", "wish,other,remove"]);
    expect(says(row({ state: "used", by: "ana", undo: true }))).toEqual(["Confirmed by you.", "", "wish,other,remove,undo"]);
    expect(says(row({ state: "used", by: "bo", undo: true }))[0]).toBe("Confirmed by bo.");
    expect(says(row({ state: "redrawn", undo: true, wish: "Show 65 bytes" }))).toEqual(["If you press nothing, reviewers get this one, marked as not confirmed. Changed as you asked: Show 65 bytes", "use,undo", "wish,other,remove"]);
    expect(says(row({ state: "redrawn", undo: true }))[0]).toBe("If you press nothing, reviewers get this one, marked as not confirmed. This is another idea, as you asked.");
    expect(says(row({ state: "removed", undo: true, tag: "" }), NOT)).toEqual(["You removed the animation.", "undo", ""]);
    expect(says(undefined, NOT)).toEqual(["No animation", "", ""]);
  });
  it("has Use this and Undo only for what the creator asked for; else Confirm", () => {
    const named = (r: SceneRow, more: object = {}) => { const s = all(r, more); return [...s.first, ...s.menu].filter((d) => d === "use" || d === "undo").map((d) => nameOf(s, d)); };
    expect(named(row())).toEqual(["Confirm"]);
    expect(named(row({ ready: "n" }))).toEqual(["Confirm"]);
    expect(named(row({ state: "redrawn", undo: true, wish: "Show 65 bytes" }))).toEqual(["Use this", "Undo"]);
    expect(says(row({ point: "p", state: "redrawn", undo: true, wish: "Slower" }), { point: true })).toEqual(["Changed as you asked: Slower", "undo", "wish,other,remove"]);
  });
  it("tells of one that is missing why, with the way to have it drawn, and of no other", () => {
    const lacks = { at: [], why: "The AI couldn't be reached.", can: true, drawing: false, first: false }, no = { ...NOT, lacks };
    expect(says(undefined, no)).toEqual(["This animation is missing. The AI couldn't be reached.", "missing", ""]);
    expect(says(undefined, { ...no, lacks: { ...lacks, why: "" } })[0]).toBe("This animation is missing.");
    expect(says(undefined, { ...no, lacks: { ...lacks, can: false } })).toEqual(["This animation is missing. The AI couldn't be reached.", "", ""]);
    expect(says(undefined, { ...no, lacks: { ...lacks, can: false, drawing: true } })).toEqual(["This animation is being drawn. You can go on meanwhile.", "", ""]);
    expect(says(undefined, { ...no, how: null, lacks: { ...lacks, can: false, drawing: true } })[0]).toBe("This animation is being drawn. You can go on meanwhile.");       // before the server told more
    expect(says(undefined, { ...no, here: "batch", point: true })).toEqual(["The animation of this point is missing. The AI couldn't be reached.", "missing", ""]);
    expect(says(undefined, { ...no, here: "batch", point: true, lacks: { ...lacks, can: false } })[1]).toBe("animate");         // which has calls of its own
    expect(says(row(), { lacks })[0]).not.toContain("missing");
    expect(says(row({ tag: "", key: "", why: "It is wrong." }), { ...no, point: true }).slice(0, 2)).toEqual(["It is wrong.", "animate"]);
  });
  it("reads a refusal whole, which has no short form", () => {
    const s = all(row({ why: "The AI was overloaded: try again later." }));
    expect([s.text, s.full]).toEqual(["The AI was overloaded: try again later. This one stays.", "The AI was overloaded: try again later. This one stays. You haven't confirmed it."]);
  });
  it("offers nothing while it is drawn, and gives a sign of life", () => {
    expect(says(row({ drawing: true }))).toEqual(["Drawing it again. You can go on meanwhile.", "", ""]);
    expect(says(row({ drawing: true, key: "", tag: "" }), { ...NOT, point: true })).toEqual(["Drawing it. You can go on meanwhile.", "", ""]);
    expect([all(row({ drawing: true })).lives, all(row()).lives]).toEqual([true, false]);
  });
  it("tells of a new drawing that reviewers have the old one until it is shown", () => {
    const ready = "The new animation is ready.";
    expect(says(row({ ready: "n" }))).toEqual([`${ready} Reviewers keep this one until you press Show it.`, "show", "use,wish,other,remove"]);
    expect(says(row({ ready: "n" }), { shared: false })[0]).toBe(ready);
    expect(says(row({ ready: "n" }), { point: true })).toEqual([ready, "show", "wish,other,remove"]);
    expect(says(row({ ready: "n", tag: "", key: "p" }), { ...NOT, here: "batch", point: true })).toEqual([ready, "show", ""]);
    expect(all(row({ ready: "n" })).waits).toBe(true);
    expect(all(row()).waits).toBe(false);
  });
  it("tells with a new drawing what became of the present one", () => {
    const used = row({ ready: "n", state: "used", by: "ana", undo: true }), gone = row({ ready: "n", tag: "", state: "removed", undo: true });
    expect(says(used)).toEqual(["Confirmed by you. A new animation is ready: reviewers keep this one until you press Show it.", "show", "wish,other,remove,undo"]);
    expect(says(used, { shared: false })[0]).toBe("Confirmed by you. A new animation is ready.");
    expect(says(gone, NOT)).toEqual(["You removed it. A new animation is ready: reviewers have none until you press Show it.", "show", "undo"]);
    expect(says(gone, { ...NOT, shared: false })[0]).toBe("You removed it. A new animation is ready.");
    expect(says(gone, { ...NOT, point: true })[0]).toBe("You removed it. A new animation is ready.");      // no reviewer has it
  });
  it("has no Show it of its own while a new explanation is offered with one", () => {
    const text = "A new animation is ready. It is in the new explanation.";
    expect(says(row({ ready: "n" }), { there: null })).toEqual([text, "", "use,wish,other,remove"]);
    expect(says(row({ ready: "n", state: "used", by: "ana", undo: true }), { there: null })).toEqual([text, "", "wish,other,remove,undo"]);
    expect(says(row({ ready: "n", tag: "", key: "p" }), { ...NOT, there: null, here: "batch", point: true })).toEqual([text, "", ""]);
    expect(all(row({ ready: "n" }), { there: null }).waits).toBe(true);
  });
  it("says why nothing came, that this one stays, and how that stands", () => {
    const failed = { why: "The new drawing was not right when it was checked.", short: "The new drawing was wrong" };
    expect(says(row(failed))).toEqual(["The new drawing was wrong, so this one stays. You haven't confirmed it.", "use", "wish,other,remove"]);
    expect(says(row({ ...failed, state: "used", by: "ana", undo: true }))).toEqual(["The new drawing was wrong, so this one stays. Confirmed by you.", "", "wish,other,remove,undo"]);
    expect(says(row({ ...failed, state: "redrawn", undo: true }))).toEqual(["The new drawing was wrong, so this one stays. You haven't confirmed it.", "use", "wish,other,remove,undo"]);
    expect(all(row(failed)).full).toBe("The new drawing was not right when it was checked. This one stays. You haven't confirmed it.");
    expect(says(row(failed), { point: true })[0]).toBe("The new drawing was wrong, so this one stays. Only you see it.");
  });
  it("has nothing to confirm on a point, and one button where that has none", () => {
    expect(says(row({ point: "p" }), { point: true })).toEqual(["Suggested by AI. Only you see it.", "", "wish,other,remove"]);
    expect(says(undefined, { ...NOT, point: true })).toEqual(["No animation", "animate", ""]);
    expect(says(undefined, { ...NOT, point: true, here: "batch" })).toEqual(["This shows the whole batch.", "animate", ""]);
    expect(says(row({ point: "p", state: "redrawn" }), { point: true })[0]).toBe("Suggested by AI. Only you see it.");       // its first drawing
    const nothing = all(row({ tag: "", key: "", why: "The AI found nothing here that an animation would show." }), { ...NOT, point: true });
    expect([nothing.text, nothing.first, nothing.again]).toEqual(["The AI found nothing here that an animation would show.", ["animate"], true]);
    expect([nameOf(nothing, "animate"), nameOf(all(undefined, { ...NOT, point: true }), "animate")]).toEqual(["Try again", "Animate this point"]);
  });
  it("offers nothing of the model where none are drawn, and tells when the calls are used", () => {
    expect(says(row(), { how: how({ on: false }) }).slice(1)).toEqual(["use", "remove"]);
    expect(says(undefined, { ...NOT, how: how({ on: false }), point: true })[1]).toBe("");
    const spent = all(row(), { how: how({ left: 3 }) });
    expect(spent.off).toBe("Not enough AI calls are left for changing an animation.");                // but for a text
    expect(all(row(), { how: how({ left: 1 }) }).off).toBe(SPENT);
    expect([...spent.first, ...spent.menu].filter((d) => isOff(spent, d))).toEqual(["wish", "other"]);
    const point = { ...NOT, how: how({ left: 1 }), point: true, here: "batch" as const }, nothing = "The AI found nothing here that an animation would show.";
    expect(says(undefined, point)).toEqual([SPENT, "animate", ""]);
    expect(says(row({ key: "", tag: "", why: nothing }), point)).toEqual([`${nothing} ${SPENT}`, "animate", ""]);       // how the last one ended, too
  });
  it("offers nothing until the server has told how things are", () => {
    expect(says(undefined, { how: null, by: "ana" })).toEqual(["Confirmed by you.", "", ""]);
  });
  it("goes by the animation on the screen, and says where the present one is", () => {
    const other = row({ tag: "n", state: "redrawn", undo: true, wish: "Slower", ready: "m" });
    expect(says(other, { there: null })).toEqual(["This is the animation from before. The present one is in the new explanation.", "", ""]);
    expect(says(row({ ...other, drawing: true }), { there: null })[0]).toBe("This is the animation from before. The present one is in the new explanation.");
    expect(says(other, { ...NOT, there: null })).toEqual(["The animation is in the new explanation.", "", ""]);
    expect(says(row({ tag: "", state: "removed", undo: true }), { there: null })).toEqual(["This is the animation from before. The new explanation has none here.", "", ""]);
    expect(says(undefined, { there: null })[0]).toBe("This is the animation from before. There is a new explanation.");       // which doesn't tell what became of it
    expect(says(other, { there: "n" })).toEqual(["This animation has changed.", "update", ""]);
    expect(says(other, { ...NOT, there: "n" })).toEqual(["The animation is ready.", "update", ""]);
    expect([all(other, { ...NOT, there: "n" }).waits, all(other, { ...NOT, there: "t" }).waits, all(other, { there: "n" }).waits]).toEqual([true, false, false]);       // the first alone, once it is here
    expect(says(row({ tag: "", state: "removed", undo: true }), { there: "" })).toEqual(["This animation was removed.", "update", ""]);
    expect(says(other)).toEqual(["This animation has changed.", "", ""]);                // which is on its way
    expect(says(row(), { there: null })[1]).toBe("use");                                 // the new explanation has this one, too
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
  it("may go through a file that no slide named, and takes it along", () => {
    const file = { depot: "//d/b.c", cls: [], maps: {} }, bare = { ...view(null), files: {} } as SlidesView, had = { ...view(scene("A")), files: {} } as SlidesView, at = { slide: "s", point: "" };
    const now = { ...view(scene("B")), files: { "b.c": file } } as unknown as SlidesView;
    expect([offerOf(bare, now), offerOf(had, now), offerOf(now, had)]).toEqual(["scenes", "changed", "changed"]);
    expect(putIn(had, now, at)).toEqual(now);
    expect(putIn(now, had, at)).toEqual(had);              // Undo
    const two = { ...view(scene("B"), scene("D")), files: { "b.c": file } } as unknown as SlidesView, other = putIn(had, two, { slide: "t", point: "" });
    expect([offerOf(other, two), offerOf(putIn(other, two, at), two)]).toEqual(["changed", null]);
  });
  it("taken away while a new explanation waits leaves the slides on the screen the files that they name", () => {
    const file = (depot: string, cls = [7]) => ({ depot, cls, maps: {} }), at = { slide: "s", point: "" }, gone = { "a.c": file("//d/a.c"), "gone.c": file("//d/gone.c") };
    const had = { ...view(scene("A")), files: gone } as unknown as SlidesView, other = view(null), next = { ...other, batches: [other.batches[0], { ...other.batches[1], key: "new" }], files: { "a.c": file("//d/a.c", [8]) } } as unknown as SlidesView;
    expect(offerOf(had, next)).toBe("read");
    const now = putIn(had, next, at), row = { new: 5, old: null, mark: "add", cl: 7, text: "x" } as unknown as CodeRow;
    expect([now.batches[0].scene, now.files]).toEqual([null, gone]);                     // as the old slides have them, also where the new ones say otherwise
    expect(rowAnchor("gone.c", row, now.files)).toEqual(rowAnchor("gone.c", row, gone));
    expect(lineOf(rowAnchor("gone.c", row, gone), now.files)).toBe("gone.c|new|5");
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

it("is found again where a new explanation gave its batch another key", () => {
  const rows = how({ scenes: [row({ slide: "new", key: "k1" }), row({ slide: "new", key: "k2", point: "p" })] });
  expect(rowAt(rows, { slide: "new", point: "" }, "")?.key).toBe("k1");
  expect(rowAt(rows, { slide: "old", point: "" }, "k1")?.key).toBe("k1");
  expect(rowAt(rows, { slide: "old", point: "" }, "k2")).toBeUndefined();
  expect(rowAt(rows, { slide: "old", point: "p" }, "")?.key).toBe("k2");
  expect(rowAt(rows, { slide: "old", point: "" }, "")).toBeUndefined();
});

describe("a new drawing that waits elsewhere", () => {
  const point = { key: "p", kind: "fix", title: "One", state: "open" };
  const v = { role: "creator", batches: [{ n: 1, key: "s", short: "Long writes", points: [point] }, { n: 2, key: "t", short: "Logger", points: [] }] } as unknown as SlidesView;
  const waits = (...some: Partial<SceneRow>[]) => how({ scenes: some.map((r) => row({ ready: "n", ...r })) });
  it("is told with the batch it is of and the way there, but not where it is offered", () => {
    expect(readyElsewhere(waits({ slide: "t" }), v, null)).toEqual({ text: "Your new animation for Logger is ready.", at: { slide: "t", point: "" }, batch: 2 });
    expect(readyElsewhere(waits({ slide: "t" }), v, { slide: "t", point: "" })).toBeNull();
    expect(readyElsewhere(waits({ slide: "t" }, { point: "p" }), v, { slide: "t", point: "" })?.at).toEqual({ slide: "s", point: "p" });
    expect(readyElsewhere(waits({ slide: "of another explanation" }), v, null)).toBeNull();
    expect(readyElsewhere(null, v, null)).toBeNull();
  });
});
