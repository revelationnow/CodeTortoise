/** What a reader finds open at the end of the guided read (spec 2026-12-24-guided-read §5.3). Pure; `summary` of
 * backend/codetortoise/guided/settling.py says the same to Swarm. */
import type { Comment } from "../api";
import { placeOpen } from "../reading/causes";
import type { Mark } from "../reading/types";
import { aboutBatch, cut, indexRows, placeOf } from "./anchors";
import type { ChapterView, OpenRow, QuestionRow, ReadView } from "./types";

export type Marks = Record<string, Mark>;

/** The threads that came of a question, or of what is said of a place, `text`: under it, or at a line, which keeps the batch too: another
 * can ask the same. */
export const askedOn = (ch: ChapterView, text: string, comments: Comment[]): Comment[] => {
  const under = aboutBatch(ch, text), words = cut(text);
  return comments.filter((c) => c.parent_id === null
    && (under(c) || (c.anchor_kind === "line" && c.anchor.question === words && (c.anchor.batch ?? ch.key) === ch.key)));
};

/** A question goes by its checks; one without any is settled once people talked about it and resolved all they said. */
export function questionOpen(ch: ChapterView, q: Pick<QuestionRow, "text" | "checks">, marks: Marks, comments: Comment[]): boolean {
  if (q.checks.length) return q.checks.some((k) => placeOpen(k, marks));
  const asked = askedOn(ch, q.text, comments);
  return !asked.length || asked.some((c) => !c.resolved);
}

export interface Left {
  rows: OpenRow[];
  /** `n`: the batch it is shown in; null: at the end of the page. */
  comments: { root: Comment; n: number | null }[];
}

export function leftOpen(v: ReadView, marks: Marks, comments: Comment[]): Left {
  const index = indexRows(v), chapterOf = (n: number) => (n < 0 ? v.unlisted[-1 - n] : v.chapters.find((c) => c.n === n)!);
  return {
    rows: v.checklist.filter((r) => questionOpen(chapterOf(r.n), r, marks, comments)),
    comments: comments.filter((c) => c.parent_id === null && !c.resolved).map((root) => ({ root, n: placeOf(root, v, index)?.n ?? null })),
  };
}

export const nothingLeft = (l: Left): boolean => !l.rows.length && !l.comments.length;
