/** What the creator can do with an answer of theirs after they gave it, wherever it stands (spec 2026-12-27-issue-then-solution §5). */
import { api } from "../api";
import { focusSoon, undoable } from "../lib/undo";
import { type Drafts, hereKey } from "../lib/drafts";
import type { About, Point, Quote, Slide, SlidesView } from "./types";

export const TAKE_BACK = "Take it back";
export const MOST_ANSWER = 1000;
/** Under the box for one. `asked`: the question beside the box; `shown`: as everybody reads it above the answer. */
export const answerHint = (asked: string, shown: string) => `It goes into the issue as you write it, under your name, ${shown && shown !== asked ? `after the question “${shown}”` : "after this question"}.`;
/** The keys that the creator's words on a point are kept under. A reason goes by what is asked, as while the explanation is being made. */
export const reasonKey = (cl: number, about: string, point?: string) => hereKey("point", about ? { cl, about } : { cl, about, point });
/** The same where an answer stands, which doesn't tell the point: by the words of the description that it is about. */
export const answerKey = (q: Pick<Quote, "cl" | "kind" | "about">) => (q.kind ? reasonKey(q.cl, q.kind) : hereKey("point", { cl: q.cl, about: "", words: q.about }));
export const STANDS = "It stands in the issue.";
/** Whether an answer to a point does so. One about words of a description goes with them when the description is changed. */
export const stands = (s: Pick<Slide, "issue">, p: Pick<Point, "about" | "cl" | "said">): boolean =>
  p.about !== "" || !!s.issue?.quotes.some((q) => q.by && q.about && q.cl === p.cl && q.text.trim() === p.said.trim());
const TAKEN = "Your answer is taken back.", STAYS = "The issue is not written again now: it still says what it said.";
export const TAKING = "Taking it back…";

/** An answer: `which` it is, the `sign` that it has, and what it is given `again` with. */
interface Given { cl: number; text: string; sign: string; which: { point: string } | { kind: About; about: string }; again: { point?: string; about?: About; message?: string } }
/** Takes an answer back, with a way to have it again for a while. `then`: what the page does after either, with the answer once they have it again; settles once that is done.
 * `there`: what gets the focus once it is brought back by the keyboard. */
export function takenBack(data: { id: number }, a: Given, then: (again?: { by: string; text: string; sign: string }) => Promise<unknown>, there: () => HTMLElement | null | undefined): Promise<unknown> {
  return api.takeReasonBack(data.id, a.cl, { ...a.which, was: a.sign }).then(({ queued }) => {
    undoable.offer({ text: queued ? TAKEN : `${TAKEN} ${STAYS}`, failed: "It could not be brought back.", focus: false, back: () => focusSoon(there),
      undo: () => api.giveReason(data.id, a.cl, { text: a.text, ...a.again, was: "" }).then(then) });
    return then();
  });
}

/** Drops the drafts whose words the server has, though nobody heard so: the page was left while they were sent. `points`: those of the review;
 * `reasons`: what was answered in it. Of a reason whose words of the description aren't told, only what became of its point is known. */
export function dropStored(drafts: Drafts, points: Pick<Point, "key" | "state" | "said">[], reasons: Pick<Quote, "cl" | "kind" | "about" | "text">[]) {
  for (const { key, a, text } of drafts.on("point")) {
    const is = (said: string) => said.trim() === text.trim(), p = points.find((p) => p.key === (a.point ?? a.key));
    const has = "about" in a ? ("point" in a ? false : reasons.some((r) => r.cl === a.cl && r.kind === a.about && r.about === (a.words ?? "") && is(r.text))) || (p?.state === "answered" && is(p.said))
      : p && is(p.said) && p.state === (a.on === "ask" ? "asked" : "fine");
    if (has && !drafts.sending(key)) drafts.landed(key, text.trim());
  }
}
/** The answers that the slides quote. */
export const quoted = (v: SlidesView): Quote[] => v.batches.flatMap((b) => (b.issue?.quotes ?? []).filter((q) => q.by));
