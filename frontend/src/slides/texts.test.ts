import { describe, expect, it } from "vitest";
import { offered, offerOf, putIn } from "../guided/state";
import { READING } from "./order";
import { spotOf, textWishKey, wishesOn } from "./places";
import { withDone } from "./points";
import { changedTexts, goodTo, textReady, textRowAt, textSays, withText } from "./texts";
import type { Point, Quote, ReadOf, Scenes, Slide, SlidesView, TextRow, TopicView } from "./types";

const row = (more: Partial<TextRow> = {}): TextRow => ({ slide: "s", batch: "B1", topic: "issue", tag: "t", undo: false, step: "", writing: false, ready: "", asked: "", why: "", short: "", gone: "", mine: "", before: [], ...more });
const how = (more: Partial<Scenes> = {}): Scenes => ({ on: true, left: 20, needs: 4, of: 20, scenes: [], writes: true, writing_needs: 2, texts: [], ...more });
const at = { how: how(), tag: "t", there: "t", shared: true };
const all = (r: TextRow | undefined, more: object = {}) => textSays({ ...at, row: r, ...more });
const says = (r: TextRow | undefined, more: object = {}) => { const s = all(r, more); return [s.text, s.first.join(), s.menu.join()]; };

describe("what the creator reads of a text, and can do", () => {
  it("has nothing to say of one that nobody touched, and lets them ask for another", () => {
    expect(says(row())).toEqual(["", "", "edit,again"]);
    expect(says(row({ undo: true }))).toEqual(["", "", "edit,again,undo"]);
    expect(says(row(), { how: null })).toEqual(["", "", ""]);
    expect(says(undefined, { tag: "", there: "" })).toEqual(["", "", ""]);            // no model wrote it
  });
  it("lets them correct it by hand while another is written, and gives a sign of life", () => {
    expect(says(row({ writing: true, undo: true }))).toEqual(["Writing it again. You can go on meanwhile.", "", "edit"]);
    expect(all(row({ writing: true })).lives).toBe(true);
  });
  it("tells of a new text that reviewers have the old one until it is shown", () => {
    expect(says(row({ ready: "n" }))).toEqual(["A new text is ready. Reviewers keep this one until you press Show it.", "show", "edit,again"]);
    expect(says(row({ ready: "n", undo: true }), { shared: false })).toEqual(["A new text is ready.", "show", "edit,again,undo"]);
    expect(all(row({ ready: "n" })).waits).toBe(true);
  });
  it("has no Show it of its own while a new explanation is offered with one", () => {
    expect(says(row({ ready: "n" }), { there: null })).toEqual(["A new text is ready. It is in the new explanation.", "", "edit,again"]);
  });
  it("says why nothing came, and that this text stays", () => {
    const s = all(row({ why: "The new text was not right when it was checked.", short: "The new text was wrong" }));
    expect([s.text, s.full]).toEqual(["The new text was wrong, so this text stays.", "The new text was not right when it was checked. This text stays."]);
    const untrue = "The code shown says otherwise, so this text stays.";
    expect(all(row({ why: untrue, short: "The code shown says otherwise" }))).toMatchObject({ text: untrue, full: untrue, menu: ["edit", "again"] });
    const advice = "Nothing shown here says that. If you know it, give it as a reason under Your points.";
    expect(all(row({ why: advice, short: "" }))).toMatchObject({ text: advice, full: advice });              // which is all there is to say
    const twice = "That is about a problem in the new code, which reviewers aren't told of here. So this text stays.";
    expect(all(row({ why: twice, short: "That is about a problem in the new code" })).full).toBe(twice);
    const again = "The AI wrote the same again, so this text stays.";
    expect(all(row({ why: "The AI wrote the same again.", short: "The AI wrote the same again" }))).toMatchObject({ text: again, full: again });
  });
  it("says at a point also what works there, but where the reason has its own advice", () => {
    const refused = (why: string, short: string) => all(row({ why, short })).refused;
    expect(refused("That is about a problem in the new code, which reviewers aren't told of here. So this text stays.", "That is about a problem in the new code"))
      .toBe("That is about a problem in the new code, which reviewers aren't told of here. So this text stays. Ask for a sentence that is true and leaves the problem out.");
    expect(refused("Nothing shown here says that. If you know it, give it as a reason under Your points.", "")).toBe("Nothing shown here says that. If you know it, give it as a reason under Your points.");
    expect([all(row({ ready: "n" })), all(row({ gone: "It is gone." })), all(row({ writing: true }))].map((s) => s.refused)).toEqual(["", "", ""]);
  });
  it("tells that a rewrite went, and why", () => {
    const gone = "The code was changed, so your rewritten text is gone.";
    expect(says(row({ gone }))).toEqual([gone, "", "edit,again"]);
  });
  it("offers what they wrote by hand when a change of the code replaced it, until they decide", () => {
    const gone = "The code was changed, so your text was replaced.";
    expect(says(row({ gone, mine: "m" }))).toEqual([gone, "mine", "edit,again"]);
    expect(says(row({ gone, mine: "m", ready: "n" }))).toEqual(["A new text is ready. Reviewers keep this one until you press Show it.", "show", "edit,again,mine"]);
    expect(says(row({ gone, mine: "m", writing: true }))[2]).toBe("edit");
  });
  it("offers it also where no such text stands any more, and only what brings it back", () => {
    const gone = "The code was changed, so your text was replaced.", lost = row({ tag: "", gone, mine: "m" });
    expect(says(lost, { tag: "", there: "" })).toEqual([gone, "mine", ""]);
    expect(says(lost, { tag: "", there: null })).toEqual(["", "", ""]);                    // the page has the explanation before that
    expect(says(row({ tag: "n" }), { tag: "", there: "n" })).toEqual(["", "", ""]);        // it was put back in another window
    expect(says(lost, { tag: "m", there: "" })).toEqual(["This text has changed.", "update", ""]);
    expect(says(lost, { there: null })[0]).toBe("This is the text from before. There is a new explanation.");
  });
  it("says that the calls are used, and leaves Undo", () => {
    const s = all(row({ undo: true }), { how: how({ left: 1 }) });
    expect([s.off, s.menu]).toEqual(["This review has used its AI calls for changing animations and texts.", ["edit", "again", "undo"]]);
    expect(says(row({ undo: true }), { how: how({ writes: false }) })).toEqual(["", "", "edit,undo"]);
  });
  it("goes by the text on the screen", () => {
    expect(says(row({ tag: "n" }), { there: "n" })).toEqual(["This text has changed.", "update", ""]);
    expect(says(row({ tag: "n", ready: "m" }), { there: "t" })).toEqual(["This text has changed.", "", ""]);        // the page hasn't got it yet
    expect(says(row({ tag: "n" }), { there: null })).toEqual(["This is the text from before. The present one is in the new explanation.", "", ""]);
    expect(says(undefined)).toEqual(["", "", ""]);         // it is the present one, and what can be done with it isn't known: the review is being run again
    expect(says(undefined, { there: "n" })[0]).toBe("This text has changed.");
    expect([all(undefined), all(undefined, { how: null }), all(undefined, { there: "n" }), all(row()), all(undefined, { tag: "", there: "" })].map((s) => s.comes)).toEqual([true, true, false, false, false]);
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
  it("changes by an answer of the creator without a word, for whoever reads it", () => {
    const said = { text: "It leaked.", by: "ana", cl: 7, kind: "trigger" as const, about: "", question: "Why?", sign: "s1" }, issue = (quotes: Quote[]) => ({ ...topic("The issue", "Lost"), quotes, inferred: !quotes.length });
    const none = view({ ...slide(1, "Lost", "Kept"), issue: issue([]) }), has = view({ ...slide(1, "Lost", "Kept"), issue: issue([said]) }), other = view({ ...slide(1, "Lost", "Kept"), issue: issue([{ ...said, text: "It hung.", sign: "s2" }]) });
    for (const [a, b] of [[none, has], [has, other], [has, none]]) for (const role of ["reviewer", "creator"] as const) {
      const from = { ...a, role }, to = { ...b, role };
      expect(offerOf(from, to)).toBeNull();
      expect(withDone(from, to).batches[0].issue).toEqual(to.batches[0].issue);
    }
    const next = view({ ...slide(1, "Lost", "Kept longer"), issue: issue([said]) });        // with a new text it stands there too, and only that is offered
    expect([offerOf(none, next), withDone(none, next).batches[0].issue!.quotes, withDone(none, next).batches[0].solution!.title]).toEqual(["texts", [said], "Kept"]);
    const late = withDone(none, { ...has, batches: [{ ...has.batches[0], reviewed_by: ["bob"] }] });
    expect(late.batches[0].reviewed_by).toEqual(["bob"]);
  });
  it("where nothing else explains the batch is an issue that comes and goes", () => {
    const none = view({ ...slide(1, "", "Kept"), issue: null }), alone = view({ ...slide(1, "", "Kept"), issue: { ...topic("The issue", "What its creator says"), tag: "", quotes: [{ text: "It leaked.", by: "ana", cl: 7, kind: "trigger", about: "", question: "", sign: "s" }] } });
    expect([offerOf(none, alone), offerOf(alone, none)]).toEqual([null, null]);
    expect([withDone(alone, none).batches[0].issue, withDone(none, alone).batches[0].issue]).toEqual([null, alone.batches[0].issue]);
  });
  it("may cite code of a file that no slide named, and takes it along", () => {
    const file = (depot: string) => ({ depot, cls: [], maps: {} }), a = { ...was, files: { "a.c": file("//d/a.c") } } as unknown as SlidesView, more = { ...a.files, "b.c": file("//d/b.c") } as SlidesView["files"];
    const b = { ...now, files: more }, at = { slide: "slide-1", topic: "solution" as const };
    expect([offerOf(a, b), offerOf(b, a)]).toEqual(["texts", "texts"]);
    expect(offerOf(putIn(a, b, at), b)).toBeNull();
    expect(putIn(b, a, at)).toEqual(a);                 // Undo
    const two = view(slide(1, "Lost at last", "Kept longer"), slide(2, "Slow", "Fast")), both = { ...two, files: more }, one = putIn(b, { ...both, files: a.files }, { slide: "slide-1", topic: "issue" });
    expect(offerOf(one, { ...both, files: a.files })).toBeNull();
    expect(putIn(a, both, at).files).toEqual(more);     // what the other one names isn't missing meanwhile
    expect(offerOf(putIn(a, both, at), both)).toBe("texts");
    expect(offerOf(a, { ...b, files: { "a.c": file("//d/other.c") } } as unknown as SlidesView)).toBe("read");      // other code
    expect(offerOf(a, { ...a, files: more })).toBe("read");
    expect(offerOf({ ...a, files: more }, a)).toBeNull();                                  // it was named by something that was undone elsewhere
    const moved = { ...b, batches: b.batches.map((x, i) => (i ? x : { ...x, files: [{ path: "a.c" }] })) } as unknown as SlidesView;
    expect(offerOf(a, moved)).toBe("read");                // the batch's own diff is another
  });
  it("is offered by the name of its batch when that is the only one", () => {
    expect(offered("texts", was, now)).toBe("The explanation of S1 has changed.");
    expect(offered("texts", was, view(slide(1, "Lost at last", "Kept longer"), slide(2, "Slow", "Fast")))).toBe("The explanation of S1 has changed.");
    expect(offered("texts", was, view(slide(1, "Lost", "Kept longer"), slide(2, "Slow", "Faster")))).toBe("The explanation has changed.");
    expect([offered("read", null, now), offered("read", was, now), offered("scenes", was, now)]).toEqual(["The explanation is ready.", "A new explanation is ready.", "The animations are ready."]);
  });
  it("is put in place alone", () => {
    const both = view(slide(1, "Lost at last", "Kept longer"), slide(2, "Slow", "Fast"));
    expect(withText(was, both, { slide: "slide-1", topic: "solution" })).toEqual(now);
    expect(withText(was, view(slide(3, "x", "y")), { slide: "slide-1", topic: "issue" })).toBe(was);
  });
  it("goes where its creator took theirs back and none was under it, and nowhere else", () => {
    const on = slide(1, "Lost", "Mine"), byHand = view({ ...on, solution: { ...on.solution!, by: "ana" } }), none = view({ ...on, solution: null }), at = { slide: "slide-1", topic: "solution" } as const;
    expect(changedTexts(byHand, none)).toEqual([at]);
    expect(offerOf(byHand, none)).toBe("texts");
    expect(putIn(byHand, none, at)).toEqual(none);
    expect([changedTexts(none, byHand), putIn(none, byHand, at)]).toEqual([[at], byHand]);
    expect([offerOf(view(on), none), withText(view(on), none, at).batches[0].solution]).toEqual(["read", on.solution]);           // a model's goes with its explanation
  });
  it("takes along what the creator is told that reviewers read of it, and no more", () => {
    const point = (...reads: ReadOf[]) => ({ key: "point-1", kind: "fix", title: "p", state: "open", scene: null, reads }) as unknown as Point, own = (v: SlidesView, ...reads: ReadOf[]): SlidesView => ({ ...v, role: "creator", batches: v.batches.map((b, i) => ({ ...b, points: i ? [] : [point(...reads)] })) });
    const old: ReadOf[] = [{ of: "issue", text: "Lost" }, { of: "solution", text: "Kept" }, { of: "animation", text: "All is well." }], then: ReadOf[] = [{ of: "issue", text: "Gone" }, { of: "solution", text: "Kept longer" }];
    const a = own(was, ...old), b = own(now, ...then), of = (v: SlidesView) => v.batches[0].points![0].reads.map((r) => r.text);
    expect(of(putIn(a, b, { slide: "slide-1", topic: "solution" }))).toEqual(["Lost", "Kept longer", "All is well."]);
    expect(of(putIn(a, b, { slide: "slide-1", point: "" }))).toEqual(["Lost", "Kept"]);
    expect(of(putIn(a, b, { slide: "slide-1", point: "point-1" }))).toEqual(["Lost", "Kept", "All is well."]);
    expect(of(putIn(b, a, { slide: "slide-1", topic: "issue" }))).toEqual(["Lost", "Kept longer"]);
    expect([offerOf(own(was, ...old), own(was)), of(withDone(own(was), own(was, ...old)))]).toEqual([null, ["Lost", "Kept", "All is well."]]);          // by itself it comes without a word
    expect(of(withDone(a, b))).toEqual(["Lost", "Kept", "All is well."]);                  // of a text that isn't on the page it says nothing
  });
  it("is found by its slide, and in a new explanation by what it says", () => {
    const rows = how({ texts: [row({ slide: "slide-1" }), row({ slide: "slide-1", topic: "solution" }), row({ slide: "new", topic: "solution", tag: "Fast" })] });
    expect(textRowAt(rows, { slide: "slide-1", topic: "solution" }, "x")).toBe(rows.texts[1]);
    expect(textRowAt(rows, { slide: "slide-2", topic: "solution" }, "Fast")).toBe(rows.texts[2]);
    expect(textRowAt(rows, { slide: "slide-2", topic: "issue" }, "Fast")).toBeUndefined();
  });
  it("that is ready elsewhere is told with its batch", () => {
    const rows = how({ texts: [row({ slide: "slide-2", ready: "n", topic: "solution" })] });
    expect(textReady(rows, was, null)).toEqual({ text: "Your new solution text for S2 is ready.", batch: 2, topic: "solution" });
    expect(textReady(rows, was, { slide: "slide-2", topic: "issue" })?.batch).toBe(2);
    expect(textReady(how({ texts: [row({ slide: "slide-1", ready: "n" })] }), was, null)?.text).toBe("Your new issue text for S1 is ready.");
    expect(textReady(rows, was, { slide: "slide-2", topic: "solution" })).toBeNull();
  });
  it("keeps what was said of it, and is unread when it is another", () => {
    const on = { key: "slide-1", title: "", text: "The issue: Lost" }, other = view(slide(1, "Gone", "Kept"));
    expect(spotOf("batch", on, other, new Map())).toEqual({ batch: 1, topic: 0 });
    expect(spotOf("batch", on, other, new Map(), true)).toEqual({ batch: 1, topic: 0 });
    const ids = (v: SlidesView) => READING.stopsIn(v.batches[0]).map((x) => x.id);
    expect([ids(was)[0] === ids(now)[0], ids(was)[1] === ids(now)[1]]).toEqual([true, false]);
    expect(ids(was)[0]).not.toBe(ids(view({ ...slide(1, "Lost", "Kept"), key: "slide-7" }))[0]);             // the same words over other code
  });
  it("tells who the batch looks good to, and to whom it did before this text", () => {
    const same = (text: string) => ({ text, full: text });
    expect([goodTo([], []), goodTo(["ana"], []), goodTo(["you", "ana", "bo"], ["cy"])]).toEqual([same(""), same("Looks good to ana"), same("Looks good to you, ana, bo")]);
    expect(goodTo(["ana", "bo"], ["ana", "bo"])).toEqual(same("Before this text, it looked good to ana, bo"));
    expect(goodTo(["you", "ana", "bo"], ["you", "bo", "cy"])).toEqual({ text: "2 of 3 before this text. Looks good to ana, you, bo", full: "Looks good to ana\nBefore this text: you, bo" });
  });
  it("tells of a wish that wasn't sent, with its topic", () => {
    const written = [{ key: textWishKey({ slide: "slide-2", topic: "solution" }), text: "Shorter." }];
    expect(wishesOn({ ...was, role: "creator" }, written)).toMatchObject([{ noun: "wish", at: { batch: 2, topic: 1, side: "reviewers" }, anchor: { text: "The solution" } }]);
    expect(wishesOn(was, written)[0].at).toEqual({ batch: 2, topic: 1 });
  });
});
