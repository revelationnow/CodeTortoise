/** What of the slides can be talked about (`Talked` of guided/talk.tsx). Pure. */
import { cut, rowKey } from "../guided/anchors";
import type { Talked } from "../guided/talk";
import type { CodeRow, FileRow } from "../guided/types";
import { OTHER, topicsOf } from "./order";
import type { Slide, SlidesView, TopicView } from "./types";

/** The words of a topic that a comment on it is known by. */
export const wordsOf = (t: TopicView): string => `${t.name}: ${t.title}`;

/** The rows of a scene's code as the diff has them. A line that is in one version alone, in a file this batch leaves alone, is another's. */
export function sceneRows(s: Slide, path: string): CodeRow[][] {
  const { scene, rows } = s.scene!;
  return scene.code.flatMap((e, n) => (e.path !== path ? [] : [rows.filter((r) => r.excerpt === n)
    .map((r): CodeRow => ({ old: r.old, new: r.new, text: r.text, mark: r.old === null || r.new === null ? "other" : "", cl: null, marks: [] }))]));
}
/** The files whose code a scene shows, or a call path passes, that the batch doesn't change. */
export const guestsOf = (s: Slide): string[] => {
  const own = new Set(s.files.map((f) => f.path));
  return s.scene ? [...new Set(s.scene.scene.code.map((e) => e.path))].filter((p) => !own.has(p)) : [];
};

export function talkOf(v: SlidesView): Talked {
  const base = new Map<string, { text: string; n: number | null }>(), changed = new Map<string, { rows: CodeRow[]; n: number | null }>();
  const add = (n: number | null, path: string, rows: CodeRow[]) => {
    for (const r of rows) if (!base.has(rowKey(path, r))) base.set(rowKey(path, r), { text: r.text, n });
  };
  const files = (n: number | null, all: FileRow[]) => {
    for (const f of all) {
      const rows = f.hunks.flatMap((h) => h.rows);
      if (!changed.has(f.path)) changed.set(f.path, { rows: [], n });
      changed.get(f.path)!.rows.push(...rows);
      add(n, f.path, rows);
    }
  };
  for (const s of v.batches) files(s.n, s.files);
  files(OTHER, v.stray);
  for (const s of v.batches) {
    for (const r of s.reached) add(s.n, r.path, r.rows);
    for (const p of guestsOf(s)) for (const rows of sceneRows(s, p)) add(s.n, p, rows);
  }
  return { files: v.files, batches: v.batches, base, changed, read: null, said: new Map(v.batches.map((s) => [s.key, new Set(topicsOf(s).map((t) => cut(wordsOf(t))))])) };
}
