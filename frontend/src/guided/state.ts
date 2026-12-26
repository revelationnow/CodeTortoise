/** Which page a review opens on, and what it says of the explanation being made (spec 2026-12-24-guided-read §3). Pure. */
import type { GuidedState, ReviewDetail } from "../api";
import type { Home } from "../workspace/address";
import type { ReadView } from "./types";

/** What the review's own address opens: the guided read's page, which is the Changes page while there is no read. */
export function homeOf(d: Pick<ReviewDetail, "mode" | "guided"> | null): Home {
  const g = d?.guided;
  return g && (g.read || g.state === "waiting" || g.state === "making" || g.state === "failed") ? "guided" : "whole";
}

/** `act`: what the owner can do about it: try again, or run the review again where another try would be refused. */
export interface StateLine { text: string; act: "retry" | "rerun" | null }

/** How the server begins the reason when the animated scenes failed, not the read. The page shows no scenes yet. */
const SCENES = "the animated scenes";
const sentence = (text: string, why: string) => (why ? `${text}: ${why}${/[.!?]$/.test(why) ? "" : "."}` : `${text}.`);

/** The line above the page; null: nothing to say. `shown`: a read is on the screen, which may be older than the review's last
 * run. `failed`: the review's own run failed. */
export function stateLine(g: GuidedState, { owner, failed, shown }: { owner: boolean; failed: boolean; shown: boolean }): StateLine | null {
  const act = !owner ? null : failed ? "rerun" : "retry";
  if (g.state === "waiting" || g.state === "making")
    return { text: shown ? "A new explanation is being written. This one stays until you open the new one." : "The explanation is being written.", act: null };
  if (g.state === "failed" && !shown) return { text: sentence("The explanation failed", g.why), act };
  if (g.state === "failed" || (g.state === "ready" && g.why && !g.why.startsWith(SCENES)))
    return { text: `${sentence("A new explanation couldn't be written", owner ? g.why : "")} This is the one from before.`, act };
  return null;
}

/** What a page that never swaps under its reader offers to show. */
export type Offer = "read";
export const OFFERED: Record<Offer, { first: string; again: string }> = {
  read: { first: "The explanation is ready.", again: "A new explanation is ready." },
};

/** What `next` has that the read on the screen (null: none yet) doesn't; null: nothing worth a word. Scenes are left out of the
 * comparison as long as the page shows none. */
export function offerOf(shown: ReadView | null, next: ReadView): Offer | null {
  const bare = (v: ReadView) => JSON.stringify(v, (k, x) => (k === "scene" || k === "none_because" ? undefined : x));
  return shown && bare(shown) === bare(next) ? null : "read";
}
