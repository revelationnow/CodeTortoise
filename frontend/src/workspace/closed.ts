/** What of a review is its creator's alone (spec 2026-12-27-issue-then-solution §4). Pure. */
import type { Address } from "./address";

const PLACES = new Set(["story", "finding", "walk"]), SECTIONS = new Set(["findings", "stories", "checks"]);

/** Whether an address leads to what the AI or the rules said of the change: a finding, a check, a story, or the lists of them. */
export function isCreators({ place: p, open, check }: Address, hash: string): boolean {
  return PLACES.has(p.kind) || SECTIONS.has(hash) || !!check || (!!open && ("finding" in open || "cause" in open))
    || (p.kind === "index" && p.tab === "findings") || (p.kind === "unknown" && p.path === "/i/checks");
}
