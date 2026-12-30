/** What the creator reads of an animation, and can do with it (spec 2026-12-27-issue-then-solution §5). Pure. */
import type { MissingScenes } from "../api";
import type { SceneRow, Scenes, SceneView, SlidesView } from "./types";

/** Which animation: of a batch, by the key of its slide, or of one of its points. */
export interface Place { slide: string; point: string }
/** "wish": Change something; "other": Another idea; "show": puts the new one, which waits on the server, in place; "update": the page gets what the
 * server has. */
export type Do = "use" | "remove" | "undo" | "wish" | "other" | "animate" | "missing" | "show" | "update";
export const NAMES: Record<Do, string> = { use: "Use this", remove: "Remove", undo: "Undo", wish: "Change something", other: "Another idea", animate: "Animate this point", missing: "Draw what is missing", show: "Show it", update: "Update" };
/** `first`: what has a button; `menu`: what is behind the ⋯; `off`: why those that need the model can't be pressed, "": they can; `full`: the
 * text where it needn't be short; `lives`: something is being done; `again`: it was tried before; `waits`: a new one is ready, or the first; `redone`: the one on the
 * screen is what the creator asked for, so there are two to choose from. */
export interface Says { text: string; full: string; first: Do[]; menu: Do[]; off: string; lives: boolean; again: boolean; waits: boolean; redone: boolean }

export const MOST_WISH = 300;
const NONE = "No animation";
/** Whether there is no more to say than that there is none. */
export const isBare = (s: Says): boolean => s.text === NONE && !s.first.length;
export const SPENT = "This review has used its AI calls for changing animations and texts.";
const TOO_FEW = "Not enough AI calls are left for changing an animation.";                          // but for a text, which needs fewer
const DRAWS: ReadonlySet<Do> = new Set(["wish", "other", "animate"]);
export const isOff = (s: Says, d: Do): boolean => s.off !== "" && DRAWS.has(d);
export const nameOf = (s: Says, d: Do): string => (d === "animate" && s.again ? "Try again" : d === "use" && !s.redone ? "Confirm" : NAMES[d]);

/** `here`: what is on the screen: its own animation, its batch's in place of a point's, or none. `tag`: of its own, "" where that has none; `there`:
 * of the one that the page can be updated to, null where a new explanation has to be opened for it. What the creator reads and can do goes by the
 * one on the screen, and they do nothing with one that isn't there. `how` null: the server hasn't told yet. `by`: who confirmed what is on
 * the screen; `shared`: whether reviewers have the review; `lacks`: set where this one couldn't be made, or is on its way. */
export function sceneSays({ row, how, here, tag, there, point, by, me, shared, lacks = null }:
  { lacks?: MissingScenes | null; row: SceneRow | undefined; how: Scenes | null; here: "own" | "batch" | "none"; tag: string; there: string | null; point: boolean; by: string; me: string; shared: boolean }): Says {
  const own = here === "own", redrawn = row?.state === "redrawn" && row.undo, model = !!how?.on, off = model && how.left < how.needs ? (how.writes && how.left >= how.writing_needs ? TOO_FEW : SPENT) : "", present = row?.tag ?? "";
  const just = (text: string, first: Do[] = [], menu: Do[] = [], more: Partial<Says> = {}): Says => ({ text, full: text, first, menu, off, lives: false, again: false, waits: false, redone: !!redrawn, ...more });
  const confirmed = (who: string) => `Confirmed by ${who === me ? "you" : who}.`, plain = point ? "Suggested by AI. Only you see it." : "Suggested by AI. If you press nothing, reviewers get it, marked as not confirmed.";
  const none = here === "batch" ? "This shows the whole batch." : NONE;
  const lacked = (): Says | null => {
    if (!lacks) return null;
    const its = here === "batch" ? "The animation of this point" : "This animation";
    if (lacks.drawing) return just(`${its} is being drawn. You can go on meanwhile.`, [], [], { lives: true });
    const text = `${its} is missing. ${lacks.why}`.trim();
    return lacks.can ? just(text, ["missing"]) : point && model ? just(off || text, ["animate"]) : just(text);
  };
  if (!how) return own ? just(by ? confirmed(by) : plain) : lacked() ?? just(none);
  if (tag !== present) {
    if (there === null) return just(!own ? "The animation is in the new explanation." : `This is the animation from before. ${present ? "The present one is in the new explanation." : row ? "The new explanation has none here." : "There is a new explanation."}`);
    return just(!present ? "This animation was removed." : own ? "This animation has changed." : "The animation is ready.", there === present ? ["update"] : [], [], { waits: !!present && !own && there === present });
  }
  if (row?.drawing) return just(`${own ? "Drawing it again" : "Drawing it"}. You can go on meanwhile.`, [], [], { lives: true });
  const used = row?.state === "used", first: Do[] = used || point ? [] : ["use"];
  const menu: Do[] = own ? [...(model ? ["wish" as const, "other" as const] : []), "remove"] : [], undo: Do[] = row?.undo ? ["undo"] : [];
  if (row?.ready) {
    const others = own ? [...first, ...menu, ...undo] : undo, theirs = shared && !point;
    if (there === null) return just("A new animation is ready. It is in the new explanation.", [], others, { waits: true });       // which has a "Show it" itself
    const text = row.state === "removed" ? `You removed it. A new animation is ready${theirs ? ": reviewers have none until you press Show it" : ""}.`
      : used ? `${confirmed(row.by)} A new animation is ready${theirs ? ": reviewers keep this one until you press Show it" : ""}.`
      : `The new animation is ready.${own && theirs ? " Reviewers keep this one until you press Show it." : ""}`;
    return just(text, ["show"], others, { waits: true });
  }
  if (row?.state === "removed") return just("You removed the animation.", ["undo"]);
  const lacking = own || row?.why ? null : lacked();
  if (lacking) return lacking;
  if (!own) return !point || !model ? just(row?.why || none) : just([row?.why, off].filter(Boolean).join(" ") || none, ["animate"], [], { again: !!row?.why });
  if (!row?.key) return just(by ? confirmed(by) : plain);
  if (row.why) {
    const stands = used ? confirmed(row.by) : point ? "Only you see it." : "You haven't confirmed it.";
    if (!row.short) return just(`${row.why} This one stays.`, first, [...menu, ...undo], { full: `${row.why} This one stays. ${stands}` });
    return just(`${row.short}, so this one stays. ${stands}`, first, [...menu, ...undo], { full: `${row.why} This one stays. ${stands}` });
  }
  if (used || !redrawn) return just(used ? confirmed(row.by) : plain, first, [...menu, ...undo]);
  const asked = row.wish ? `Changed as you asked: ${row.wish}` : "This is another idea, as you asked.";
  return just(point ? asked : `If you press nothing, reviewers get this one, marked as not confirmed. ${asked}`, [...first, ...undo], menu);
}

/** A new drawing that waits where the creator isn't, and the batch that they find it in; null: none does. `at`: where they are. */
export function readyElsewhere(how: Scenes | null, v: SlidesView, at: Place | null): { text: string; at: Place; batch: number } | null {
  for (const r of how?.scenes ?? []) {
    const s = r.ready && !(r.slide === at?.slide && r.point === at.point) ? v.batches.find((b) => b.key === r.slide) : undefined;
    if (s) return { text: `Your new animation for ${s.short} is ready.`, at: { slide: r.slide, point: r.point }, batch: s.n };
  }
  return null;
}

/** How far the animation at one place is. A new explanation may give the batch another key: then a point's goes by the point, and a batch's by the `key`
 * of what is on the screen. */
export const rowAt = (how: Scenes | null, at: Place, key: string): SceneRow | undefined => how?.scenes.find((r) => r.slide === at.slide && r.point === at.point)
  ?? how?.scenes.find((r) => (at.point ? r.point === at.point : !r.point && key !== "" && r.key === key));
export const sceneAt = (v: SlidesView, at: Place): SceneView | null | undefined => {
  const s = v.batches.find((b) => b.key === at.slide);
  return at.point ? s?.points?.find((p) => p.key === at.point)?.scene : s?.scene;
};
/** Whether two are one drawing, whoever confirmed it. */
export const sameScene = (a: SceneView | null | undefined, b: SceneView | null | undefined): boolean => a === b || !!a && !!b && JSON.stringify({ ...a, by: "" }) === JSON.stringify({ ...b, by: "" });

/** The page with this one animation as it is by now. */
export function withScene(shown: SlidesView, next: SlidesView, at: Place): SlidesView {
  const scene = sceneAt(next, at);
  if (scene === undefined) return shown;
  return { ...shown, batches: shown.batches.map((b) => (b.key !== at.slide ? b : at.point ? { ...b, points: b.points && b.points.map((p) => (p.key === at.point ? { ...p, scene } : p)) } : { ...b, scene })) };
}
/** Every animation that a page has, by its place. */
const placesOf = (v: SlidesView): Place[] => v.batches.flatMap((b) => [{ slide: b.key, point: "" }, ...(b.points ?? []).map((p) => ({ slide: b.key, point: p.key }))]);
/** Those that are others by now. */
export const changedAt = (shown: SlidesView, next: SlidesView): Place[] => placesOf(shown).filter((at) => { const now = sceneAt(next, at); return now !== undefined && !sameScene(sceneAt(shown, at), now); });
