/** Where the parts of the code stand on the overview's map. Pure. */
import type { Passes, SystemRow } from "../guided/types";

export const COLS = 2;
/** What is written between two boxes that stand next to each other. `from`, `to`: their cells. */
export interface Join { from: number; to: number; text: string; src: string; dst: string }
export interface Placed { cells: SystemRow[]; joins: Join[]; rest: Passes[] }

const beside = (a: number, b: number) => Math.abs(a - b) === COLS || (Math.abs(a - b) === 1 && Math.floor(a / COLS) === Math.floor(b / COLS));

/** The systems in cells of two columns, row by row, so that most of what passes between them passes between neighbours, and else in the order
 * they came in. `rest`: what passes between others, which is told below the map. */
export function placed(systems: SystemRow[], passes: Passes[]): Placed {
  const ids = systems.map((_, i) => i), index = new Map(systems.map((s, i) => [s.name, i]));
  const pairs = passes.map((p) => [index.get(p.src) ?? -1, index.get(p.dst) ?? -1] as const);
  let best = ids, most = -1;
  const look = (done: number[], left: number[]) => {       // at most six, so 720 ways, the given one first
    if (left.length) { left.forEach((x, i) => look([...done, x], left.filter((_, k) => k !== i))); return; }
    const cell = new Map(done.map((x, i) => [x, i])), n = pairs.filter(([a, b]) => a >= 0 && b >= 0 && beside(cell.get(a)!, cell.get(b)!)).length;
    if (n > most) { most = n; best = done; }
  };
  if (ids.length <= 6) look([], ids);
  const cell = new Map(best.map((x, i) => [x, i])), joins: Join[] = [], rest: Passes[] = [], taken = new Set<string>();
  passes.forEach((p, i) => {
    const from = cell.get(pairs[i][0]), to = cell.get(pairs[i][1]);
    const key = [from ?? -1, to ?? -1].sort().join();
    if (from === undefined || to === undefined || !beside(from, to) || taken.has(key)) { rest.push(p); return; }
    taken.add(key);
    joins.push({ from, to, text: p.text, src: p.src, dst: p.dst });
  });
  return { cells: best.map((i) => systems[i]), joins, rest };
}
