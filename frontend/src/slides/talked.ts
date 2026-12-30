/** What of the slides can be talked about (`Talked` of guided/talk.tsx). Pure. */
import { rowKey } from "../guided/anchors";
import type { Talked } from "../guided/talk";
import type { CodeRow, FileRow } from "../guided/types";
import { OTHER, topicsOf } from "./order";
import type { At } from "./moment";
import type { SceneView, Slide, SlidesView, TopicView } from "./types";

/** The words of a topic that a comment on it is known by. */
export const wordsOf = (t: TopicView): string => `${t.name}: ${t.title}`;

/** The rows of a scene's code as the diff has them. A line that is in one version alone, in a file this batch leaves alone, is another's. */
export function sceneRows({ scene, rows }: SceneView, path: string): CodeRow[][] {
  return scene.code.flatMap((e, n) => (e.path !== path ? [] : [rows.filter((r) => r.excerpt === n)
    .map((r): CodeRow => ({ old: r.old, new: r.new, text: r.text, mark: r.old === null || r.new === null ? "other" : "", cl: null, marks: [] }))]));
}
/** The files whose code this scene shows, or a call path passes, that the batch doesn't change. */
export const guestsOf = (s: Slide, scene: SceneView | null): string[] => {
  const own = new Set(s.files.map((f) => f.path));
  return scene ? [...new Set(scene.scene.code.map((e) => e.path))].filter((p) => !own.has(p)) : [];
};
/** Whether a scene shows a line in such a file, by its key. */
export const showsLine = (s: Slide, scene: SceneView | null, key: string): boolean =>
  guestsOf(s, scene).some((p) => key.startsWith(`${p}|`) && sceneRows(scene!, p).some((rows) => rows.some((r) => rowKey(p, r) === key)));
/** Whether the code beside a scene has a line: of a file that the batch changes, that the scene goes through, or that the change reaches. */
export const hasLine = (s: Slide, scene: SceneView | null, a: At): boolean => s.files.some((f) => f.path === a.path)
  || (scene !== null && guestsOf(s, scene).includes(a.path) && sceneRows(scene, a.path).some((rows) => rows.some((r) => (a.side === "after" ? r.new : r.old) === a.line)))
  || a.side === "after" && s.reached.some((r) => r.path === a.path && r.rows.some((x) => x.new === a.line));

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
    for (const scene of [s.scene, ...(s.points ?? []).map((p) => p.scene)]) for (const p of guestsOf(s, scene)) for (const rows of sceneRows(scene!, p)) add(s.n, p, rows);
  }
  return { files: v.files, base, changed, said: new Map(v.batches.map((s) => [s.key, new Set(topicsOf(s).map((t) => t.name))])) };
}
