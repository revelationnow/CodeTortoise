import { describe, expect, it } from "vitest";
import type { GuidedState, ReviewDetail } from "../api";
import { homeOf, offerOf, stateLine, type Visit, visitOf } from "./state";
import { clName, colorOf, lead, lineSegments, prose, spell, SPELLED } from "./text";
import type { SlidesView } from "../slides/types";
import type { CodeRow, Mark } from "./types";

const g = (state: GuidedState["state"], more: Partial<GuidedState> = {}): GuidedState => ({ state, why: "", scenes: "none", read: false, kept: false, ...more });
const review = (guided: GuidedState, mode: ReviewDetail["mode"] = "full") => ({ mode, guided }) as ReviewDetail;

describe("which page a review opens on", () => {
  it("is today's, for a review that gets no read or was made before", () => {
    expect(homeOf(null)).toBe("whole");
    expect(homeOf(review(g("off")))).toBe("whole");
    expect(homeOf(review(g("old")))).toBe("whole");
    expect(homeOf(review(g("off"), "changes"))).toBe("whole");
  });
  it("is the guided read's, or the Changes page while there is none", () => {
    for (const s of ["waiting", "making", "failed"] as const) expect(homeOf(review(g(s))), s).toBe("guided");
  });
  it("goes by whether there is a read first, whatever the state says", () => {
    for (const s of ["off", "old", "waiting", "making", "ready", "failed"] as const) expect(homeOf(review(g(s, { read: true }))), s).toBe("guided");
  });
});

describe("a visit", () => {
  const now = (key: string, latest: "guided" | "whole", guidedAddress = true, changes = false) => ({ key, latest, guidedAddress, changes });
  const guided: Visit = { key: "a", home: "guided", changes: false }, whole: Visit = { key: "a", home: "whole", changes: false };
  it("opens with what the review has", () => {
    expect(visitOf(null, now("a", "guided"))).toEqual(guided);
    expect(visitOf(null, now("a", "whole"))).toEqual(whole);
  });
  it("keeps its page whatever becomes of the review, until the reader leaves for another", () => {
    expect(visitOf(guided, now("a", "whole"))).toEqual(guided);
    expect(visitOf(guided, now("a", "whole", true, true))).toEqual(guided);
    expect(visitOf(guided, now("b", "whole"))).toEqual({ ...guided, key: "b" });          // another file, or a batch
    expect(visitOf(guided, now("b", "whole", false))).toEqual({ ...whole, key: "b" });
    expect(visitOf(whole, now("a", "guided"))).toEqual(whole);                            // Explore, of a review from before
    expect(visitOf(whole, now("b", "guided"))).toEqual({ ...guided, key: "b" });
  });
  it("on the changes of a review without AI goes on there when a run with AI follows", () => {
    expect(visitOf({ ...whole, changes: true }, now("a", "guided"))).toEqual(guided);
  });
});

describe("the line on how far the explanation is", () => {
  const owner = { owner: true, failed: false, shown: false }, reader = { ...owner, owner: false };
  it("says it is being written, waiting or not", () => {
    for (const s of ["waiting", "making"] as const) expect(stateLine(g(s), reader)).toEqual({ text: "The explanation is being written.", short: "Being written", act: null });
  });
  it("says why it failed, and lets the owner try again", () => {
    const failed = g("failed", { why: "the model gave no batches" });
    expect(stateLine(failed, reader)).toEqual({ text: "The explanation failed.", short: "Not written", act: null });       // the server's words are the owner's
    expect(stateLine(failed, owner)).toEqual({ text: "The explanation failed: the model gave no batches.", short: "Not written", act: "retry" });
    expect(stateLine(g("failed"), owner)!.text).toBe("The explanation failed.");
    expect(stateLine(g("failed", { why: "Why?" }), owner)!.text).toBe("The explanation failed: Why?");
  });
  it("offers a re-run where the review's own run failed: another try would be refused", () => {
    expect(stateLine(g("failed", { why: "the review's run failed; run the review again" }), { ...owner, failed: true })!.act).toBe("rerun");
  });
  it("beside a read says that a new one is being written, or why there is none, the reason to the owner alone", () => {
    const shown = { shown: true };
    expect(stateLine(g("ready", { read: true }), { ...owner, ...shown })).toBeNull();
    expect(stateLine(g("off", { read: true }), { ...owner, ...shown })).toBeNull();
    for (const s of ["waiting", "making"] as const)
      expect(stateLine(g(s, { read: true }), { ...reader, ...shown })).toEqual({ text: "A new explanation is being written. This one stays until you open the new one.", short: "Being written", act: null });
    const again = g("ready", { read: true, kept: true, why: "the model did not answer" });
    expect(stateLine(again, { ...owner, ...shown })).toEqual({ text: "A new explanation couldn't be written: the model did not answer. This is the one from before.", short: "Not written", act: "retry" });
    expect(stateLine({ ...again, why: "" }, { ...reader, ...shown })).toEqual({ text: "A new explanation couldn't be written. This is the one from before.", short: "Not written", act: null });
    expect(stateLine(g("failed", { why: "x" }), { ...owner, ...shown, failed: true })!.act).toBe("rerun");   // run again while this one was open
  });
  it("says that none is being written any more, where one was or was to come", () => {
    for (const s of ["off", "old"] as const) {
      expect(stateLine(g(s), reader)).toEqual({ text: "No explanation is being written any more.", short: "None to come", act: null });
      expect(stateLine(g(s), { ...reader, shown: true })!.text).toBe("No new explanation is being written. This is the one from before.");
    }
    expect(stateLine(g("off"), owner)!.act).toBeNull();                                   // its runs get none
    expect(stateLine(g("old"), owner)!.act).toBe("retry");
  });
  it("tells the owner what is missing from a read, and nobody that it failed", () => {
    const some = g("ready", { read: true, why: "some of it couldn't be written: batch 4: big: unreachable; it has no explanation" });
    expect(stateLine(some, { ...owner, shown: true })).toEqual({
      text: "Some of it couldn't be written: batch 4: big: unreachable; it has no explanation.", short: "Partly written", act: "retry" });
    expect(stateLine(some, { ...reader, shown: true })).toBeNull();
    const told = "some of it couldn't be written: the AI couldn't be reached. Batch 4 keeps the explanation it had.";                    // ends as a sentence does
    expect(stateLine({ ...some, why: told }, { ...owner, shown: true })!.text).toBe(`S${told.slice(1)}`);
  });
  it("says so when a new one is the same", () => {
    const same = { ...reader, shown: true, same: true }, text = "A new explanation was made. It says the same as this one.";
    expect(stateLine(g("ready", { read: true }), same)).toEqual({ text, short: "Same as before", act: null });
    expect(stateLine(g("making", { read: true }), same)!.text).not.toBe(text);
  });
  it("says nothing of animated scenes, whatever became of them", () => {
    const why = "the animated scenes: interrupted by a restart";
    expect(stateLine(g("ready", { read: true, why }), { ...owner, shown: true })).toBeNull();
    expect(stateLine(g("ready", { read: true, scenes: "making" }), { ...owner, shown: true })).toBeNull();
  });
});

describe("the offer of a newer read", () => {
  const view = (headline: string, more: object = {}) => ({ role: "reviewer", headline, batches: [{ title: "a", scene: null, reviewed_by: [], ...more }] }) as unknown as SlidesView;
  it("is made for another read, and for the first", () => {
    expect(offerOf(null, view("a"))).toBe("read");
    expect(offerOf(view("a"), view("b"))).toBe("read");
    expect(offerOf(view("a"), view("a"))).toBeNull();
  });
  it("is made for its animations, once they are drawn", () => {
    expect(offerOf(view("a"), view("a", { scene: { key: "s" } }))).toBe("scenes");
    expect(offerOf(view("a"), view("b", { scene: { key: "s" } }))).toBe("read");
  });
  it("isn't made for what the server says of the making: while a new one is written, the old one is all there is", () => {
    expect(offerOf(view("a", { notes: [] }), view("a", { notes: ["A new explanation is being written."] }))).toBeNull();
    expect(offerOf(view("a", { notes: [] }), view("b", { notes: ["A new explanation is being written."] }))).toBe("read");
  });
  it("isn't made for what people do meanwhile", () => {
    const own = (state: string, title = "p") => ({ points: [{ title, state, by: "", said: "", again: false }], more: { unjudged: [{ state }], marked: [state] } });
    expect(offerOf(view("a"), view("a", { reviewed_by: ["ana"] }))).toBeNull();
    expect(offerOf(view("a", own("open")), view("a", own("fine")))).toBeNull();
    expect(offerOf(view("a", own("open")), view("a", own("open", "another point")))).toBe("read");       // which the creator didn't read yet
  });
});

describe("texts", () => {
  it("spell out what nobody could see, and leave the rest", () => {
    expect(spell("a\u202eb\u200bc\ufeff")).toBe("a‹U+202E›b‹U+200B›c‹U+FEFF›");
    expect(spell("\u0000\u000b\u001f\u007f\u009f\u2060\u2069\r")).toBe("‹U+0000›‹U+000B›‹U+001F›‹U+007F›‹U+009F›‹U+2060›‹U+2069›‹U+000D›");
    expect(spell("tab\tline\n😀 é𝒳")).toBe("tab\tline\n😀 é𝒳");
    expect(spell("half \ud83d.")).toBe("half ‹U+D83D›.");
  });
  it("spell out the same characters as the server's HIDDEN", () => {
    const py = import.meta.glob<string>("../../../backend/codetortoise/guided/shapes.py", { query: "?raw", import: "default", eager: true });
    const list = /^HIDDEN = "\[(.*)\]"$/m.exec(Object.values(py)[0])![1];
    const norm = (s: string) => s.toLowerCase().replace(/\\x([0-9a-f]{2})/g, "\\u00$1");
    expect(norm(SPELLED)).toBe(norm(list));
  });
  it("show what stands between backticks as code", () => {
    expect(prose("It adds 1 to `errors` and returns `-2`.")).toEqual([
      { text: "It adds 1 to ", code: false }, { text: "errors", code: true }, { text: " and returns ", code: false }, { text: "-2", code: true }, { text: ".", code: false }]);
    expect(prose("a ` b\n` <b>`\u200b`")).toEqual([{ text: "a ` b\n", code: false }, { text: " <b>", code: true }, { text: "\u200b`", code: false }].map((p) => ({ ...p, text: spell(p.text) })));
  });
  it("name a changelist, and where the rest of it is", () => {
    const c = { cl: 104, part: false, elsewhere: [], author_text: "" };
    expect(clName(c)).toBe("CL 104");
    expect(clName({ ...c, part: true, elsewhere: [2] })).toBe("CL 104, part");
  });
});

describe("a line of code", () => {
  const row = (text: string, ...marks: Mark[]): CodeRow => ({ old: 1, new: 1, text, mark: "", cl: null, marks });
  const m = (from: number, to: number, n: number): Mark => ({ from, to, n });
  it("is cut by its marks, each with its number before it", () => {
    expect(lineSegments(row("    return -2;", m(4, 14, 1)), 0)).toEqual([
      { text: "    ", n: null, starts: [] }, { text: "return -2;", n: 1, starts: [1] }]);
    expect(lineSegments(row("plain"), 0)).toEqual([{ text: "plain", n: null, starts: [] }]);
    expect(lineSegments(row(""), 0)).toEqual([]);
  });
  it("shows the innermost of marks that overlap, and starts each once", () => {
    expect(lineSegments(row("return n++;", m(0, 11, 1), m(7, 10, 2)), 0)).toEqual([
      { text: "return ", n: 1, starts: [1] }, { text: "n++", n: 2, starts: [2] }, { text: ";", n: 1, starts: [] }]);
  });
  it("counts in the raw text: what is spelled out moves no mark", () => {
    expect(lineSegments(row("\u202e😀 send(n)", m(4, 11, 0)), 0)).toEqual([
      { text: "‹U+202E›😀 ", n: null, starts: [] }, { text: "send(n)", n: 0, starts: [] }]);
  });
  it("loses the indentation all lines share, marks included", () => {
    const rows = [row("\t  a();", m(0, 5, 1)), row("\t    b();"), row("")];
    expect(lead(rows)).toBe(3);
    expect(lineSegments(rows[0], 3)).toEqual([{ text: "a(", n: 1, starts: [1] }, { text: ");", n: null, starts: [] }]);
    expect(lead([row("\ta"), row("    b")])).toBe(0);
    expect(lead([row("")])).toBe(0);
  });
  it("loses only spaces and tabs: what nobody could see is spelled out at its start too", () => {
    const shown = (...texts: string[]) => { const rows = texts.map((t) => row(t)); return rows.map((r) => lineSegments(r, lead(rows)).map((s) => s.text).join("")); };
    expect(shown("\ufeffif (a)")).toEqual(["‹U+FEFF›if (a)"]);
    expect(shown("\x0c\ufeff")).toEqual(["‹U+000C›‹U+FEFF›"]);
    expect(shown("  \x0ba", "  \x0bb")).toEqual(["‹U+000B›a", "‹U+000B›b"]);
    expect(shown("\x0c", "    a")).toEqual(["‹U+000C›", "    a"]);
  });
  it("has one of four colours, or a neutral one", () => {
    expect([0, 1, 2, 4, 5].map(colorOf)).toEqual(["k0", "k1", "k2", "k4", "k1"]);
  });
});
