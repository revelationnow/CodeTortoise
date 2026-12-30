/** The review header's ⋯ menu (spec 2026-10-25-review-ui-redesign §2.2): what moved out of the header row. */
export type MenuId = "changes" | "explore" | "swarm" | "drift" | "notes" | "ai" | "help" | "keys" | "context" | "rerun" | "fresh" | "unshare";
/** `checked` is set on a checkbox item (the single-key shortcuts switch), whether it is on; a plain item leaves it out. `keys`: what stands under it. */
export interface MenuItem { id: MenuId; label: string; checked?: boolean; keys?: readonly (readonly [string, string])[] }
/** What the single keys do, on the slides and in Explore: it is read where they are switched on. */
const ON_SLIDES = [["← →", "Back and Next"], ["Space", "plays or pauses"], ["J K", "next step, step before"], ["C", "comments on the line"]] as const;
const IN_EXPLORE = [["J K", "next row, row before"], ["F", "looks fine, and on to the next"]] as const;
export interface MenuState {
  drift: number;                                  // workspace drift lines (warnings)
  notes: { failed: number; degraded: number };    // stages that failed or degraded
  ai: { used: number; budget: number } | null;    // null: no AI configured
  reading: boolean;                               // the review has a reading, and it is for them
  context: boolean;                               // it was run since there is a design context
  keys: boolean;                                  // the single-key shortcuts are on
  owner: boolean;
  shared: boolean;                                // reviewers have the review
  ready: boolean;
  strong: boolean;                                // a strong model is configured
  slides: boolean;                                // the slides' menu; false: Explore's
}

/** The items, each only when it applies, in the spec's order. */
export function menuItems(m: MenuState): MenuItem[] {
  const out: MenuItem[] = [], notes = m.notes.failed + m.notes.degraded;
  if (m.slides) out.push({ id: "changes", label: "Changes" }, { id: "explore", label: "Explore all code" }, { id: "swarm", label: "Swarm…" });
  if (m.drift > 0) out.push({ id: "drift", label: `Workspace drift · ${m.drift}` });
  if (notes > 0) out.push({ id: "notes", label: `Notes on the analysis · ${notes}` });
  if (m.ai) out.push({ id: "ai", label: `AI calls used · ${m.ai.used} of ${m.ai.budget}` });
  if (!m.slides && m.reading) out.push({ id: "help", label: "How to read this page" });
  if (m.slides || m.reading) {
    out.push({ id: "keys", label: "Single-key shortcuts", checked: m.keys, keys: m.slides ? ON_SLIDES : IN_EXPLORE });
  }
  if (m.context) {
    out.push({ id: "context", label: "Design context…" });       // the owner edits it, anyone else reads it (spec 2026-11-02 §8)
  }
  if (m.owner && m.ready) out.push({ id: "rerun", label: "Re-run" });
  if (!m.slides && m.owner && m.ready && m.strong) out.push({ id: "fresh", label: "Re-run stories, fresh" });
  if (m.owner && m.shared) out.push({ id: "unshare", label: "Stop sharing…" });
  return out;
}

/** What the amber dot on ⋯ is for, said in the button's name; null when nothing needs attention (a degraded stage
 * alone does not light it). */
export function menuAttention(m: MenuState): string | null {
  const why: string[] = [];
  if (m.drift > 0) why.push("workspace drift");
  if (m.notes.failed > 0) why.push("a stage failed");
  return why.length ? why.join(", ") : null;
}
