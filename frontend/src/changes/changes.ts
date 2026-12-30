/** What the Changes page shows (spec 2026-12-24-guided-read): a review's CLs, their files, and where each comment
 * lands. Pure, so it is tested without the page. */
import type { AnchorKind, ChangedFile, ClRow, Comment, PerCl } from "../api";
import { codeItems, type Line, lineDiff, lineKey, plainLines, type Side, where } from "../board/codeRows";
import { textCl } from "../lib/anchors";
import { spell } from "../guided/text";
import type { ReadTicks } from "../reading/plan";
import { readAddress } from "../workspace/address";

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

/** The file an address names, `path` being what follows "/r/:id"; null: none the page lists. The page's own names a file and
 * a CL; an address from the full review (`open=file:…`, or `file` alone) names a file, shown in the CL it gives when
 * that changed the file, else in the last one that did, whose text is the one it was about. */
export function namedFile(groups: ClGroup[], path: string, q: URLSearchParams): FileAt | null {
  const own = q.get("file"), cl = q.get("cl");
  if (own !== null && cl !== null) return inOrder(groups).find((at) => at.depot === own && String(at.cl) === cl) ?? null;
  const { place, open } = readAddress(path, q);
  const file = own !== null ? { file: own } : open && "file" in open ? open : null;
  if (!file) return null;
  const has = inOrder(groups).filter((at) => at.depot === file.file);
  const asked = "all" in file && file.all ? null : ("cl" in file && file.cl) || (place.kind === "cl" ? place.cl : null);
  return has.find((at) => at.cl === asked) ?? has.reduce<FileAt | null>((last, at) => (last && last.cl > at.cl ? last : at), null);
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

/** One CL's change to a file as the page draws it, matching the server's counts (linediff.py): lines that differ in their
 * ending alone, or by the final newline, are the same line. Lines keep the stored text's numbers, which comments go by.
 * `note` says what the lines can't show. */
export function clDiff(before: string, after: string): { lines: Line[]; note: string | null } {
  // ingest stores no text for a binary file or one it could not read, so the page can't tell them from an empty one
  if (!before && !after) return { lines: [], note: "No text to show: the file is empty or binary, or its content couldn't be read." };
  if (before === after) return { lines: plainLines(after), note: "This changelist left the file's text as it was." };
  const ended = (text: string) => (!text || text.endsWith("\n") ? text : `${text}\n`);
  if (ended(before.replace(/\r\n?/g, "\n")) === ended(after.replace(/\r\n?/g, "\n")))
    return { lines: plainLines(after), note: "Only line endings or the final newline changed." };
  const even = (text: string) => ended(text.replace(/\r(?=\n|$)/g, ""));       // a lone return inside a line stays: it ends none of the stored lines
  const lines = lineDiff(even(before), even(after));
  return { lines, note: endingsChanged(before, after, lines) ? "Line endings changed too." : null };
}

function endingsChanged(before: string, after: string, lines: Line[]): boolean {
  if (before && after && before.endsWith("\n") !== after.endsWith("\n")) return true;
  const old = before.split("\n"), now = after.split("\n");
  return lines.some((l) => l.t === "=" && old[l.o! - 1].endsWith("\r") !== now[l.n! - 1].endsWith("\r"));
}

/** The depot path a line or file comment names. M1 line anchors used `depot`; a file thread is matched by `path` only. */
export function pathOf(c: Comment): string | undefined {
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
  return at(textCl(file.cls, side));
}

/** How many threads there are, and how many of them are open. */
export interface Talk { n: number; open: number }

export function talk(comments: Comment[]): Talk {
  const roots = comments.filter((c) => c.parent_id === null && !c.deleted);
  return { n: roots.length, open: roots.filter((c) => !c.resolved && c.anchor_kind !== "hidden").length };
}

/** The threads each file shows, by its `tickKey`. */
export function talkAt(comments: Comment[], files: ChangedFile[]): Map<string, Talk> {
  const at = new Map<string, Comment[]>();
  for (const c of comments) {
    const place = placeOf(c, files);
    if (place) at.set(tickKey(place), [...(at.get(tickKey(place)) ?? []), c]);
  }
  return new Map([...at].map(([key, here]) => [key, talk(here)]));
}

/** "2 comments", or "2 comments, 1 open" when some are resolved. */
export const talkText = ({ n, open }: Talk): string => `${n} comment${n === 1 ? "" : "s"}${open < n ? `, ${open} open` : ""}`;

/** A root comment shown away from what it is about, which `about` says. */
export interface Listed { root: Comment; about: string }

const ABOUT: Record<Exclude<AnchorKind, "line" | "file" | "review" | "batch" | "scene">, string> = {
  story: "on a story", check: "on a check", finding: "on a finding", flow: "on a flow", function: "on a function",
  chapter: "on a layer", point: "on a point", hidden: "On something only the creator sees",
};

/** What a comment was about, with the words it was about where it kept them: they may be gone since. */
export function aboutOf(c: Comment): string {
  const words = (key: string) => (typeof c.anchor[key] === "string" ? spell(c.anchor[key]).trim() : "");
  const said = words("text") && `“${words("text")}”`;
  const [, topic, title] = /^([^:]+): (.+)$/s.exec(words("text")) ?? [];
  if (c.anchor_kind === "batch" && title && title === words("title")) return `on the batch “${title}”, ${topic.toLowerCase()}`;       // a topic that has the batch's title
  if (c.anchor_kind === "batch") return `on the batch “${words("title")}”${said && `: ${said}`}`;
  if (c.anchor_kind === "scene") return `${c.gone ? "On an earlier drawing" : "on a step of the drawing"}${said && `: ${said}`}`;
  if (c.anchor_kind !== "line" && c.anchor_kind !== "file") return ABOUT[c.anchor_kind as keyof typeof ABOUT];
  const path = pathOf(c) ?? (c.anchor.depot as string | undefined);
  const name = path ? path.slice(path.lastIndexOf("/") + 1) : "a file";
  return typeof c.anchor.line === "number" ? `on ${name}:${c.anchor.line}${said && `, ${said}`}` : `on ${name}`;
}

/** Root comments no file on the page shows, each with what it was about. */
export function elsewhere(comments: Comment[], files: ChangedFile[]): Listed[] {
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

/** The rows (indices into `lines`) with a thread, of `here` from `commentsAt`: the changes view never folds them, nor those
 * of `kept`, by their lineKey. */
export function threadRows(here: Comment[], lines: Line[], kept: ReadonlySet<string> = new Set()): Set<number> {
  const keys = new Set([...kept, ...lineRoots(here).map(threadKey)]);
  return new Set(lines.flatMap((l, i) => (keys.has(lineKey(...where(l))) ? [i] : [])));
}

/** The line threads of `here` the code view draws under no row, each with the line it was on: an old line a later CL
 * removed is a context line in this CL's diff, and a re-run can shorten the file. */
export function offDiff(here: Comment[], lines: Line[], mode: "unified" | "split"): Listed[] {
  const roots = lineRoots(here);
  if (!roots.length) return [];
  const drawn = new Set(codeItems(lines, mode, [], new Set(roots.map(threadKey)))
    .flatMap((i) => (i.kind === "thread" ? [lineKey(i.side, i.no)] : [])));
  return roots.filter((c) => !drawn.has(threadKey(c))).map((root) => ({ root, about: lineAbout(root) }));
}

/** The line a comment was on, for one shown away from it. */
export function lineAbout({ anchor: { side, line } }: Comment): string {
  return typeof line === "number" ? `on ${side === "old" ? "old " : ""}line ${line}` : "on this file";
}

export function viewedText(groups: ClGroup[], ticks: ReadTicks | null): string {
  const all = inOrder(groups), seen = new Set(ticks?.files);
  if (all.length === 0) return "";
  return `${all.filter((at) => seen.has(tickKey(at))).length} of ${all.length} file diff${all.length === 1 ? "" : "s"} viewed`;
}
