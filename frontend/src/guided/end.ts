/** What a reader finds open at the end of the guided read (spec 2026-12-24-guided-read §5.3). Pure; `summary` of
 * backend/codetortoise/guided/settling.py says the same to Swarm. */
import type { Comment } from "../api";
import { placeOpen } from "../reading/causes";
import type { Mark } from "../reading/types";
import { aboutBatch, cut, type Index, indexRows, placeOf, placesOf, rowKey, shownLine } from "./anchors";
import type { ChapterView, OpenRow, PlaceRow, QuestionRow, ReadView, UnjudgedRow } from "./types";

export type Marks = Record<string, Mark>;

/** The threads that came of a question, or of what is said of a place, `text`: under it, or at a line, which keeps the batch too: another
 * can ask the same. */
export const askedOn = (ch: ChapterView, text: string, comments: Comment[]): Comment[] => {
  const under = aboutBatch(ch, text), words = cut(text);
  return comments.filter((c) => c.parent_id === null
    && (under(c) || (c.anchor_kind === "line" && c.anchor.question === words && (c.anchor.batch ?? ch.key) === ch.key)));
};

/** Those about one place: another in the batch can say the same, so of those at a line only its own lines count. */
export function askedAt(ch: ChapterView, p: PlaceRow, comments: Comment[], v: ReadView, index: Index): Comment[] {
  const keys = new Set(p.rows.map((r) => rowKey(p.path, r)));
  return askedOn(ch, p.text, comments).filter((c) => c.anchor_kind !== "line" || keys.has(shownLine(c.anchor, v.files, index) ?? ""));
}

/** A question goes by its checks; one without any is settled once people talked about it and resolved all they said. */
export function questionOpen(ch: ChapterView, q: Pick<QuestionRow, "text" | "checks">, marks: Marks, comments: Comment[]): boolean {
  if (q.checks.length) return q.checks.some((k) => placeOpen(k, marks));
  const asked = askedOn(ch, q.text, comments);
  return !asked.length || asked.some((c) => !c.resolved);
}

/** How many of a row's checks are done, where that is some of them. */
export const doneOf = (r: Pick<OpenRow, "checks">, marks: Marks): number => r.checks.filter((k) => !placeOpen(k, marks)).length;

export interface Left {
  /** `asked`: the threads that ask about it and wait for an answer. */
  rows: { row: OpenRow; asked: Comment[] }[];
  /** Those that wait for an answer and belong to no row above. `n`: the batch it is shown in; null: at the end of the page. */
  comments: { root: Comment; n: number | null }[];
}

/** Whether a finding nobody judged is open. */
export const findingOpen = (f: UnjudgedRow, marks: Marks): boolean => (f.checks.length ? f.checks.some((k) => placeOpen(k, marks)) : f.state === "open");

export function leftOpen(v: ReadView, marks: Marks, comments: Comment[], index: Index = indexRows(v)): Left {
  const chapterOf = (n: number) => (n < 0 ? v.unlisted[-1 - n] : v.chapters.find((c) => c.n === n)!);
  const rows = v.checklist.filter((r) => (r.n === 0 ? findingOpen(v.unjudged.find((f) => f.at === r.at)!, marks)
    : questionOpen(chapterOf(r.n), r, marks, comments))).map((row) => {
    const ch = row.kind === "question" || row.kind === "place" ? chapterOf(row.n) : null, p = ch && placesOf(ch).find((x) => x.at === row.at);
    const all = !ch ? [] : row.kind === "question" ? askedOn(ch, row.text, comments) : p ? askedAt(ch, p, comments, v, index) : [];
    return { row, asked: all.filter((c) => !c.resolved) };
  });
  const above = new Set(rows.flatMap((r) => r.asked));
  return { rows, comments: comments.filter((c) => c.parent_id === null && !c.resolved && !above.has(c)).map((root) => ({ root, n: placeOf(root, v, index)?.n ?? null })) };
}

export const countLeft = (l: Left): number => l.rows.length + l.comments.length;
export const nothingLeft = (l: Left): boolean => !countLeft(l);
