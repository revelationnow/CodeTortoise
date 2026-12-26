/** The read's raw texts as the page shows them (backend/codetortoise/guided/shapes.py). Pure, and never HTML. */
import { descriptionParts, plainTitle } from "../lib/markdown";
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

export const count = (n: number, what: string) => `${n} ${what}${n === 1 ? "" : what.endsWith("ch") ? "es" : "s"}`;
export const clName = (c: ClRow) => `CL ${c.cl}${c.part ? ", part" : ""}`;

const LONG = 200;
/** What a merge writes by itself: it says nothing of the change. Whatever else such a line says makes it the author's. */
const MERGE = /^Merge (?:pull request #\d+ from \S+|(?:remote-tracking )?branch(?:es)? ['"\u2018].*?['"\u2019](?: of \S+)?(?: into \S+)?)(?: \([^)]*\))?$/;
/** The first line of an author's words that says something of the change, without its markup; `more`: they say more than that. */
export function firstLines(text: string): { text: string; more: boolean } {
  const { title, body } = descriptionParts(text), merge = MERGE.test(plainTitle(title).trim()) && !!body.trim();
  if (merge) { const next = firstLines(body.trim()); return { text: next.text || spell(plainTitle(title)), more: true }; }
  const line = plainTitle(title), long = line.length > LONG;
  return { text: spell(long ? `${line.slice(0, LONG - 1)}…` : line), more: long || !!body.trim() };
}

/** What a batch reaches, its number first, to stress it; ["", all of it] when it reaches nothing. */
export function reachParts(reach: string): [string, string] {
  const m = /^(Reaches \d+(?: or more)? \w+)(.*)$/.exec(reach);
  return m ? [m[1], m[2]] : ["", reach];
}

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
