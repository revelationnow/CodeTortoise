/** Where the comments of a review's slides belong (spec 2026-12-24-guided-read §5.3): from a line on the page to the changelist that
 * last wrote it, and back. Pure. */
import type { Comment } from "../api";
import { aboutOf, pathOf } from "../changes/changes";
import { cut } from "../lib/anchors";
import { spell } from "./text";
import type { CodeRow, FileAt } from "./types";

export { cut };
type Files = Record<string, FileAt>;
type Anchor = Record<string, unknown>;
type Runs = [number, number, number][];

/** What a line is known by on this page: a removed one by its number before the change, any other by its number after it. */
export const rowKey = (path: string, r: CodeRow): string => (r.new === null || r.mark === "del" ? `${path}|old|${r.old}` : `${path}|new|${r.new}`);

const over = (runs: Runs, line: number, back: boolean): number | null => {
  for (const [m, n, k] of runs) {
    const [from, to] = back ? [n, m] : [m, n];
    if (line >= from && line < from + k) return line - from + to;
  }
  return null;
};

/** What a comment on a line is anchored to: a changed line's belongs to the changelist that last wrote it, by its number in that
 * one's own diff, where the Changes page shows it; an unchanged one's to the file's text. */
export function rowAnchor(path: string, r: CodeRow, files: Files): Anchor {
  const f = files[path], [, side, no] = /\|(old|new)\|(\d+)$/.exec(rowKey(path, r)) as unknown as [string, "old" | "new", string];
  const line = Number(no), base = { path: f?.depot ?? path }, text = cut(r.text);
  if (r.mark && r.cl !== null && f?.cls.includes(r.cl)) {
    const maps = f.maps[r.cl], own = maps ? over(maps[side], line, true) : f.cls.length === 1 ? line : null;
    if (own !== null) return { ...base, cl: r.cl, side, line: own, text };
  }
  return { ...base, side, line, text };
}

/** The line of this page a comment is on, as `rowKey`; null: there is none, as when a later changelist wrote it anew. */
export function lineOf(a: Anchor, files: Files): string | null {
  const depot = a.path ?? a.depot, { cl, side, line } = a;
  const [path, f] = Object.entries(files).find(([, x]) => x.depot === depot) ?? [];
  if (!f || (side !== "new" && side !== "old") || typeof line !== "number") return null;
  if (cl == null) return `${path}|${side}|${line}`;
  if (!f.cls.includes(cl as number)) return null;
  const maps = f.maps[cl as number], at = maps ? over(maps[side], line, false) : f.cls.length === 1 ? line : null;
  return at === null ? null : `${path}|${side}|${at}`;
}

export type Index = Pick<ReadonlyMap<string, { text: string; n: number | null }>, "get" | "has">;

/** The lines of `index` and, of the files whose text is here, every other line, which the diff can open. `n`: the first
 * batch that changes the file. */
export function withFiles(index: Index, files: ReadonlyMap<string, { after: string[]; n: number | null }>): Index {
  const get = (key: string) => {
    const was = index.get(key), m = was ? null : /^(.*)\|new\|(\d+)$/s.exec(key), f = m && files.get(m[1]), text = f?.after[Number(m![2]) - 1];
    return was ?? (text === undefined ? undefined : { text, n: f!.n });
  };
  return { get, has: (key) => get(key) !== undefined };
}

/** The line a comment or a draft is on, if it still says what it said then. */
export function shownLine(a: Anchor, files: Files, index: Index): string | null {
  const key = lineOf(a, files), at = key !== null && index.get(key);
  return !at || (typeof a.text === "string" && a.text !== cut(at.text)) ? null : key;
}

/** What a comment was about, for one shown away from it. */
export function aboutHere(c: Comment): string {
  if (c.anchor_kind === "review") return "on the whole review";
  if (c.anchor_kind === "hidden") return aboutOf(c);
  if (c.anchor_kind === "point") return `on a point: “${spell(String(c.anchor.text ?? ""))}”`;
  return pathOf(c) !== undefined || ["line", "file", "batch", "scene"].includes(c.anchor_kind) ? aboutOf(c) : "made in Explore";
}

/** What a comment on a batch is anchored to. */
export interface Batch { key: string; title: string }
export const batchAnchor = (ch: Batch, text: string): Anchor => ({ key: ch.key, title: cut(ch.title, 1000), text: cut(text) });
/** The topic of a batch that these words begin with, "The issue". A comment goes by it and not by the rest: the batch has the same key only while it says
 * the same, but for a text that its creator had written again. */
export const topicIn = (text: unknown): string => String(text).split(":")[0];
/** The comments on this topic of the batch. */
export const aboutBatch = (ch: Pick<Batch, "key">, text: string) => (c: Comment): boolean =>
  c.anchor_kind === "batch" && c.anchor.key === ch.key && topicIn(c.anchor.text) === topicIn(text);
