/** What the Changes page shows (spec 2026-12-24-guided-read): a review's CLs, their files, and where each comment
 * lands. Pure, so it is tested without the page. */
import type { AnchorKind, ChangedFile, ClRow, Comment, PerCl } from "../api";
import { codeItems, type Line, lineKey, type Side } from "../board/codeRows";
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

/** The folder every file is under ("//depot/fw/"), which their names on the page leave out; "" when they share none. */
export function sharedFolder(files: ChangedFile[]): string {
  const up = (path: string) => path.slice(0, path.lastIndexOf("/", path.length - 2) + 1);
  let folder = files.length ? up(files[0].depot) : "";
  for (const f of files) while (!f.depot.startsWith(folder)) folder = up(folder);
  return folder === "//" ? "" : folder;
}

/** What one CL did to a file: the review's own word for it, or, for a file several CLs touch, what this CL's texts show. */
export function actionOf(file: ChangedFile, step: PerCl): string {
  if (file.cls.length < 2) return file.action;
  return !step.before && step.after ? "add" : step.before && !step.after ? "delete" : "edit";
}

/** What to say of a CL's change to a file when no line differs, as the server counts them (linediff.py: line endings and
 * the final newline aside); null: there are lines to show. */
export function unchangedNote(before: string, after: string): string | null {
  const lines = (text: string) => text.replace(/\r\n?/g, "\n").replace(/([^\n])$/, "$1\n");
  if (!before && !after) return "This file is empty.";
  if (lines(before) !== lines(after)) return null;
  return before === after ? "This changelist left the file's text as it was." : "Only line endings or the final newline changed.";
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
  const { side, line, cl } = c.anchor;
  if (c.anchor_kind === "file") return at(file.cls.includes(cl as number) ? cl as number : Math.min(...file.cls));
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

const threadKey = (c: Comment) => lineKey(c.anchor.side as Side, c.anchor.line as number);
const lineRoots = (here: Comment[]) => here.filter((c) => c.parent_id === null && c.anchor_kind === "line");

/** The rows (indices into `lines`) with a thread, of `here` from `commentsAt`: the changes view never folds them. */
export function threadRows(here: Comment[], lines: Line[]): Set<number> {
  const keys = new Set(lineRoots(here).map(threadKey));
  return new Set(lines.flatMap((l, i) => (l.n !== null && keys.has(lineKey("new", l.n)) ? [i] : [])));
}

/** The line threads of `here` the code view draws under no row, each with the line it was on: an old line a later CL
 * removed is a context line in this CL's diff, a re-run can shorten the file, and side by side a removed line shares
 * its replacement's row. */
export function offDiff(here: Comment[], lines: Line[], mode: "unified" | "split"): { root: Comment; about: string }[] {
  const roots = lineRoots(here);
  if (!roots.length) return [];
  const drawn = new Set(codeItems(lines, mode, [], new Set(roots.map(threadKey)))
    .flatMap((i) => (i.kind === "thread" ? [lineKey(i.side, i.no)] : [])));
  return roots.filter((c) => !drawn.has(threadKey(c)))
    .map((root) => ({ root, about: `on ${root.anchor.side === "old" ? "old " : ""}line ${root.anchor.line}` }));
}

export function viewedText(groups: ClGroup[], ticks: ReadTicks | null): string {
  const all = inOrder(groups), seen = new Set(ticks?.files);
  if (all.length === 0) return "";
  return `${all.filter((at) => seen.has(tickKey(at))).length} of ${all.length} file diff${all.length === 1 ? "" : "s"} viewed`;
}
