import { describe, expect, it } from "vitest";
import { Drafts } from "../lib/drafts";
import { dropSaved, type Edit, editKey, editKeyAt, fieldOf, leftSaid, packed, sameWords, sizeOf, unpacked } from "./edits";
import { editsOn, notSent } from "./places";
import type { Slide, SlidesView, TopicView } from "./types";

const topic = (more: Partial<TopicView> = {}): TopicView => ({ name: "The issue", title: "Writes looked fine", what: "Nobody heard.", hit: "It was lost.", quotes: [], inferred: false, lines: [], tag: "t", by: "", ...more });
const slide = (key: string, n: number, more: Partial<Slide> = {}): Slide => ({ key, n, issue: topic(), solution: topic({ name: "The solution", title: "They are refused", tag: "u" }), points: [], scene: null, ...more }) as unknown as Slide;
const view = (batches: Slide[], role: SlidesView["role"] = "reviewer") => ({ role, batches }) as unknown as SlidesView;
const edit = (more: Partial<Edit> = {}): Edit => ({ base: "t", from: "t", title: "Mine", text: "My words.", ...more });
const at = { slide: "s", topic: "issue" } as const;

describe("a text as its creator corrects it", () => {
  it("is one field, whose paragraphs are the two that the page shows", () => {
    expect(fieldOf(topic())).toBe("Nobody heard.\n\nIt was lost.");
    expect(fieldOf(topic({ hit: "" }))).toBe("Nobody heard.");
  });
  it("is the same when only spaces or empty lines are others", () => {
    expect(sameWords({ title: " Writes  looked fine", text: "Nobody heard.\nIt was lost.\n" }, topic())).toBe(true);
    expect(sameWords({ title: "Writes looked fine", text: "Nobody heard. It was lost." }, topic())).toBe(false);       // one paragraph now
  });
  it("is counted as the server does, and tells of it only near the end", () => {
    expect(sizeOf(` ${"x".repeat(220)}\n\n${"é".repeat(220)} `)).toBe(440);
    expect(sizeOf("😀")).toBe(1);
    expect([leftSaid(300, 440), leftSaid(400, 440), leftSaid(439, 440), leftSaid(440, 440), leftSaid(441, 440), leftSaid(452, 440)]).toEqual(
      ["", "40 characters left", "1 character left", "0 characters left", "Too long to save. Take out 1 character.", "Too long to save. Take out 12 characters."]);
    expect([leftSaid(47, 60), leftSaid(50, 60)]).toEqual(["", "10 characters left"]);
  });
});

describe("one that isn't saved", () => {
  it("is kept with the text that it started from", () => {
    expect(unpacked(packed(edit()))).toEqual(edit());
    expect([unpacked(undefined), unpacked("{"), unpacked("[1]"), unpacked('{"title":1}')]).toEqual([null, null, null, null]);
  });
  it("is found again by that text when a new explanation gave the batch another key", () => {
    const written = [{ key: editKey(at), text: packed(edit()) }];
    expect(editKeyAt(written, at, "t")).toBe(editKey(at));
    expect(editKeyAt(written, { slide: "new", topic: "issue" }, "t")).toBe(editKey(at));
    expect(editKeyAt(written, { slide: "new", topic: "issue" }, "other")).toBe("text:new:issue");
    expect(editKeyAt(written, { slide: "new", topic: "solution" }, "t")).toBe("text:new:solution");
  });
  it("is told of where it stands, with its words, and for its creator where the text is gone", () => {
    const written = [{ key: editKey(at), text: packed(edit()) }, { key: "text:gone:solution", text: packed(edit({ base: "x", from: "x" })) }];
    const told = (v: SlidesView) => editsOn(v, written).map((d) => [d.text, d.noun, d.at, !!d.gone]);
    expect(told(view([slide("s", 1)]))).toEqual([["Mine: My words.", "edit", { batch: 1, topic: 0 }, false]]);
    expect(told(view([slide("new", 2)], "creator"))).toEqual([["Mine: My words.", "edit", { batch: 2, topic: 0, side: "reviewers" }, false], ["Mine\n\nMy words.", "edit", null, true]]);
    expect(notSent([{ noun: "edit" }, { noun: "wish" }])).toBe("1 wish, 1 edit not sent");
  });
  it("is none once the page has it, whatever became of the answer", () => {
    const drafts = new Drafts("1.owner", null), key = editKey(at);
    drafts.write(key, packed(edit()));
    dropSaved(drafts, view([slide("s", 1)]));
    expect(drafts.text(key)).toBeDefined();
    dropSaved(drafts, view([slide("s", 1, { issue: topic({ title: "Mine", what: "My words.", hit: "", by: "owner", tag: "m" }) })]));
    expect(drafts.text(key)).toBeUndefined();
  });
});
