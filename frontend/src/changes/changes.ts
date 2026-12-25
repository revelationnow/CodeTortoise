/** What the Changes page shows (spec 2026-12-24-guided-read): a review's CLs, their files, and where each comment
 * lands. Pure, so it is tested without the page. */
import type { AnchorKind, ChangedFile, ClRow, Comment } from "../api";
import type { ReadTicks } from "../reading/plan";

/** One file as one CL changed it. */
export interface FileAt { depot: string; cl: number }
export interface ClGroup { cl: ClRow; files: { file: ChangedFile; at: FileAt; add: number | null; rem: number | null }[] }

export const tickKey = (at: FileAt): string => `${at.cl}|${at.depot}`;

export function clGroups(cls: ClRow[], files: ChangedFile[]): ClGroup[] {
  return cls.map((row) => ({
    cl: row,
    files: files.filter((f) => f.cls.includes(row.cl)).map((file) => {
      const n = file.per_cl?.find((p) => p.cl === row.cl);
      return { file, at: { depot: file.depot, cl: row.cl }, add: n?.add ?? null, rem: n?.rem ?? null };
    }),
  }));
}

const inOrder = (groups: ClGroup[]): FileAt[] => groups.flatMap((g) => g.files.map((f) => f.at));

export function firstFile(groups: ClGroup[]): FileAt | null {
  return inOrder(groups)[0] ?? null;
}

export function nextFile(groups: ClGroup[], from: FileAt): FileAt | null {
  const all = inOrder(groups), i = all.findIndex((at) => tickKey(at) === tickKey(from));
  return i < 0 ? null : all[i + 1] ?? null;
}

/** The depot path a line or file comment names. M1 line anchors used `depot`; a file thread is matched by `path` only. */
function pathOf(c: Comment): string | undefined {
  const p = c.anchor_kind === "line" ? c.anchor.path ?? c.anchor.depot : c.anchor_kind === "file" ? c.anchor.path : undefined;
  return typeof p === "string" ? p : undefined;
}

/** Where a line or file comment shows; null: only in the whole-review list. */
export function placeOf(c: Comment, files: ChangedFile[]): FileAt | null {
  if (c.parent_id !== null) return null;                                      // a reply goes where its root goes
  const depot = pathOf(c), file = files.find((f) => f.depot === depot);
  if (!file || file.cls.length === 0) return null;
  const at = (cl: number): FileAt => ({ depot: file.depot, cl });
  if (c.anchor_kind === "file") return at(Math.min(...file.cls));
  const { side, line, cl } = c.anchor;
  if ((side !== "new" && side !== "old") || typeof line !== "number") return null;      // no diff row would draw it
  if (cl != null) return file.cls.includes(cl as number) ? at(cl as number) : null;
  // made on the combined diff: its new side is the last CL's text, its old side the first CL's
  return at(side === "new" ? Math.max(...file.cls) : Math.min(...file.cls));
}

const ABOUT: Record<Exclude<AnchorKind, "line" | "file" | "review">, string> = {
  story: "on a story", check: "on a check", finding: "on a finding", flow: "on a flow", function: "on a function",
  chapter: "on a layer",
};

function aboutOf(c: Comment): string {
  if (c.anchor_kind !== "line" && c.anchor_kind !== "file") return ABOUT[c.anchor_kind as keyof typeof ABOUT];
  const path = pathOf(c) ?? (c.anchor.depot as string | undefined);
  const name = path ? path.slice(path.lastIndexOf("/") + 1) : "a file";
  return typeof c.anchor.line === "number" ? `on ${name}:${c.anchor.line}` : `on ${name}`;
}

/** Root comments no file on the page shows, each with what it was about. */
export function elsewhere(comments: Comment[], files: ChangedFile[]): { root: Comment; about: string }[] {
  return comments.filter((c) => c.parent_id === null && c.anchor_kind !== "review" && !placeOf(c, files))
    .map((root) => ({ root, about: aboutOf(root) }));
}

/** The comments as one file's diff shows them: a combined-diff comment placed here carries this CL. */
export function commentsAt(comments: Comment[], files: ChangedFile[], at: FileAt): Comment[] {
  const here = new Set(comments.filter((c) => {
    const p = placeOf(c, files);
    return p !== null && tickKey(p) === tickKey(at);
  }).map((c) => c.id));
  return comments.filter((c) => here.has(c.parent_id ?? c.id)).map((c) =>
    // the diff matches a line thread by its CL (lib/anchors onLine)
    c.parent_id === null && c.anchor_kind === "line" && c.anchor.cl == null ? { ...c, anchor: { ...c.anchor, cl: at.cl } } : c);
}

export function viewedText(groups: ClGroup[], ticks: ReadTicks | null): string {
  const all = inOrder(groups), seen = new Set(ticks?.files);
  if (all.length === 0) return "";
  return `${all.filter((at) => seen.has(tickKey(at))).length} of ${all.length} file diff${all.length === 1 ? "" : "s"} viewed`;
}
