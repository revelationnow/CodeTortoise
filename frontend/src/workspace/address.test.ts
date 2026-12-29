import { describe, expect, it } from "vitest";
import { type Address, at, href, placeKey, readAddress, samePlace } from "./address";

const q = (s: string) => new URLSearchParams(s);

describe("readAddress", () => {
  it("reads a cause and its place, a story's tab, and an old Graph tab", () => {
    expect(readAddress("/s/S1", q("open=cause:c0123456789&at=3")).open).toEqual({ cause: "c0123456789", at: 3 });
    expect(readAddress("", q("open=cause:c01&at=0")).open).toEqual({ cause: "c01", at: 1 });
    expect(readAddress("", q("open=cause:")).open).toBeNull();
    expect(readAddress("/s/S1", q("sec=where")).sec).toBe("where");
    expect(readAddress("/s/S1", q("sec=nowhere")).sec).toBeUndefined();
    expect(readAddress("", q("sec=where")).sec).toBeUndefined();          // only a story has tabs
    expect(readAddress("/s/S1", q("sec=graph")).place).toEqual({ kind: "story", sid: "S1", view: "graph" });
  });

  it("reads each kind of place", () => {
    expect(readAddress("", q("")).place).toEqual({ kind: "whole" });
    expect(readAddress("", q("view=graph")).place).toEqual({ kind: "whole", view: "graph" });
    expect(readAddress("/s/S1", q("")).place).toEqual({ kind: "story", sid: "S1", view: "steps" });
    expect(readAddress("/s/S1", q("view=graph")).place).toEqual({ kind: "story", sid: "S1", view: "graph" });
    expect(readAddress("/f/F2", q("")).place).toEqual({ kind: "finding", fid: "F2" });
    expect(readAddress("/cl/101", q("")).place).toEqual({ kind: "cl", cl: 101 });
    expect(readAddress("/c/C3/", q("")).place).toEqual({ kind: "cluster", cid: "C3" });
  });

  it("reads the flow, what the detail panel shows and its tab", () => {
    const a = readAddress("/s/S1", q("view=graph&flow=2&open=N9&tab=neighbours"));
    expect([a.flow, a.open, a.tab]).toEqual([2, { node: "N9" }, "neighbours"]);
    expect(readAddress("", q("open=file://fixture/driver/uart.c:17")).open).toEqual({ file: "//fixture/driver/uart.c", line: 17 });
    expect(readAddress("", q("open=file://fixture/driver/uart.c")).open).toEqual({ file: "//fixture/driver/uart.c", line: null });
    expect(readAddress("", q("open=file://d/a.c:0")).open).toEqual({ file: "//d/a.c", line: null });   // lines start at 1
    expect(readAddress("/cl/101", q("open=file://d/a.c:4&cl=all")).open).toEqual({ file: "//d/a.c", line: 4, all: true });
  });

  it("falls back on anything it cannot read", () => {
    const a = readAddress("/nowhere/x", q("flow=0&tab=sideways&view=map&open=file:"));
    expect(a).toEqual({ place: { kind: "unknown", path: "/nowhere/x" }, flow: null, open: null, tab: "diff" });
    expect(readAddress("/cl/abc", q("")).place).toEqual({ kind: "unknown", path: "/cl/abc" });
  });
});

describe("href", () => {
  it("writes a cause and a story's tab, and round-trips them", () => {
    const a = at({ kind: "story", sid: "S1", view: "steps" }, { open: { cause: "c01", at: 3 }, sec: "paths" });
    expect(href("/r/7", a)).toBe("/r/7/s/S1?open=cause%3Ac01&at=3&sec=paths");
    const back = readAddress("/s/S1", new URLSearchParams(href("/r/7", a).split("?")[1]));
    expect([back.open, back.sec]).toEqual([{ cause: "c01", at: 3 }, "paths"]);
    expect(href("/r/7", at({ kind: "story", sid: "S1", view: "graph" }, { sec: "paths" }))).toBe("/r/7/s/S1?view=graph");
  });

  it("writes an address back, leaving out defaults", () => {
    const a: Address = { place: { kind: "story", sid: "S1", view: "graph" }, flow: 2, open: { node: "N9" }, tab: "neighbours" };
    expect(href("/w/7", a)).toBe("/w/7/s/S1?view=graph&flow=2&open=N9&tab=neighbours");
    expect(href("/w/7", { place: { kind: "whole" }, flow: null, open: null, tab: "diff" })).toBe("/w/7");
    expect(href("/w/7", { place: { kind: "cl", cl: 101 }, flow: null, open: { file: "//d/a.c", line: 4 }, tab: "diff" }))
      .toBe("/w/7/cl/101?open=file%3A%2F%2Fd%2Fa.c%3A4");
    expect(href("/w/7", { place: { kind: "cl", cl: 101 }, flow: null, open: { file: "//d/a.c", line: 4, all: true }, tab: "diff" }))
      .toBe("/w/7/cl/101?open=file%3A%2F%2Fd%2Fa.c%3A4&cl=all");       // in all CLs, whatever the page's CL
  });

  it("names the CL a file opened in from a page that is about no CL (Index › CLs)", () => {
    const a: Address = { place: { kind: "index", tab: "cls" }, flow: null, open: { file: "//d/a.c", line: null, cl: 102 }, tab: "diff" };
    expect(href("/w/7", a)).toBe("/w/7/i/cls?open=file%3A%2F%2Fd%2Fa.c&cl=102");
    expect(readAddress("/i/cls", new URLSearchParams("open=file://d/a.c&cl=102"))).toEqual(a);
    expect(readAddress("/i/cls", new URLSearchParams("open=file://d/a.c&cl=0")).open).toEqual({ file: "//d/a.c", line: null });
    expect(readAddress("/i/cls", new URLSearchParams("open=N3&cl=102")).open).toEqual({ node: "N3" });
  });

  it("round-trips every place", () => {
    for (const [path, view] of [["", ""], ["", "graph"], ["/s/S2", "graph"], ["/f/F1", ""], ["/cl/102", ""], ["/c/C1", ""]]) {
      const a = readAddress(path, q(`flow=3&open=file://d/x.h&view=${view}`));
      const [p, s] = href("/r/1", a).slice("/r/1".length).split("?");
      expect(readAddress(p, q(s ?? ""))).toEqual(a);
    }
  });
});

describe("a story lit on a map", () => {
  it("rides on the whole graph and a part, and nowhere else", () => {
    const q = (s: string) => new URLSearchParams(s);
    expect(readAddress("/", q("view=graph&story=S2")).story).toBe("S2");
    expect(href("/r/7", { place: { kind: "whole", view: "graph" }, flow: null, open: null, tab: "diff", story: "S2" })).toBe("/r/7?view=graph&story=S2");
    expect(href("/r/7", { place: { kind: "cluster", cid: "C1" }, flow: null, open: null, tab: "diff", story: "S2" })).toBe("/r/7/c/C1?story=S2");
    expect(href("/r/7", { place: { kind: "story", sid: "S2", view: "steps" }, flow: null, open: null, tab: "diff", story: "S2" })).toBe("/r/7/s/S2");
  });
});

describe("places", () => {
  it("have a key per item and compare by item, not view", () => {
    expect(placeKey({ kind: "story", sid: "S1", view: "graph" })).toBe("s:S1");
    expect(placeKey({ kind: "whole" })).toBe("whole");
    expect(placeKey({ kind: "whole", view: "graph" })).toBe("whole");
    expect(samePlace({ kind: "story", sid: "S1", view: "graph" }, { kind: "story", sid: "S1", view: "steps" })).toBe(true);
    expect(samePlace({ kind: "finding", fid: "F1" }, { kind: "finding", fid: "F2" })).toBe(false);
  });
});

describe("the Index and lit checks", () => {
  it("reads and writes the Index's tabs", () => {
    expect(readAddress("/i/map", q("")).place).toEqual({ kind: "index", tab: "map" });
    expect(readAddress("/i/cls", q("")).place).toEqual({ kind: "index", tab: "cls" });
    expect(readAddress("/i/elsewhere", q("")).place).toEqual({ kind: "unknown", path: "/i/elsewhere" });
    expect(href("/r/7", at({ kind: "index", tab: "cls" }))).toBe("/r/7/i/cls");
    expect(placeKey({ kind: "index", tab: "files" })).toBe("i:files");
  });

  it("carries the finding whose row to light, and asks for a finding's own page", () => {
    expect(readAddress("/s/S1", q("check=F2")).check).toBe("F2");
    expect(href("/r/7", at({ kind: "story", sid: "S1", view: "steps" }, { check: "F2" }))).toBe("/r/7/s/S1?check=F2");
    expect(readAddress("/f/F2", q("details=1")).details).toBe(true);
    expect(href("/r/7", at({ kind: "finding", fid: "F2" }, { details: true }))).toBe("/r/7/f/F2?details=1");
    expect(readAddress("/f/F2", q("")).details).toBeUndefined();
  });
});

describe("a finding in the panel", () => {
  it("reads and writes ?open=finding:F4", () => {
    const a = readAddress("/s/S1", q("open=finding:F4"));
    expect(a.open).toEqual({ finding: "F4" });
    expect(href("/r/7", a)).toBe("/r/7/s/S1?open=finding%3AF4");
    expect(readAddress("/s/S1", new URLSearchParams(href("/r/7", a).split("?")[1])).open).toEqual({ finding: "F4" });
  });

  it("reads an empty finding as nothing open", () => {
    expect(readAddress("", q("open=finding:")).open).toBeNull();
  });
});

describe("the findings index's filters", () => {
  it("reads and writes ?sev= and ?status= on the findings tab, after the panel's item", () => {
    const a = readAddress("/i/findings", q("sev=high&status=ack&open=finding:F2"));
    expect([a.sev, a.status]).toEqual(["high", "ack"]);
    expect(href("/r/7", a)).toBe("/r/7/i/findings?open=finding%3AF2&sev=high&status=ack");
  });

  it("ignores filter values it does not know, and writes them only on the findings tab", () => {
    const a = readAddress("/i/findings", q("sev=critical&status=closed"));
    expect([a.sev ?? null, a.status ?? null]).toEqual([null, null]);
    expect(readAddress("/i/files", q("sev=high")).sev ?? null).toBeNull();
    expect(href("/r/7", { ...at({ kind: "index", tab: "files" }), sev: "high" })).toBe("/r/7/i/files");
  });
});

describe("a walk-through", () => {
  it("is a place of its own, with the step it opens at", () => {
    const a = readAddress("/walk/W1", q("step=4"));
    expect([a.place, a.step]).toEqual([{ kind: "walk", wid: "W1" }, 4]);
    expect(href("/r/7", a)).toBe("/r/7/walk/W1?step=4");
    const [path, query] = href("/r/7", a).slice("/r/7".length).split("?");
    expect(readAddress(path, q(query)).step).toBe(4);
    for (const bad of ["step=0", "step=2.5", "step=x", "step=-1"]) expect(readAddress("/walk/W1", q(bad)).step).toBeUndefined();
    expect(readAddress("/s/S1", q("step=4")).step).toBeUndefined();                  // only a walk-through has steps
    expect(href("/r/7", at({ kind: "story", sid: "S1", view: "steps" }, { step: 4 }))).toBe("/r/7/s/S1");
    expect(readAddress("/walk/W1/x", q("")).place).toEqual({ kind: "unknown", path: "/walk/W1/x" });
    expect(placeKey({ kind: "walk", wid: "W1" })).toBe("w:W1");
  });
});

describe("a review with a guided read (spec 2026-12-24-guided-read §3, §5.5)", () => {
  const G = "guided" as const;
  const read = (path: string, s = "", hash = "") => readAddress(path, q(s), G, hash).place;

  it("opens on the read, at a batch where the address names one", () => {
    expect(read("")).toEqual({ kind: "guided" });
    expect(read("/b/3")).toEqual({ kind: "guided", batch: 3 });
    expect(read("/b/3", "", "solution")).toEqual({ kind: "guided", batch: 3, spot: "solution" });
    expect(href("/r/7", at({ kind: "guided", batch: 3, spot: "solution" }), G)).toBe("/r/7/b/3#solution");
    expect(read("", "", "solution")).toEqual({ kind: "guided" });
    expect(read("/b/0")).toEqual({ kind: "guided", batch: 0 });                     // the page says that there is none
    for (const old of ["place-2", "question-1", "also-3", "also-group-1", "dispute-1", "line-question-1"])          // from the page before the slides
      expect(read("/b/1", "", old), old).toEqual({ kind: "guided", batch: 1 });
    for (const old of ["unjudged-1", "batches", "place-2"]) expect(read("", "", old), old).toEqual({ kind: "guided" });
    expect(read("/b/1", "", "comment-12")).toEqual({ kind: "guided", batch: 1, spot: "comment-12" });
    expect(read("", "", "comment-12")).toEqual({ kind: "guided", spot: "comment-12" });      // one at the end of the page
    expect(href("/r/7", at({ kind: "guided", spot: "comment-12" }), G)).toBe("/r/7#comment-12");
    expect(read("/b/1", "", "x")).toEqual({ kind: "guided", batch: 1 });
    expect(href("/r/7", at({ kind: "guided", batch: 1, spot: "comment-2" }), G)).toBe("/r/7/b/1#comment-2");
    expect(href("/r/7", at({ kind: "guided", batch: 0 }), G)).toBe("/r/7/b/0");
    for (const bad of ["/b/x", "/b/1.5", "/b/2/3", "/b"]) expect(read(bad)).toEqual({ kind: "unknown", path: bad });
    expect(href("/r/7", at({ kind: "guided" }), G)).toBe("/r/7");
    expect(href("/r/7", at({ kind: "guided", batch: 3 }), G)).toBe("/r/7/b/3");
    expect(placeKey({ kind: "guided", batch: 3 })).toBe("guided");
  });

  it("has its changes at /changes, or at a file and the changelist it is shown in", () => {
    expect(read("/changes")).toEqual({ kind: "guided", changes: true });
    expect(read("", "file=%2F%2Fd%2Fa.c&cl=7")).toEqual({ kind: "guided", changes: true });
    expect(href("/r/7", at({ kind: "guided", changes: true }), G)).toBe("/r/7/changes");
    expect(readAddress("/changes", q("")).place).toEqual({ kind: "whole" });
  });

  it("leads to a comment by its older address too, and to the list of comments", () => {
    expect(read("/b/4", "", "line-comment-12")).toEqual({ kind: "guided", batch: 4, spot: "line-comment-12" });
    expect(read("", "", "comments")).toEqual({ kind: "guided", spot: "comments" });
    expect(read("/b/4", "", "comments")).toEqual({ kind: "guided", batch: 4 });
  });

  it("names the side of the page, and a point or the places that no point holds", () => {
    expect(read("/b/2", "side=points", "more")).toEqual({ kind: "guided", batch: 2, side: "points", spot: "more" });
    expect(read("", "side=reviewers")).toEqual({ kind: "guided", side: "reviewers" });
    expect(read("/b/2", "", "point-0123456789abcdef0123")).toEqual({ kind: "guided", batch: 2, spot: "point-0123456789abcdef0123" });
    expect(read("", "side=else")).toEqual({ kind: "guided" });
    expect(href("/r/7", at({ kind: "guided", batch: 2, side: "reviewers", spot: "solution" }), G)).toBe("/r/7/b/2?side=reviewers#solution");
  });

  it("has the whole change at /explore", () => {
    expect(read("/explore")).toEqual({ kind: "whole" });
    expect(read("/explore", "view=graph")).toEqual({ kind: "whole", view: "graph" });
    expect(href("/r/7", at({ kind: "whole" }), G)).toBe("/r/7/explore");
    expect(href("/r/7", at({ kind: "whole", view: "graph" }, { flow: 2 }), G)).toBe("/r/7/explore?view=graph&flow=2");
    expect(href("/r/7", at({ kind: "whole" }))).toBe("/r/7");                       // a review without one: as before
    expect(readAddress("/explore", q("")).place).toEqual({ kind: "whole" });
    expect(readAddress("/b/3", q("")).place).toEqual({ kind: "whole" });            // a batch of a read that is gone
  });

  it("opens Explore for an address from before", () => {
    expect(read("", "view=graph")).toEqual({ kind: "whole", view: "graph" });
    for (const old of ["open=file://d/a.c:4", "open=cause:c01&at=2", "node=N3", "flow=2", "check=F2", "story=S1", "tab=graph", "x=1", "file=//d/a.c"])
      expect(read("", old), old).toEqual({ kind: "whole" });
    for (const old of ["map", "checks", "findings", "changeset", "files", "stories"]) expect(read("", "", old), old).toEqual({ kind: "whole" });
    expect(read("", "", "elsewhere")).toEqual({ kind: "guided" });
    for (const path of ["/s/S1", "/f/F2", "/cl/101", "/c/C1", "/walk/W1", "/i/cls", "/board"])
      expect(read(path)).toEqual(readAddress(path, q("")).place);
  });
});
