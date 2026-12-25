/** Where a file's line threads are when the full review shows it, for all CLs together or for one: under a line, or, so
 * that none is lost, named beside the changelist picker or listed under the diff. Pure, so it is tested without the panel. */
import type { Comment } from "../api";
import type { Line } from "../board/codeRows";
import { type Listed, lineAbout, offDiff, pathOf, threadRows } from "../changes/changes";
import { onDiff } from "../lib/anchors";

/** The threads another view of the file holds: one CL's, or all CLs' (null). */
export interface Others { cl: number | null; roots: Comment[] }

/** `rows`: the lines (indices) with a thread, never folded. `others`: the threads that show where the picker's CL is
 * another. `off`: those no line of this diff can hold, each with the line it was on. */
export function fileThreads(comments: Comment[], path: string, cls: number[], cl: number | null, lines: Line[], mode: "unified" | "split"):
  { rows: Set<number>; others: Others[]; off: Listed[] } {
  const roots = comments.filter((c) => c.parent_id === null && c.anchor_kind === "line" && pathOf(c) === path);
  const made = (c: Comment) => (c.anchor.cl ?? null) as number | null;
  const home = (c: Comment) => (cls.includes(made(c)!) ? made(c) : null);          // a CL that no longer has the file has no view
  const here = roots.filter((c) => onDiff(c, cl, cls));
  const lost = new Set(offDiff(here, lines, mode).map((o) => o.root));
  const away = roots.filter((c) => lost.has(c) || !here.includes(c));
  const views = [null, ...[...cls].sort((a, b) => a - b)].filter((v) => v !== cl);
  return {
    rows: threadRows(here, lines),
    others: views.map((v) => ({ cl: v, roots: away.filter((c) => home(c) === v) })).filter((o) => o.roots.length > 0),
    off: away.filter((c) => home(c) === cl)
      .map((root) => ({ root, about: `${lineAbout(root)}${home(root) === made(root) ? "" : ` of CL ${made(root)}`}` })),
  };
}

/** "2 comments on CL 104's diff". */
export function othersText({ cl, roots }: Others): string {
  return `${roots.length} comment${roots.length === 1 ? "" : "s"} on ${cl === null ? "all CLs'" : `CL ${cl}'s`} diff`;
}
