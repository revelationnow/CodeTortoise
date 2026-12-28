/** Where the comments of the guided read belong (spec 2026-12-24-guided-read §5.3): from a line on the page to the changelist that
 * last wrote it, and back. Pure. */
import type { Comment } from "../api";
import { aboutOf, pathOf } from "../changes/changes";
import { cut } from "../lib/anchors";
import type { ChapterView, Cite, CodeRow, FileAt, PlaceRow, ReadView } from "./types";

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

function* codeOf(ch: ChapterView): Generator<[string, CodeRow[]]> {
  for (const g of ch.groups) {
    for (const c of g.code) yield [c.path, c.rows];
    for (const s of g.sets) for (const p of s.places) yield [p.path, p.rows];
  }
  for (const d of ch.why.disputes) for (const c of d.code) yield [c.path, c.rows];
  for (const f of ch.changes) for (const h of f.hunks) yield [f.path, h.rows];
  for (const s of ch.loose) for (const p of s.places) yield [p.path, p.rows];
}

/** Every line the page can show, with the first batch that does; null: it is in none. */
export function indexRows(v: ReadView): Index {
  const out = new Map<string, { text: string; n: number | null }>();
  const add = (n: number | null, path: string, rows: CodeRow[]) => {
    for (const r of rows) if (!out.has(rowKey(path, r))) out.set(rowKey(path, r), { text: r.text, n });
  };
  for (const ch of v.chapters) for (const [path, rows] of codeOf(ch)) add(ch.n, path, rows);
  for (const ch of v.unlisted) for (const [path, rows] of codeOf(ch)) add(null, path, rows);
  for (const f of v.stray) for (const h of f.hunks) add(null, f.path, h.rows);
  return out;
}

/** The lines of `index` and, of the files whose text is here, every other line: "All changes in this batch" opens them. `n`: the first
 * batch that changes the file. */
export function withFiles(index: Index, files: ReadonlyMap<string, { after: string[]; n: number | null }>): Index {
  const get = (key: string) => {
    const was = index.get(key), m = was ? null : /^(.*)\|new\|(\d+)$/s.exec(key), f = m && files.get(m[1]), text = f?.after[Number(m![2]) - 1];
    return was ?? (text === undefined ? undefined : { text, n: f!.n });
  };
  return { get, has: (key) => get(key) !== undefined };
}

/** The changed lines of each file, of all batches, and the first batch that has any; null: none does. */
export function changedIn(v: ReadView): Map<string, { rows: CodeRow[]; n: number | null }> {
  const out = new Map<string, { rows: CodeRow[]; n: number | null }>();
  for (const [n, files] of [...v.chapters.map((c) => [c.n, c.changes] as const), [null, [...v.stray, ...v.unlisted.flatMap((c) => c.changes)]] as const])
    for (const f of files) {
      if (!out.has(f.path)) out.set(f.path, { rows: [], n });
      out.get(f.path)!.rows.push(...f.hunks.flatMap((h) => h.rows));
    }
  return out;
}

/** The line a comment or a draft is on, if it still says what it said then. */
export function shownLine(a: Anchor, files: Files, index: Index): string | null {
  const key = lineOf(a, files), at = key !== null && index.get(key);
  return !at || (typeof a.text === "string" && a.text !== cut(at.text)) ? null : key;
}

/** Where the page shows a comment; null: only at its end. */
export function placeOf(c: Comment, v: ReadView, index: Index): { n: number | null } | null {
  if (c.anchor_kind === "line") {
    const key = shownLine(c.anchor, v.files, index);
    return key === null ? null : { n: index.get(key)!.n };
  }
  if (c.anchor_kind !== "batch") return null;
  const ch = v.chapters.find((x) => x.key === c.anchor.key);
  return ch ? { n: ch.n } : null;
}

/** What a comment was about, for one shown at the end of the page. */
export function aboutHere(c: Comment): string {
  if (c.anchor_kind === "review") return "on the whole review";
  return pathOf(c) !== undefined || ["line", "file", "batch", "scene"].includes(c.anchor_kind) ? aboutOf(c) : "made in Explore";
}

export const batchAnchor = (ch: Pick<ChapterView, "key" | "title">, text: string): Anchor => ({ key: ch.key, title: cut(ch.title, 1000), text: cut(text) });
/** The comments on these words of the batch; "": on the batch itself. */
export const aboutBatch = (ch: Pick<ChapterView, "key">, text: string) => (c: Comment): boolean =>
  c.anchor_kind === "batch" && c.anchor.key === ch.key && c.anchor.text === cut(text);

/** The line a question cites, where the chapter shows it. */
export function findRow(ch: ChapterView, cite: Cite | null): { path: string; row: CodeRow } | null {
  if (!cite) return null;
  let near: { path: string; row: CodeRow } | null = null;
  for (const [path, rows] of codeOf(ch)) {
    if (path !== cite.path) continue;
    for (const row of rows) {
      if (cite.side === "after" ? row.new === cite.line : row.old === cite.line && row.mark === "del") return { path, row };
      if (cite.side === "before" && row.old === cite.line) near ??= { path, row };
    }
  }
  return near;
}

/** The line a comment on a place goes on: the one it marks. */
export function rowOf(p: PlaceRow): { path: string; row: CodeRow } | null {
  const row = p.rows.find((r) => r.marks.length) ?? p.rows.find((r) => r.new !== null && r.new === p.line) ?? p.rows[0];
  return row ? { path: p.path, row } : null;
}
export const placesOf = (ch: ChapterView): PlaceRow[] => ch.groups.flatMap((g) => g.sets).flatMap((s) => s.places);

/** What people ask the author about a place, a question or a contradicted message that an address names, "place-2", and the line such a comment goes on; `row`
 * null: on the batch. */
export function askOf(ch: ChapterView, at: string): { text: string; start: string; row: { path: string; row: CodeRow } | null } | null {
  const q = ch.questions.find((x) => x.at === at), p = q ? undefined : placesOf(ch).find((x) => x.at === at && asksAt(x));
  if (q) return { text: q.text, start: q.text, row: findRow(ch, q.cites) };
  const d = ch.why.disputes.find((x) => x.at === at);
  if (d) return { text: d.text, start: d.text, row: null };
  return p ? { text: p.text, start: `${p.text} Is that meant?`.trim(), row: rowOf(p) } : null;
}

/** Whether the author can be asked about a place: where the change does harm, or nobody can tell. */
export const asksAt = (p: PlaceRow): boolean => p.verdict === "side_effect" || p.verdict === "unclear";

export const WHY = "Why this change exists";
/** The words of a chapter under which the page draws comments, as those keep them: what isn't here is listed at its foot. */
export function spoken(ch: ChapterView): Set<string> {
  const { reasons, open, disputes } = ch.why, asked = open.flatMap((g) => g.asked.map((a) => a.text));
  const why = asked.length ? asked : open.some((g) => g.asked_in.length) ? [] : reasons.length ? [WHY] : [noReason(ch)];
  const places = placesOf(ch).filter(asksAt).map((p) => p.text);
  return new Set([...why, ...disputes.map((d) => d.text), ...ch.questions.map((q) => q.text), ...places].filter(Boolean).map((t) => cut(t)));
}
/** What a chapter says of the reasons it doesn't have; "": nothing. */
export const noReason = (ch: ChapterView): string => ch.why.open.map((g) => g.text).filter(Boolean).join(" ");
