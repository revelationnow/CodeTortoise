/** How the line of a moment is reached: the call path that the scene names, else what is known of the function's callers. Pure. */
import type { Side } from "../scenes/Picture";
import { type Act, NEAR, runs } from "../scenes/scene";
import { type Called, calledAt, type Callers } from "./callers";
import type { At } from "./moment";
import type { SceneView, Stack } from "./types";

type Ran = ReturnType<typeof runs>[number];
/** `stack` null: no call path is known. `found`: it isn't the scene's, but the only calls that are known. `when`: whether the line runs now,
 * ran last, or nothing ran yet and this is the first path there will be. `still`: nothing runs here, it is of a function that is read. */
export interface Reach { at: At; stack: Stack | null; found: boolean; called: Called | null; when: "now" | "last" | "first"; still?: boolean }

const atOf = (v: SceneView, side: Side, r: Ran): At => ({ path: v.scene.code[r.excerpt ?? 0].path, side: side === "now" ? "after" : "before", line: r.line! });

function reachOf(v: SceneView, side: Side, r: Ran, all: Callers | null | undefined, when: Reach["when"]): Reach {
  const at = atOf(v, side, r), called = calledAt(all, at), named = r.stack ? v.stacks.find((s) => s.id === r.stack) ?? null : null;
  if (named && (named.frames.length > 1 || named.included_by)) return { at, stack: named, found: false, called, when };
  if (called?.way.length)
    return { at, called, when, found: true, stack: { id: "", side: at.side, goes_on: called.goes_on, included_by: "", frames: [...called.way, { name: called.name, path: at.path, line: null }] } };
  const by = !called && all?.included[at.path];
  return { at, called, when, found: false, stack: by ? { id: "", side: at.side, goes_on: false, included_by: by, frames: [{ name: "", path: at.path, line: null }] } : null };
}
/** A function that is read, without an animation: how the code reaches it, from the calls that were found. `name`: what the diff calls it. */
export function readReach(at: At, name: string, all: Callers | null | undefined): Reach {
  const called = calledAt(all, at), here = { name: called?.name ?? name, path: at.path, line: null };
  return { at, called, when: "now", still: true, found: !!called?.way.length, stack: { id: "", side: at.side, goes_on: !!called?.way.length && called.goes_on, included_by: "", frames: [...(called?.way ?? []), here] } };
}
/** Whether it says who called. */
const leads = (r: Reach) => (r.stack?.frames.length ?? 0) > 1;

/** At a moment of an act; null: nothing ran yet, and nothing that will has a known path. */
export function reachAt(v: SceneView, side: Side, told: Act, t: number, all: Callers | null | undefined): Reach | null {
  const begun = new Map<string, Ran>();
  let last: Ran | null = null;
  for (const r of runs(told)) if (t >= r.start - NEAR) {
    begun.delete(r.actor ?? "");
    begun.set(r.actor ?? "", r);
    if (r.line !== null) last = r;
  }
  const now = [...begun.values()].reverse().find((r) => r.line !== null);
  if (now) return reachOf(v, side, now, all, "now");
  if (last) return reachOf(v, side, last, all, "last");
  return paths(v, side, all).find(leads) ?? null;
}
const paths = (v: SceneView, side: Side, all: Callers | null | undefined): Reach[] =>
  runs(v.scene[side]!).filter((r) => r.line !== null).map((r) => reachOf(v, side, r, all, "first"));
/** All that a call stack will show of a scene, in both its acts, where that has more than a row. */
export const allPaths = (v: SceneView, all: Callers | null | undefined): Reach[] =>
  (["before", "now"] as const).flatMap((side) => (v.scene[side] ? paths(v, side, all) : [])).filter((r, i, rs) => rs.findIndex((x) => says(x) === says(r)) === i);
const says = (r: Reach) => JSON.stringify([r.at, r.stack?.frames, r.stack?.goes_on]);
/** Whether any line of an act has a call path: else one row is all that its call stack needs. */
export const anyPath = (v: SceneView, side: Side, all: Callers | null | undefined): boolean => paths(v, side, all).some(leads);
