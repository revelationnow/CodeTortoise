import { describe, expect, it } from "vitest";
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
