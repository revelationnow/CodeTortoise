import { describe, expect, it } from "vitest";
import { type Comment, UNREACHED } from "../api";
import { Drafts, hereKey, type Shelf } from "./drafts";

describe("drafts", () => {
  const shelf = () => { const m = new Map<string, string>(); return { m, getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, t: string) => void m.set(k, t), removeItem: (k: string) => void m.delete(k) } satisfies Shelf & { m: Map<string, string> }; };
  const LOG = "//d/logger.c", at = { path: LOG, side: "new", line: 7 };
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
    const d = new Drafts("1.ana", shelf()), box = d.open("line", at, ""), left = d.open("batch", { key: "k" }, "Right?");
    d.write(box.key, "Mine");
    d.write(box.key, "");
    expect(d.written().map((b) => b.key)).toEqual([box.key]);         // the other was only opened: nothing of the reader's is in it
    d.write(box.key, "Better");
    expect(d.text(box.key)).toBe("Better");
    d.write(box.key, "");
    d.tidy();
    expect([d.written(), d.text(left.key)]).toEqual([[], undefined]);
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
  const said = (id: number, body: string, more: object = {}) => ({ id, author: "ana", body, parent_id: null, anchor_kind: "line", anchor: { ...at, text: "x" }, resolved: false, ...more }) as unknown as Comment;
  it("that the server has are none after the page was left before it heard so, and one that never arrived is", () => {
    const s = shelf(), d = new Drafts("1.ana", s), box = d.open("line", at, ""), here = hereKey("file", { path: LOG });
    d.heard([said(3, "Why two?")], "ana");
    for (const [key, words] of [[box.key, "Why two? "], [here, "Whole file"], ["reply:4", "Because"], ["edit:3", "Why three?"]]) { d.write(key, words); d.send(key, true); }
    const left = new Drafts("1.ana", s);                   // the page is gone while all four are on their way
    expect(left.unsure()).toBe(true);
    left.heard([said(3, "Why two?")], "ana");               // the same was said before: that isn't this one
    expect([left.text(box.key), left.text("reply:4")]).toEqual(["Why two? ", "Because"]);
    left.heard([said(3, "Why three?"), said(5, "Why two?"), said(6, "@tortoise Because", { parent_id: 4 }), said(7, "Whole file", { author: "bob", anchor_kind: "file", anchor: { path: LOG } })], "ana");
    expect([left.text(box.key), left.boxes(), left.text("reply:4"), left.text("edit:3"), left.text(here)]).toEqual([undefined, [], undefined, undefined, "Whole file"]);
    expect(new Drafts("1.ana", s).here("file")).toEqual([{ path: LOG }]);
  });
  it("are drafts still when nothing was sent, when the server refused them, and when they were changed since", () => {
    const s = shelf(), d = new Drafts("1.ana", s);
    d.write("reply:4", "Because"); d.write("reply:5", "So"); d.write("reply:6", "Yes");
    d.send("reply:5", true); d.refuse("reply:5", "Closed."); d.send("reply:5", false);
    d.send("reply:6", true); d.refuse("reply:6", UNREACHED); d.send("reply:6", false); d.write("reply:6", "Yes, but");
    const left = new Drafts("1.ana", s);
    left.heard([4, 5, 6].map((n) => said(n + 10, ["Because", "So", "Yes"][n - 4], { parent_id: n })), "ana");
    expect([left.text("reply:4"), left.text("reply:5"), left.text("reply:6")]).toEqual(["Because", "So", "Yes, but"]);
  });
  it("are drafts still when the server has the same words from before, and nobody knew of those when these were sent", () => {
    const s = shelf(), d = new Drafts("1.ana", s);
    d.write("reply:4", "Same here"); d.send("reply:4", true); d.refuse("reply:4", UNREACHED); d.send("reply:4", false);          // the comments weren't there yet
    d.heard([said(4, "Why?"), said(9, "Same here", { parent_id: 4 })], "ana");
    expect(d.text("reply:4")).toBe("Same here");
    const left = new Drafts("1.ana", s);                   // also on the next page
    left.heard([said(4, "Why?"), said(9, "Same here", { parent_id: 4 })], "ana");
    expect(left.text("reply:4")).toBe("Same here");
    const none = new Drafts("2.ana", shelf());
    none.heard([], "ana");                                 // that there are none is known, too
    none.write("reply:4", "So"); none.send("reply:4", true); none.send("reply:4", false);
    none.heard([said(9, "So", { parent_id: 4 })], "ana");
    expect(none.text("reply:4")).toBeUndefined();
  });
  it("on what an animation should show go when the server was asked for it, and stay when it was asked for the same before", () => {
    const s = shelf(), d = new Drafts("1.ana", s), key = "wish", send = (d: Drafts) => { d.write(key, "Slower "); d.send(key, true); d.refuse(key, UNREACHED); d.send(key, false); };
    d.asked(key, "", false);
    send(d);
    d.asked(key, "", false);
    expect(d.text(key)).toBe("Slower ");
    new Drafts("1.ana", s).asked(key, "Slower", false);    // it was, and that failed since
    d.asked(key, "Slower", false);
    expect(d.text(key)).toBeUndefined();
    send(d);                                               // once more, and this time it doesn't arrive
    d.asked(key, "Slower", false);
    expect(d.text(key)).toBe("Slower ");
    const left = new Drafts("1.ana", s);
    left.write(key, "Slower "); left.send(key, true); left.send(key, false);                 // before anything was heard
    left.asked(key, "Slower", false);
    expect(left.text(key)).toBe("Slower ");
    left.asked(key, "Slower", true);                       // it is under way
    expect(left.text(key)).toBeUndefined();
  });
  it("say no more why they were refused once that is over", () => {
    const d = new Drafts("1.ana", shelf());
    d.write("reply:4", "So"); d.refuse("reply:4", "Not shared yet");
    d.pardon();
    expect([d.refused("reply:4"), d.text("reply:4")]).toEqual([null, "So"]);
  });
  it("are counted no more from the moment that the server has them, while their box shows them", () => {
    const s = shelf(), d = new Drafts("1.ana", s), key = hereKey("point", { cl: 7, about: "trigger" });
    d.write(key, "It leaked.");
    d.send(key, true);
    d.arrived(key, "It leaked.");
    expect([d.text(key), d.here("point"), d.under("here:"), s.m.size]).toEqual(["It leaked.", [], [], 0]);
    d.write(key, "It leaked, twice.");                     // that is another text
    expect([d.here("point").length, s.m.size]).toEqual([1, 1]);
  });
  it("keep why they were refused, until they are sent again, given up or gone", () => {
    const d = new Drafts("1.ana", shelf()), box = d.open("line", at, "");
    let heard = 0;
    d.subscribe(() => { heard++; });
    d.write(box.key, "Mine");
    d.refuse(box.key, "Not now");
    heard = 0;
    expect(d.refused(box.key)).toBe("Not now");
    d.write(box.key, "Mine, longer");
    expect(d.refused(box.key)).toBe("Not now");
    d.refuse(box.key, null);
    expect([d.refused(box.key), heard]).toEqual([null, 2]);
    d.refuse(box.key, "Not now");
    d.drop(box.key);
    expect(d.refused(box.key)).toBeNull();
  });
  it("that began with words can be cleared, and the server's having them takes away no others", () => {
    const d = new Drafts("1.ana", shelf()), key = hereKey("point", { key: "p", on: "fine" });
    d.write(key, "", true);
    expect([d.text(key), d.here("point")]).toEqual(["", []]);
    d.write(key, " Old. And more.");
    d.landed(key, "Old.");
    expect(d.text(key)).toBe(" Old. And more.");
    d.landed(key, "Old. And more.");
    expect(d.text(key)).toBeUndefined();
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
    const one = d.hold(["p"]), two = d.hold(["q", "p"]);
    expect([keys(d.boxesIn(one.id, place)), keys(d.boxesIn(two.id, place))]).toEqual([[box.key], []]);
    d.open("line", at, "", two.id);
    expect([keys(d.boxesIn(one.id, place)), keys(d.boxesIn(two.id, place))]).toEqual([[], [box.key]]);
    two.release();
    expect(keys(d.boxesIn(one.id, place))).toEqual([box.key]);
    one.release();
    expect([keys(d.boxesIn(one.id, place)), keys(d.written())]).toEqual([[], [box.key]]);       // nowhere, and not lost
  });
});
