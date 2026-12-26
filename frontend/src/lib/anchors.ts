import type { Comment } from "../api";

/** Line comment anchor (spec §4.5): depot path, side of the diff, line number on that side. */
export const lineAnchor = (path: string, side: "new" | "old", line: number, cl?: number | null) =>
  cl == null ? { path, side, line } : { path, cl, side, line };

/** `text` as the server takes it: no longer than `n`, and no half of a character. */
export const cut = (text: string, n = 4000): string =>
  text.slice(0, n).replace(/[\ud800-\udbff]$/, (c) => (text.length > n ? "" : c)).replace(/[\ud800-\udfff]/gu, "\ufffd");

const NO_CLS: number[] = [];

/** The CL whose own diff has the same text as one side of the diff of all `cls` together: the last one's new side, the
 * first one's old side. */
export const textCl = (cls: number[], side: "new" | "old"): number => (side === "new" ? Math.max(...cls) : Math.min(...cls));

/** Is a line comment part of the diff in view: `cl`'s own, or that of all the file's CLs (`cls`) together when null?
 * Together, a comment made on one CL's diff is too where that CL's text is the diff's (`textCl`). */
export function onDiff(c: Comment, cl: number | null, cls: number[] = NO_CLS): boolean {
  const made = (c.anchor.cl as number | null | undefined) ?? null;
  return made === cl || (cl === null && cls.length > 0 && (c.anchor.side === "new" || c.anchor.side === "old") && made === textCl(cls, c.anchor.side));
}

/** Does a root comment sit on this line of the diff in view (`onDiff`)? Reads both the current shape and M1's {depot, cl, side, line}
 * (M1 comments made on the cumulative diff have cl null). */
export function onLine(c: Comment, path: string, side: "new" | "old", line: number, cl: number | null = null, cls: number[] = NO_CLS): boolean {
  if (c.anchor_kind !== "line" || c.anchor.side !== side || c.anchor.line !== line) return false;
  const p = (c.anchor.path ?? c.anchor.depot) as string | undefined;
  return p === path && onDiff(c, cl, cls);
}
