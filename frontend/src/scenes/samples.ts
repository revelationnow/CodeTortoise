/** The six samples as the tests use them. A page is given its diff rows ready made (backend scenes/check.py `rows`), so
 * the two pieces of code the samples show have theirs written out here. Nothing but tests imports this. */
import type { Row, Scene } from "./scene";

export const SAMPLES = ["rebase-graph", "rebase-disk", "rebase-fetch", "radio-lanes", "radio-packet", "radio-busy"];

export interface Sample { scene: Scene; files: { old: Record<string, string[]>; new: Record<string, string[]> } }

const PAIRS: Record<string, [number | null, number | null][]> = {
  "rebase.c": [[1, 1], [2, 2], [3, 3], [4, null], [5, 4], [6, 5], [null, 6]],
  "mac_tx.c": [[1, 1], [2, 2], [3, 3], [4, null], [null, 4], [null, 5], [5, 6]],
};

export function rowsOf({ scene, files }: Sample): Row[] {
  return scene.code.flatMap(({ path }, excerpt) => PAIRS[path].map(([o, n]) =>
    ({ excerpt, old: o, new: n, text: n ? files.new[path][n - 1] : files.old[path][o! - 1] })));
}
