/** Comments that somebody deleted while this reader writes an answer to them, or an edit of them: they stay on the page, which doesn't show
 * their words any more, until the reader has sent theirs or given them up. */
import type { Comment } from "../api";
import type { Drafts } from "./drafts";

const open = new Map<number, number>();                    // the comments with a box open under them, or in their place: how many
/** A box for an answer to a comment, or for an edit of it, is open. Returns what is called when it is shut. */
export function writingOn(id: number): () => void {
  open.set(id, (open.get(id) ?? 0) + 1);
  return () => { const n = open.get(id)! - 1; if (n) open.set(id, n); else open.delete(id); };
}

const mine = new Set<number>();
/** The reader deleted these here: they know, so they go at once. */
export const deletedHere = (ids: number[]) => { for (const id of ids) mine.add(id); };

/** Whether the reader writes on a comment: a box is open, or words are kept from one. */
export function writesOn(c: Comment, drafts: Drafts | null): boolean {
  if (mine.has(c.id)) return false;
  const edit = drafts?.text(`edit:${c.id}`);
  return open.has(c.id) || !!drafts?.text(`reply:${c.id}`)?.trim() || (!!edit?.trim() && edit !== c.body);
}

/** The list that has come, with those of the one before that are gone and written on, and what they were answers to. */
export function withDeleted(was: Comment[], now: Comment[], writes: (c: Comment) => boolean): Comment[] {
  const there = new Set(now.map((c) => c.id)), gone = new Map(was.filter((c) => !there.has(c.id)).map((c) => [c.id, c])), stay = new Set<Comment>();
  for (const c of gone.values()) if (writes(c)) for (let x: Comment | undefined = c; x; x = x.parent_id === null ? undefined : gone.get(x.parent_id)) stay.add(x);
  return stay.size ? [...now, ...[...stay].map((c) => ({ ...c, resolved: false, deleted: true }))].sort((a, b) => a.id - b.id) : now;
}
