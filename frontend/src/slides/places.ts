/** Where in the review what people say stands (spec 2026-12-27-issue-then-solution §4): a line is told with the issue while it is one of
 * the code before, else with the solution. Pure. */
import type { Comment } from "../api";
import { cut, type Index, lineOf, shownLine } from "../guided/anchors";
import type { Box } from "../lib/drafts";
import type { At } from "./moment";
import { type Spot, stopsOf, topicsOf } from "./order";
import { wordsOf } from "./talked";
import type { Slide, SlidesView } from "./types";

const last = (s: Slide) => Math.max(0, topicsOf(s).length - 1);

/** The batch and topic that show a comment; null: none does. `own`: a draft, whose topic has to say what it said when it was begun. */
export function spotOf(kind: string, anchor: Record<string, unknown>, v: SlidesView, index: Index, own = false): Spot | null {
  if (kind === "line") {
    const key = shownLine(anchor, v.files, index), n = key === null ? null : index.get(key)!.n, s = stopsOf(v).find((b) => b.n === n);
    return s ? { batch: s.n, topic: /\|old\|\d+$/.test(key!) ? 0 : last(s) } : null;
  }
  const s = kind === "batch" ? v.batches.find((b) => b.key === anchor.key) : undefined;
  if (!s) return null;
  const topic = topicsOf(s).findIndex((t) => cut(wordsOf(t)) === anchor.text);
  return topic < 0 && own ? null : { batch: s.n, topic: topic < 0 ? last(s) : topic };
}

/** What everybody in a review may talk about on the slides. The others are what Explore finds and checks, which is the creator's: a kind that is
 * new stays with them until somebody puts it here. */
const FOR_ALL: ReadonlySet<string> = new Set(["line", "file", "review", "batch", "scene"]);
export const mayShow = (root: Comment, role: SlidesView["role"]): boolean => role === "creator" || FOR_ALL.has(root.anchor_kind);

/** What a batch's tab and the overview tell of what was said. `at` null: no batch shows it. */
export interface Placed {
  roots: { root: Comment; at: Spot | null }[];
  /** `own`: something is written in it now. */
  drafts: { box: Box; own: boolean; at: Spot | null }[];
  /** One on the whole review is begun. */
  review: boolean;
}
export const openIn = (p: Placed, batch: number | null) => p.roots.filter(({ root, at }) => !root.resolved && (at?.batch ?? null) === batch).length;
export const unsentIn = (p: Placed, batch: number | null) => p.drafts.filter(({ own, at }) => own && (at?.batch ?? null) === batch).length + Number(batch === null && p.review);

/** The thing a comment is on, where a batch shows it: "uart.c, line 18", "The solution". */
export function thingOf(c: Comment, v: SlidesView): string {
  if (c.anchor_kind !== "line") return String(c.anchor.text ?? "").split(":")[0];
  const [path, side, no] = lineOf(c.anchor, v.files)!.split("|");
  return `${path.split("/").at(-1)}, ${side === "old" ? "old " : ""}line ${no}`;
}
/** The line of a key that `rowKey` made. */
export function lineAt(key: string | null): At | null {
  const m = key && /^(.*)\|(old|new)\|(\d+)$/.exec(key);
  return m ? { path: m[1], side: m[2] === "old" ? "before" : "after", line: Number(m[3]) } : null;
}
/** The comment an address names, or null: "comment-12", and "line-comment-12" from before the slides. */
export const commentOf = (spot: string | undefined): number | null => { const m = /^(?:line-)?comment-(\d+)$/.exec(spot ?? ""); return m && Number(m[1]); };
