/** What a reader finds open at the end of the guided read (spec 2026-12-24-guided-read §5.3). Pure; `summary` of
 * backend/codetortoise/guided/settling.py says the same to Swarm. */
import type { Comment } from "../api";
import { placeOpen } from "../reading/causes";
import type { Mark } from "../reading/types";
import { aboutBatch, cut, indexRows, placeOf } from "./anchors";
import type { ChapterView, CheckRow, QuestionRow, ReadView } from "./types";

export type Marks = Record<string, Mark>;

/** The threads that came of a question: under it, or at the line it cites. */
export const askedOn = (ch: ChapterView, q: QuestionRow, comments: Comment[]): Comment[] => {
  const under = aboutBatch(ch, q.text), text = cut(q.text);
  return comments.filter((c) => c.parent_id === null && (under(c) || (c.anchor_kind === "line" && c.anchor.question === text)));
};

/** A question goes by its checks; one without any is settled once people talked about it and resolved all they said. */
export function questionOpen(ch: ChapterView, q: QuestionRow, marks: Marks, comments: Comment[]): boolean {
  if (q.checks.length) return q.checks.some((k) => placeOpen(k, marks));
  const asked = askedOn(ch, q, comments);
  return !asked.length || asked.some((c) => !c.resolved);
}

export interface Left {
  questions: (QuestionRow & { n: number })[];
  also: (CheckRow & { n: number })[];
  /** `n`: the batch it is shown in; null: at the end of the page. */
  comments: { root: Comment; n: number | null }[];
}

export function leftOpen(v: ReadView, marks: Marks, comments: Comment[]): Left {
  const index = indexRows(v);
  return {
    questions: v.chapters.flatMap((ch) => ch.questions.filter((q) => questionOpen(ch, q, marks, comments)).map((q) => ({ ...q, n: ch.n }))),
    also: v.chapters.flatMap((ch) => ch.also.flatMap((a) => a.rows).filter((r) => placeOpen(r.check, marks)).map((r) => ({ ...r, n: ch.n }))),
    comments: comments.filter((c) => c.parent_id === null && !c.resolved).map((root) => ({ root, n: placeOf(root, v, index)?.n ?? null })),
  };
}

export const nothingLeft = (l: Left): boolean => !l.questions.length && !l.also.length && !l.comments.length;
