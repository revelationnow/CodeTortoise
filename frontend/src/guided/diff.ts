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

/** The file as one batch has it: what others add or remove is marked as theirs. A removed line has no `new`. */
export function asBatch(whole: CodeRow[], own: ReadonlySet<CodeRow>): CodeRow[] {
  return whole.map((r) => (r.mark && !own.has(r) ? { ...r, mark: "other" as const } : r));
}

/** Whether this batch changes the line. */
export const isOwn = (r: CodeRow): boolean => r.mark === "add" || r.mark === "del";

/** The stretches shown: the batch's changes and `keep` with three lines around them, and what was opened. */
export const stretches = (rows: CodeRow[], shown: Range[], keep: Set<number>): Run[] =>
  foldRuns(rows.map((r) => ({ t: r.mark === "add" ? "+" : r.mark === "del" ? "-" : "=", o: r.old, n: r.new, text: r.text })), shown, keep);

/** What stands above a row: the functions of a stretch, and the changelist where it is another than the one above. */
export interface Head { fns: string[]; cl: number | null | undefined }

/** The innermost function each changed line is in, "" where none is known: worked out once for a file, in one pass over its lines and one
 * over its functions, since a file may have 100,000 of the ones and thousands of the others. */
export function fnsOf(rows: CodeRow[], fns: FnAt[]): (i: number) => string {
  if (!fns.length) return () => "";
  const now = new Int32Array(rows.length);                 // a removed line is where the next one stands now; 0: nothing comes after it
  let old = 0, last = 0;
  for (let i = rows.length - 1, next = 0; i >= 0; i--) {
    now[i] = next = rows[i].new ?? next;
    old = Math.max(old, rows[i].old ?? 0);
    last = Math.max(last, now[i]);
  }
  const size = (k: number) => fns[k].last - fns[k].first;
  const outerFirst = fns.map((_, k) => k).sort((a, b) => size(b) - size(a) || b - a);
  const lines = (side: FnAt["side"], n: number, past: number) => {        // for each line the function round it, one that starts `past` lines above
    const at = new Int32Array(n + 1).fill(-1);
    for (const k of outerFirst) if (fns[k].side === side) at.fill(k, Math.max(0, fns[k].first + past), Math.max(0, fns[k].last + 1));
    return at;
  };
  const before = lines("before", old, 0), after = lines("after", last, 0), inside = lines("after", last, 1);
  return (i) => {
    const r = rows[i], here = now[i] ? (r.mark === "del" ? inside : after)[now[i]] : -1, was = r.mark === "del" ? before[r.old!] : -1;
    const k = here < 0 || was < 0 ? Math.max(here, was) : size(was) - size(here) || was - here;
    return here >= 0 && was >= 0 ? fns[k < 0 ? was : here].name : fns[k]?.name ?? "";
  };
}

/** The heads of the first `upTo` rows that are shown: those that are drawn. `nameAt`: `fnsOf`; `named`: the changelist is named at every
 * stretch, as where the lines between them aren't known. */
export function headsOf(rows: CodeRow[], runs: Run[], nameAt: (i: number) => string, named = false, upTo = Infinity): Map<number, Head> {
  const out = new Map<number, Head>();
  let above: number | null | undefined, left = upTo;
  for (const run of runs) {
    if (left <= 0) break;
    if (run.kind === "gap") continue;
    const own: number[] = [], end = Math.min(run.end, run.start + left);
    left -= end - run.start;
    for (let i = run.start; i < end; i++) if (isOwn(rows[i])) own.push(i);
    if (!own.length) continue;
    const names = [...new Set(own.map(nameAt))].filter(Boolean), first = rows[own[0]].cl;
    if (names.length || named || first !== above) out.set(run.start, { fns: names, cl: named || first !== above ? first : undefined });
    above = first;
    for (const i of own) if (rows[i].cl !== above) { above = rows[i].cl; out.set(i, { fns: [], cl: above }); }
  }
  return out;
}

/** For each fold, by its first row, a name that stays as it opens from either end: the change after it, and how many folds are between. */
export function gapNames(rows: CodeRow[], runs: Run[]): Map<number, string> {
  const out = new Map<number, string>();
  for (let r = runs.length - 1, i = rows.length, next = -1, n = 0; r >= 0; r--) {
    for (; i > runs[r].end; i--) if (isOwn(rows[i - 1])) { next = i - 1; n = 0; }
    if (runs[r].kind === "gap") out.set(runs[r].start, `gap${next}:${n++}`);
  }
  return out;
}

/** Lines side by side: what is removed beside what is added, and an unchanged line beside itself. */
export function pairs(rows: CodeRow[], first: number, last: number): [number | null, number | null][] {
  const out: [number | null, number | null][] = [];
  for (let i = first; i < last;) {
    if (!rows[i].mark) { out.push([i, i]); i++; continue; }
    const l: number[] = [], r: number[] = [];
    while (i < last && rows[i].mark && rows[i].new === null) l.push(i++);
    while (i < last && rows[i].mark && rows[i].new !== null) r.push(i++);
    for (let k = 0; k < Math.max(l.length, r.length); k++) out.push([l[k] ?? null, r[k] ?? null]);
  }
  return out;
}
