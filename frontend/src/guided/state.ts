/** Which page a review opens on, and what it says of the explanation being made (spec 2026-12-24-guided-read §3). Pure. */
import type { GuidedState, ReviewDetail } from "../api";
import type { Home } from "../workspace/address";
import type { SlidesView } from "../slides/types";
import type { ReadView } from "./types";

/** What the review's own address opens: the guided read's page, which is the Changes page while there is no read. */
export function homeOf(d: Pick<ReviewDetail, "mode" | "guided"> | null): Home {
  const g = d?.guided;
  return g && (g.read || g.state === "waiting" || g.state === "making" || g.state === "failed") ? "guided" : "whole";
}

/** One stay on the review: the address it is at, what the review's own address opens there, and whether the review was one without
 * AI (`changes`). */
export interface Visit { key: string; home: Home; changes: boolean }

/** The visit after a look at the review, or a step to another address (`key`). A page never swaps under its reader, so a visit
 * keeps the home it opened with, whatever becomes of the review, until the reader leaves it; `guidedAddress`: the address is
 * still one of the guided read or its changes. `latest`: the home the review has now. */
export function visitOf(was: Visit | null, now: { key: string; latest: Home; guidedAddress: boolean; changes: boolean }): Visit {
  const { key, latest, changes } = now;
  if (was?.changes && latest === "guided") return { key, home: "guided", changes: false };       // the same page, with a line above
  if (was?.key === key) return was;
  if (was?.home === "guided" && now.guidedAddress) return { ...was, key };
  return { key, home: latest, changes };
}

/** `act`: what the owner can do about it: try again, or run the review again where another try would be refused. */
export interface StateLine { text: string; act: "retry" | "rerun" | null }

/** How it begins what is missing from a read (`PARTLY` of making.py). */
const PARTLY = "some of it couldn't be written";
/** Whether a read there is stands in for one that couldn't be made. */
export const retryFailed = (g: GuidedState) => g.state === "failed" || g.kept;
const sentence = (text: string, why: string) => (why ? `${text}: ${why}${/[.!?]$/.test(why) ? "" : "."}` : `${text}.`);

/** The line above the page; null: nothing to say. `shown`: a read is on the screen, which may be older than the review's last
 * run. `failed`: the review's own run failed. `same`: a new read has just been made, and says what this one says. Why something
 * failed is told in a server's words, to the owner alone. */
export function stateLine(g: GuidedState, { owner, failed, shown, same = false }:
  { owner: boolean; failed: boolean; shown: boolean; same?: boolean }): StateLine | null {
  const act = !owner ? null : failed ? "rerun" : "retry";
  if (g.state === "waiting" || g.state === "making")
    return { text: shown ? "A new explanation is being written. This one stays until you open the new one." : "The explanation is being written.", act: null };
  if ((g.state === "off" || g.state === "old") && !g.read)   // it was turned off, or run without one, while the page was open
    return { text: shown ? "No new explanation is being written. This is the one from before." : "No explanation is being written any more.",
             act: g.state === "old" ? act : null };
  if (g.state === "failed" && !shown) return { text: sentence("The explanation failed", owner ? g.why : ""), act };
  if (retryFailed(g))
    return { text: `${sentence("A new explanation couldn't be written", owner ? g.why : "")} This is the one from before.`, act };
  if (same) return { text: "A new explanation was made. It says the same as this one.", act: null };
  if (g.state === "ready" && owner && g.why.startsWith(PARTLY)) return { text: sentence(g.why[0].toUpperCase() + g.why.slice(1), ""), act };
  return null;
}

/** What a page that never swaps under its reader offers to show. */
export type Offer = "read" | "scenes";
/** What a review opens on: its slides, or the page they take the place of. */
export type Shown = SlidesView | ReadView;
export const OFFERED: Record<Offer, { first: string; again: string }> = {
  read: { first: "The explanation is ready.", again: "A new explanation is ready." },
  scenes: { first: "The explanation is ready.", again: "The animations are ready." },
};

/** What people do while the page is open, which is shown without a word (`useGuided`): a finding's state, who reviewed a batch, who confirmed
 * something, and all that the creator alone gets. */
const DONE = new Set(["state", "reviewed_by", "by", "points", "more"]);

/** What `next` has that the read on the screen (null: none yet) doesn't; null: nothing worth a word. The long page shows no scenes, so it
 * leaves them out. */
export function offerOf(shown: Shown | null, next: Shown): Offer | null {
  const bare = (v: Shown, scenes = false) => JSON.stringify(v, (k, x) => (DONE.has(k) || (!scenes && (k === "scene" || k === "none_because")) ? undefined : x));
  if (!shown || bare(shown) !== bare(next)) return "read";
  return "role" in next && bare(shown, true) !== bare(next, true) ? "scenes" : null;
}
