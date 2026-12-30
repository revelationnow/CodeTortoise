/** What a batch changes, to choose from: its files and in each the functions with a changed line, in the order of the code. And the code that it only
 * reaches, one row for all calls of one function. Pure. */
import type { FileRow, FnAt } from "../guided/types";
import type { Callers } from "./callers";
import type { At } from "./moment";
import type { Reached } from "./types";

/** The function that a line is in, the inner one of two. */
export const fnAt = (all: FnAt[], a: At): FnAt | null => all.reduce<FnAt | null>((best, f) => (f.side === a.side && f.first <= a.line && a.line <= f.last && (!best || f.first > best.first) ? f : best), null);

/** The functions of a file. The page comes with those of a file that the review changes (`own`); of another it knows those whose callers were looked up,
 * which has all that a slide shows a line of to everybody. */
export const functionsIn = (own: FnAt[], all: Callers | null | undefined, path: string): FnAt[] =>
  (own.length || !all ? own : all.functions.filter((f) => f.path === path).map(({ name, side, first, last }) => ({ name, side, first, last })));

/** Whether places of one kind are one row (`many`), and whether they are in sight: `opened`: the reader opened that row. */
export const folds = (n: number, few: number, opened: boolean) => ({ many: n > few, open: n <= few || opened });

/** `at`: its first changed line, null: it has none. `more`: what tells it from another of its name, "": nothing has to. */
export interface FnRow { name: string; more: string; at: At }
export interface FileEntry { path: string; at: At | null; functions: FnRow[] }
export function contentsOf(files: FileRow[], functions: (path: string) => FnAt[]): FileEntry[] {
  return files.map((f) => {
    const all = functions(f.path), of = (side: FnAt["side"], name: string) => all.filter((x) => x.side === side && x.name === name).sort((a, b) => a.first - b.first);
    const found = new Map<FnAt, At>();
    let first: At | null = null;
    for (const h of f.hunks) for (const r of h.rows) {
      if (r.mark !== "add" && r.mark !== "del") continue;
      const at: At = r.mark === "add" ? { path: f.path, side: "after", line: r.new! } : { path: f.path, side: "before", line: r.old! }, old = fnAt(all, at);
      first ??= at;
      if (!old) continue;
      const was = of(at.side, old.name), now = of("after", old.name), fn = at.side === "before" && was.length === now.length ? now[was.indexOf(old)] : old;     // the same one, in the code as it is now
      if (!found.has(fn) || (found.get(fn)!.side === "before" && at.side === "after" && fn.side === "after")) found.set(fn, at);
    }
    const rows = [...found].map(([fn, at]) => ({ fn, at })), twice = (fn: FnAt) => rows.some((r) => r.fn !== fn && r.fn.name === fn.name);
    return { path: f.path, at: first, functions: rows.map(({ fn, at }) => ({ name: fn.name, at, more: [twice(fn) && `line ${fn.first}`, fn.side === "before" && "old code"].filter(Boolean).join(", ") })) };
  });
}

/** One function, or one other place, that the change reaches: `how`: what all its places do with it, or how many ways they have, each of which stands at its place. */
export interface ReachedRow { label: string; path: string; changed: boolean; how: string; places: Reached[] }
const TESTS = /(^|\/)(tests?|testing)\/|(^|\/)test_|_test\.\w+$/i, folder = (path: string) => path.slice(0, path.lastIndexOf("/") + 1);
/** What is outside the change comes first, for nobody has looked at that yet: beside the change, then elsewhere, then in tests. */
export function reachedRows(all: Reached[], files: string[]): ReachedRow[] {
  const rows = new Map<string, Omit<ReachedRow, "how">>(), own = new Set(files), folders = new Set(files.map(folder));
  for (const r of all) {
    const key = JSON.stringify([r.label, r.path, r.changed]), row = rows.get(key);
    if (!row) rows.set(key, { label: r.label, path: r.path, changed: r.changed, places: [r] });
    else row.places.push(r);
  }
  const far = (r: Omit<ReachedRow, "how">) => (r.changed ? 4 : TESTS.test(r.path) ? 3 : own.has(r.path) ? 0 : folders.has(folder(r.path)) ? 1 : 2);
  const how = (all: Reached[]) => { const ways = new Set(all.map((r) => r.how)); return ways.size > 1 ? `in ${ways.size} ways` : all[0].how; };
  return [...rows.values()].sort((a, b) => far(a) - far(b)).map((r) => ({ ...r, how: how(r.places) }));
}
