/** The read's raw texts as the page shows them (backend/codetortoise/guided/shapes.py). Pure, and never HTML. */
import type { ClRow, CodeRow } from "./types";

/** Characters nobody could see, or that reorder a line as it is read: `HIDDEN` of shapes.py (guided.test.ts holds them equal). */
export const SPELLED = String.raw`\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ud800-\udfff`;
const HIDDEN = new RegExp(`[${SPELLED}]`, "gu");           // "u": a half of a character counts only where its other half is missing

/** `text` with those characters spelled out: "‹U+202E›". Marks count in the raw text, so a line is cut by them first. */
export const spell = (text: string): string =>
  text.replace(HIDDEN, (c) => `‹U+${c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, "0")}›`);

/** A sentence in pieces: what stands between backticks is code. */
export function prose(text: string): { text: string; code: boolean }[] {
  return text.split(/`([^`\n]+)`/).map((t, i) => ({ text: spell(t), code: i % 2 === 1 })).filter((p) => p.text);
}

/** The same as words alone, for what is read out. */
export const plain = (text: string): string => prose(text).map((p) => p.text).join("");

export const count = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : /[cs]h$/.test(what) ? "es" : "s"}`;
export const clName = (c: ClRow) => `CL ${c.cl}${c.part ? ", part" : ""}`;

/** How many spaces and tabs all lines of a snippet start with: the page leaves them out. Nothing else is indentation: what nobody
 * could see has to be spelled out. */
export function lead(rows: CodeRow[]): number {
  const full = rows.filter((r) => /[^ \t\r\n]/.test(r.text)).map((r) => /^[ \t]*/.exec(r.text)![0]);
  let n = 0;
  while (full.length && full.every((t) => n < t.length && t[n] === full[0][n])) n++;
  return n;
}

/** A stretch of a line: `n` is its effect's number (0: a highlight without one, null: no highlight), `starts` the numbers of
 * the effects that begin with it. */
export interface Segment { text: string; n: number | null; starts: number[] }

/** A line from character `cut` on, in stretches; where highlights overlap the shortest is the innermost. */
export function lineSegments(row: CodeRow, cut: number): Segment[] {
  const { text, marks } = row, from = Math.min(cut, text.length);
  const ends = [...new Set([from, text.length, ...marks.flatMap((m) => [m.from, m.to]).map((c) => Math.min(Math.max(c, from), text.length))])]
    .sort((a, b) => a - b);
  const seen = new Set<number>();
  return ends.slice(1).map((b, i) => {
    const a = ends[i], on = marks.filter((m) => m.from <= a && b <= m.to);
    const starts = [...new Set(on.map((m) => m.n))].filter((n) => n && !seen.has(n));
    starts.forEach((n) => seen.add(n));
    return { text: spell(text.slice(a, b)), n: on.length ? on.reduce((x, y) => (y.to - y.from < x.to - x.from ? y : x)).n : null, starts };
  });
}

/** The class of an effect's colour: four, in turn; "k0" is neutral. */
export const colorOf = (n: number): string => (n ? `k${((n - 1) % 4) + 1}` : "k0");
