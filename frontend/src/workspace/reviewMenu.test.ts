import { describe, expect, it } from "vitest";
import { menuAttention, menuItems, type MenuState } from "./reviewMenu";

const state = (over: Partial<MenuState> = {}): MenuState => ({
  drift: 0, notes: { failed: 0, degraded: 0 }, ai: null, reading: true, context: true, keys: true, owner: true, shared: false, ready: true, strong: false, slides: false, ...over });

describe("the review menu", () => {
  it("lists what moved out of the header, each only when it applies, in order", () => {
    expect(menuItems(state({ drift: 18, notes: { failed: 1, degraded: 2 }, ai: { used: 6, budget: 200 }, strong: true }))
      .map((i) => i.label)).toEqual(["Workspace drift · 18", "Notes on the analysis · 3", "AI calls used · 6 of 200",
                                     "How to read this page", "Single-key shortcuts", "Design context…", "Re-run",
                                     "Re-run stories, fresh"]);
  });
  it("leaves out the AI line without an AI and the help without a reading", () => {
    expect(menuItems(state({ reading: false, context: false })).map((i) => i.id)).toEqual(["rerun"]);
  });
  it("holds on the slides what is about the review, with Swarm and the ways to the other pages, and nothing of Explore's", () => {
    const m = state({ slides: true, reading: false, drift: 3, notes: { failed: 1, degraded: 0 }, ai: { used: 6, budget: 200 }, strong: true });
    expect(menuItems(m).map((i) => i.label)).toEqual(["Changes", "Explore all code", "Swarm…", "Workspace drift · 3", "Notes on the analysis · 1", "AI calls used · 6 of 200",
      "Single-key shortcuts", "Design context…", "Re-run"]);
    expect(menuAttention(m)).toBe("workspace drift, a stage failed");
    expect(menuItems({ ...m, owner: false, drift: 0, notes: { failed: 0, degraded: 0 }, ai: null }).map((i) => i.id)).toEqual(["changes", "explore", "swarm", "keys", "context"]);
  });

  it("offers Re-run to the owner of a finished review only, and fresh stories only with a strong model", () => {
    expect(menuItems(state({ owner: false, strong: true })).map((i) => i.id)).toEqual(["help", "keys", "context"]);
    expect(menuItems(state({ ready: false, strong: true })).map((i) => i.id)).toEqual(["help", "keys", "context"]);
    expect(menuItems(state()).map((i) => i.id)).toEqual(["help", "keys", "context", "rerun"]);
  });
  it("lets the creator alone stop sharing, while the review is shared", () => {
    const last = (over: Partial<MenuState>) => menuItems(state({ slides: true, ...over })).at(-1)!.label;
    expect([last({ shared: true }), last({}), last({ shared: true, owner: false })]).toEqual(["Stop sharing…", "Re-run", "Design context…"]);
    expect(menuItems(state({ shared: true, ready: false })).at(-1)!.id).toBe("unshare");         // also while it is being run
  });
  it("offers the single-key shortcuts switch to anyone with a reading, right after the help, and says whether it is on", () => {
    expect(menuItems(state()).find((i) => i.id === "keys")).toMatchObject({ id: "keys", label: "Single-key shortcuts", checked: true });
    expect(menuItems(state({ keys: false })).find((i) => i.id === "keys")).toMatchObject({ id: "keys", label: "Single-key shortcuts", checked: false });
    const listed = (slides: boolean) => menuItems(state({ slides })).find((i) => i.id === "keys")!.keys!.map(([key]) => key);      // what they are stands under it
    expect([listed(true), listed(false)]).toEqual([["← →", "Space", "J K", "C"], ["J K", "F"]]);
    const ids = menuItems(state({ strong: true, drift: 1 })).map((i) => i.id);
    expect(ids.indexOf("keys")).toBe(ids.indexOf("help") + 1);
    expect(menuItems(state({ owner: false, ready: false })).map((i) => i.id)).toEqual(["help", "keys", "context"]);
    expect(menuItems(state({ reading: false, context: false })).map((i) => i.id)).not.toContain("keys");
    expect(menuItems(state()).filter((i) => i.id !== "keys").map((i) => i.checked)).toEqual([undefined, undefined, undefined]);   // a plain item is no checkbox
  });
  it("lights the dot for drift or a failed stage, not for a degraded one, and says why", () => {
    expect(menuAttention(state())).toBeNull();
    expect(menuAttention(state({ notes: { failed: 0, degraded: 2 } }))).toBeNull();
    expect(menuAttention(state({ drift: 3 }))).toBe("workspace drift");
    expect(menuAttention(state({ drift: 3, notes: { failed: 1, degraded: 0 } }))).toBe("workspace drift, a stage failed");
  });
});
