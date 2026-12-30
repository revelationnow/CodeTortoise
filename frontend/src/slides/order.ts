/** The one way through a review (spec 2026-12-27-issue-then-solution §3): the overview, then every topic of every batch, and back.
 * Pure. */
import type { PageSide } from "../workspace/address";
import type { Slide, SlidesView, TopicView } from "./types";

/** Where the reader is. `batch`: its number, null on the overview; `topic`: which of its topics, or of the creator's points, from 0. `side`: it
 * stands on that side of the creator's page, not on this one. */
export interface Spot { batch: number | null; topic: number; side?: PageSide }
/** Where Next goes, and the two lines it says so in. `quiet`: the reader has been through all of it. */
export interface Next { to: Spot; first: string; second: string; quiet?: boolean }

/** One of the two ways through a review: its topics, for a reviewer, or its points, for its creator (`SETTLING` of points.ts). */
export interface Way {
  /** What a batch has to read, in order: what a mark of having read it goes by, its title, and what the page says when it opens. */
  stopsIn: (s: Slide) => { id: string; title: string; says: string }[];
  /** `done`: whether the reader has reviewed a batch; `read`: whether they have had something open. */
  next: (v: SlidesView, at: Spot, done: (key: string) => boolean, read: (id: string) => boolean) => Next | null;
  back: (v: SlidesView, at: Spot) => Spot | null;
  /** What the address calls a stop of a batch, and which one it calls so. */
  spotOf: (s: Slide, topic: number) => string | undefined;
  topicAt: (s: Slide, spot: string | undefined) => number;
}

export const allReviewed = (n: number) => (n === 1 ? "Reviewed" : `All ${n} reviewed`);
const OVERVIEW: Spot = { batch: null, topic: 0 };

/** What a batch tells, in order: its issue, then its solution. Empty where nothing explains it. */
export const topicsOf = (s: Slide): TopicView[] => [s.issue, s.solution].filter((t) => t !== null);
/** The number of the stop with the changed code that no batch holds. */
export const OTHER = 0;
/** All that Next leads through: the batches, and then the changed code that is in none, if there is any. */
export function stopsOf(v: SlidesView): Slide[] {
  if (!v.stray.length) return v.batches;
  const cls = [...new Set(v.stray.flatMap((f) => f.hunks.map((h) => h.cl)))].filter((cl) => cl !== null).sort((a, b) => a - b);
  return [...v.batches, { n: OTHER, key: "", title: "Changed code that is in no batch", short: "Other changes", kind: "changed", files: v.stray, reached: [], issue: null, solution: null, scene: null,
    changelists: cls.map((cl) => ({ cl, part: true, elsewhere: [], author_text: "" })), reviewed_by: [], points: null, more: null }];
}
/** A batch without a topic is a stop too: its code is there to read. */
const stops = (s: Slide): number => Math.max(1, topicsOf(s).length);

/** `done`: whether the reader has reviewed the batch of a key. The overview leads to the first that isn't, and a batch to the overview when all are. */
export function nextOf(v: SlidesView, at: Spot, done: (key: string) => boolean = () => false): Next {
  const n = v.batches.filter((b) => done(b.key)).length, all = v.batches.length, every = stopsOf(v);
  const i = every.findIndex((b) => b.n === at.batch), here = every[i], next = every[i + 1];       // -1, the overview: the first
  if (here && at.topic + 1 < stops(here))
    return { to: { batch: here.n, topic: at.topic + 1 }, first: "Next: the solution", second: topicsOf(here)[at.topic + 1].title };
  if (!here && n) {
    const left = v.batches.find((b) => !done(b.key));
    return left ? { to: { batch: left.n, topic: 0 }, first: "Continue with", second: left.short }
      : { to: { batch: next.n, topic: 0 }, first: allReviewed(all), second: "Look again", quiet: true };
  }
  if (here && next && next.n !== OTHER && n === all) return { to: OVERVIEW, first: "Back to the overview", second: allReviewed(all) };            // not to one that is done
  if (next) return { to: { batch: next.n, topic: 0 }, first: !here ? "Start with" : next.n === OTHER ? "Next" : "Next batch", second: next.short };
  return { to: OVERVIEW, first: "Back to the overview", second: !all ? "" : n === all ? allReviewed(all) : `${n} of ${all} reviewed` };
}

/** Where Back goes: the stop that Next came from; null on the overview. */
export function backOf(v: SlidesView, at: Spot): Spot | null {
  if (at.batch === null) return null;
  if (at.topic > 0) return { batch: at.batch, topic: at.topic - 1 };
  const every = stopsOf(v), last = every[every.findIndex((b) => b.n === at.batch) - 1];
  return last ? { batch: last.n, topic: stops(last) - 1 } : OVERVIEW;
}

/** A text that its creator had written again is another one to read. */
export const READING: Way = {
  stopsIn: (s) => topicsOf(s).map((t, i) => ({ id: `${s.key}|${t.tag && `${t.tag}|`}${i}`, title: t.title, says: `${t.name}: ${t.title}` })),
  next: nextOf, back: backOf,
  spotOf: (_, topic) => (topic > 0 ? "solution" : undefined),
  topicAt: (s, spot) => (spot === "solution" ? Math.max(0, topicsOf(s).length - 1) : 0),
};
