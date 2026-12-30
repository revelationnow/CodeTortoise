/** Which page a review opens on, and what it says of the explanation being made (spec 2026-12-24-guided-read §3). Pure. */
import type { GuidedState, ReviewDetail } from "../api";
import type { Home } from "../workspace/address";
import { changedAt, type Place, sceneAt, withScene } from "../slides/scenes";
import { changedAnswers, changedTexts, type TextAt, withText } from "../slides/texts";
import type { ReadOf, SlidesView } from "../slides/types";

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

/** `act`: what the owner can do about it: try again, or run the review again where another try would be refused. `short`: what a
 * phone's bar has room for. */
export interface StateLine { text: string; short: string; act: "retry" | "rerun" | null }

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
    return { text: shown ? "A new explanation is being written. This one stays until you open the new one." : "The explanation is being written.", short: "Being written", act: null };
  if ((g.state === "off" || g.state === "old") && !g.read)   // it was turned off, or run without one, while the page was open
    return { text: shown ? "No new explanation is being written. This is the one from before." : "No explanation is being written any more.",
             short: "None to come", act: g.state === "old" ? act : null };
  if (g.state === "failed" && !shown) return { text: sentence("The explanation failed", owner ? g.why : ""), short: "Not written", act };
  if (retryFailed(g))
    return { text: `${sentence("A new explanation couldn't be written", owner ? g.why : "")} This is the one from before.`, short: "Not written", act };
  if (same) return { text: "A new explanation was made. It says the same as this one.", short: "Same as before", act: null };
  if (g.state === "ready" && owner && g.why.startsWith(PARTLY)) return { text: `${g.why[0].toUpperCase()}${g.why.slice(1).replace(/\.$/, "")}.`, short: "Partly written", act };
  return null;
}

/** What a page that never swaps under its reader offers to show. "texts": some of its texts are others, and all else is the same. */
export type Offer = "read" | "texts" | "scenes" | "changed";
const OFFERED: Record<Offer, { first: string; again: string }> = {
  read: { first: "The explanation is ready.", again: "A new explanation is ready." },
  texts: { first: "The explanation is ready.", again: "The explanation has changed." },
  scenes: { first: "The explanation is ready.", again: "The animations are ready." },
  changed: { first: "The explanation is ready.", again: "The animations have changed." },
};

/** What people do while the page is open, which is shown without a word (`useGuided`): what became of a finding or a point, by whom and in what
 * words, which checks look fine, who reviewed a batch, who confirmed something. What reviewers read of a point goes with the text or the animation that it is of. */
const DONE = new Set(["state", "reviewed_by", "by", "said", "again", "marked", "reads"]);
/** What the server says of the making. It changes while the old explanation is still all there is, and no page shows it. */
const TOLD = "notes";

/** What an offer says. Where one batch alone has another text, it is named. */
export function offered(offer: Offer, shown: SlidesView | null, next: SlidesView | null): string {
  if (!shown) return OFFERED[offer].first;
  const of = offer === "texts" && next ? new Set([...changedTexts(shown, next).map((t) => t.slide), ...changedAnswers(shown, next)]) : new Set<string>(), one = of.size === 1 && shown.batches.find((b) => of.has(b.key));
  return one ? `The explanation of ${one.short} has changed.` : OFFERED[offer].again;
}

/** Whether what both say of a file is the same: a text or an animation may lead to one that the slides didn't name before. */
const sameFiles = (a: SlidesView["files"], b: SlidesView["files"]) => a === b || Object.keys(a).every((path) => !(path in b) || JSON.stringify(a[path]) === JSON.stringify(b[path]));

/** What `next` has that the slides on the screen (null: none yet) don't; null: nothing worth a word. The files by themselves, which every slide's
 * own code, texts and animations name, are a new explanation only where nothing that is offered here brought them. */
export function offerOf(shown: SlidesView | null, next: SlidesView): Offer | null {
  // what creators answered isn't a model's: without it an issue that no model wrote is none
  const bare = (v: SlidesView, scenes: boolean, texts: boolean) => JSON.stringify({ ...v, files: null }, (k, x) => (DONE.has(k) || k === TOLD || (!scenes && k === "scene") || k === "quotes" || k === "inferred" || (k === "issue" && !x?.tag) || (!texts && (k === "issue" || k === "solution")) ? undefined : x));
  if (!shown || bare(shown, false, false) !== bare(next, false, false) || !sameFiles(shown.files, next.files)) return "read";
  if (bare(shown, false, true) !== bare(next, false, true)) return changedTexts(shown, next).length ? "texts" : "read";
  if (shown.role !== "creator" && changedAnswers(shown, next).length) return "texts";                    // on their own side they see what they did
  if (bare(shown, true, true) === bare(next, true, true)) return Object.keys(next.files ?? {}).every((path) => path in shown.files) ? null : "read";       // what the page has besides is of something undone
  return changedAt(shown, next).some((at) => sceneAt(shown, at)) ? "changed" : "scenes";
}

/** What reviewers read at each point, of the text or the animation that is another now. */
function withReads(v: SlidesView, next: SlidesView, at: Place | TextAt): SlidesView {
  if (!isText(at) && at.point) return v;                   // a point's own animation is the creator's alone
  const of = isText(at) ? at.topic : "animation", now = new Map(next.batches.find((b) => b.key === at.slide)?.points?.map((p) => [p.key, p.reads.filter((r) => r.of === of)]));
  const reads = (all: ReadOf[], key: string) => ORDER.flatMap((x) => (x === of ? now.get(key) ?? [] : all.filter((r) => r.of === x)));
  return { ...v, batches: v.batches.map((b) => (b.key === at.slide && b.points ? { ...b, points: b.points.map((p) => ({ ...p, reads: reads(p.reads, p.key) })) } : b)) };
}
const ORDER: readonly ReadOf["of"][] = ["issue", "solution", "animation"];

export const isText = (at: Place | TextAt): at is TextAt => "topic" in at;
/** The page with this one text or animation as it is by now, and with the files that it names. While anything else differs, a new explanation too, the
 * slides on the screen keep theirs: by these their comments find their lines. */
export function putIn(shown: SlidesView, next: SlidesView, at: Place | TextAt): SlidesView {
  const v = isText(at) ? withText(shown, next, at) : withScene(shown, next, at);
  return v === shown ? v : { ...withReads(v, next, at), files: offerOf({ ...v, files: next.files }, next) ? { ...next.files, ...shown.files } : next.files };
}
