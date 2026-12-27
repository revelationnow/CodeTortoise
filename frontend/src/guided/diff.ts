/** A file's whole diff on the guided page (spec 2026-12-24-guided-read §5.3 item 8), made of the changed lines the read has and the
 * file's text before and after. Pure. */
import { foldRuns, type Range, type Run } from "../board/fold";
import type { CodeRow, FnAt } from "./types";

/** A file's lines, broken where the server breaks them (backend/codetortoise/linediff.py). */
export function linesOf(text: string): string[] {
  const out = text.split(/\r\n|\r|\n/);
  if (out.at(-1) === "") out.pop();
  return out;
}

/** Every line of a file, the changed ones as `changed` has them, from all batches; null: these texts are not the ones the read was
 * made of. */
export function wholeFile(changed: CodeRow[], before: string[], after: string[]): CodeRow[] | null {
  const gone = new Map<number, CodeRow>(), came = new Map<number, CodeRow>(), out: CodeRow[] = [];
  for (const r of changed) if (r.mark === "del") gone.set(r.old!, r); else came.set(r.new!, r);
  for (let o = 1, n = 1; o <= before.length || n <= after.length;) {
    const del = gone.get(o), add = came.get(n);
    if (del && o <= before.length) {
      if (del.text !== before[o - 1]) return null;
      out.push(del);
      o++;
    } else if (add && n <= after.length) {
      if (add.text !== after[n - 1]) return null;
      out.push(add);
      n++;
    } else {
      if (o > before.length || n > after.length || before[o - 1] !== after[n - 1]) return null;
      out.push({ old: o++, new: n, text: after[n++ - 1], mark: "", cl: null, marks: [] });
    }
  }
  return out;
}

/** The file as one batch has it: what others add keeps its mark, and what they remove isn't there any more. */
export function asBatch(whole: CodeRow[], own: ReadonlySet<CodeRow>): CodeRow[] {
  return whole.filter((r) => r.mark !== "del" || own.has(r)).map((r) => (r.mark && !own.has(r) ? { ...r, mark: "other" as const } : r));
}

export const isOwn = (r: CodeRow): boolean => r.mark === "add" || r.mark === "del";

/** The stretches shown: the batch's changes and `keep` with three lines around them, and what was opened. */
export const stretches = (rows: CodeRow[], shown: Range[], keep: Set<number>): Run[] =>
  foldRuns(rows.map((r) => ({ t: r.mark === "add" ? "+" : r.mark === "del" ? "-" : "=", o: r.old, n: r.new, text: r.text })), shown, keep);

/** What stands above a row: the functions of a stretch, and the changelist where it is another than the one above. */
export interface Head { fns: string[]; cl: number | null | undefined }

/** The function a changed line is in, the innermost; "": not known, or in none. */
function fnOf(rows: CodeRow[], i: number, fns: FnAt[]): string {
  const r = rows[i];
  let k = i;
  while (r.mark === "del" && k < rows.length && rows[k].new === null) k++;       // a removed line is where the next one stands now
  const now = r.new ?? rows[k]?.new ?? null;
  const has = (f: FnAt) => (f.side === "before" ? r.mark === "del" && f.first <= r.old! && r.old! <= f.last
    : now !== null && (r.mark === "del" ? f.first < now : f.first <= now) && now <= f.last);
  return fns.filter(has).sort((a, b) => a.last - a.first - (b.last - b.first))[0]?.name ?? "";
}

/** `named`: the changelist is named at every stretch, as where the lines between them aren't known. */
export function headsOf(rows: CodeRow[], runs: Run[], fns: FnAt[], named = false): Map<number, Head> {
  const out = new Map<number, Head>();
  let above: number | null | undefined;
  for (const run of runs) {
    if (run.kind === "gap") continue;
    const own: number[] = [];
    for (let i = run.start; i < run.end; i++) if (isOwn(rows[i])) own.push(i);
    if (!own.length) continue;
    const names = [...new Set(own.map((i) => fnOf(rows, i, fns)))].filter(Boolean), first = rows[own[0]].cl;
    if (names.length || named || first !== above) out.set(run.start, { fns: names, cl: named || first !== above ? first : undefined });
    above = first;
    for (const i of own) if (rows[i].cl !== above) { above = rows[i].cl; out.set(i, { fns: [], cl: above }); }
  }
  return out;
}

/** Lines side by side: what is removed beside what is added, and an unchanged line beside itself. */
export function pairs(rows: CodeRow[], first: number, last: number): [number | null, number | null][] {
  const out: [number | null, number | null][] = [];
  for (let i = first; i < last;) {
    if (!rows[i].mark) { out.push([i, i]); i++; continue; }
    const l: number[] = [], r: number[] = [];
    while (i < last && rows[i].mark === "del") l.push(i++);
    while (i < last && rows[i].mark && rows[i].mark !== "del") r.push(i++);
    for (let k = 0; k < Math.max(l.length, r.length); k++) out.push([l[k] ?? null, r[k] ?? null]);
  }
  return out;
}
