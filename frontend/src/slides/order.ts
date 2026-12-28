/** The one way through a review (spec 2026-12-27-issue-then-solution §3): the overview, then every topic of every batch, and back.
 * Pure. */
import type { Slide, SlidesView, TopicView } from "./types";

/** Where the reader is. `batch`: its number, null on the overview; `topic`: which of its topics, from 0. */
export interface Spot { batch: number | null; topic: number }
/** Where Next goes, and the two lines it says so in. */
/** `quiet`: the reader has been through all of it. */
export interface Next { to: Spot; first: string; second: string; quiet?: boolean }

export const allReviewed = (n: number) => (n === 1 ? "Reviewed" : `All ${n} reviewed`);
const OVERVIEW: Spot = { batch: null, topic: 0 };

/** What a batch tells, in order: its issue, then its solution. Empty where nothing explains it. */
export const topicsOf = (s: Slide): TopicView[] => [s.issue, s.solution].filter((t) => t !== null);
/** A batch without a topic is a stop too: its code is there to read. */
const stops = (s: Slide): number => Math.max(1, topicsOf(s).length);

/** `done`: whether the reader has reviewed the batch of a key. The overview leads to the first that isn't. */
export function nextOf(v: SlidesView, at: Spot, done: (key: string) => boolean = () => false): Next {
  const n = v.batches.filter((b) => done(b.key)).length, all = v.batches.length;
  const i = v.batches.findIndex((b) => b.n === at.batch), here = v.batches[i], next = v.batches[i + 1];       // -1, the overview: the first
  if (here && at.topic + 1 < stops(here))
    return { to: { batch: here.n, topic: at.topic + 1 }, first: "Next: the solution", second: topicsOf(here)[at.topic + 1].title };
  if (!here && n) {
    const left = v.batches.find((b) => !done(b.key));
    return left ? { to: { batch: left.n, topic: 0 }, first: "Continue with", second: left.short }
      : { to: { batch: next.n, topic: 0 }, first: allReviewed(all), second: "Look again", quiet: true };
  }
  if (next) return { to: { batch: next.n, topic: 0 }, first: here ? "Next batch" : "Start with", second: next.short };
  return { to: OVERVIEW, first: "Back to the overview", second: n === all ? allReviewed(all) : `${n} of ${all} reviewed` };
}

/** Where Back goes: the stop that Next came from; null on the overview. */
export function backOf(v: SlidesView, at: Spot): Spot | null {
  if (at.batch === null) return null;
  if (at.topic > 0) return { batch: at.batch, topic: at.topic - 1 };
  const last = v.batches[v.batches.findIndex((b) => b.n === at.batch) - 1];
  return last ? { batch: last.n, topic: stops(last) - 1 } : OVERVIEW;
}
