import { describe, expect, it } from "vitest";
import type { Comment } from "../api";
import { lineAnchor, onLine } from "./anchors";

const c = (anchor: Record<string, unknown>) => ({ id: 1, parent_id: null, anchor_kind: "line", anchor } as Comment);

describe("line anchors", () => {
  it("match the new shape and M1's cumulative-diff shape", () => {
    expect(onLine(c(lineAnchor("//d/a.c", "new", 3)), "//d/a.c", "new", 3)).toBe(true);
    expect(onLine(c({ depot: "//d/a.c", cl: null, side: "new", line: 3 }), "//d/a.c", "new", 3)).toBe(true);
    expect(onLine(c({ depot: "//d/a.c", cl: 101, side: "new", line: 3 }), "//d/a.c", "new", 3)).toBe(false);
    expect(onLine(c({ depot: "//d/a.c", cl: 101, side: "new", line: 3 }), "//d/a.c", "new", 3, 101)).toBe(true);
    expect(onLine(c(lineAnchor("//d/a.c", "old", 3)), "//d/a.c", "new", 3)).toBe(false);
  });

  it("with all CLs together, the last CL's new side and the first's old side are the diff's own", () => {
    const at = (side: "new" | "old", cl: number | undefined, view: number | null = null, cls = [103, 104, 105]) =>
      onLine(c(lineAnchor("//d/a.c", side, 3, cl)), "//d/a.c", side, 3, view, cls);
    expect([103, 104, 105, 999, undefined].map((n) => at("new", n))).toEqual([false, false, true, false, true]);
    expect([103, 104, 105, 999, undefined].map((n) => at("old", n))).toEqual([true, false, false, false, true]);
    expect([at("new", 101, null, [101]), at("old", 101, null, [101])]).toEqual([true, true]);
    expect([at("new", 105, 104), at("new", undefined, 105)]).toEqual([false, false]);       // one CL's diff has its own alone
  });
});
