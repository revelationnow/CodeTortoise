/** What the creator reads of an animation, and can do with it (spec 2026-12-27-issue-then-solution §5). Pure. */
import type { SceneRow, Scenes, SceneView, SlidesView } from "./types";

/** Which animation: of a batch, by the key of its slide, or of one of its points. */
export interface Place { slide: string; point: string }
/** "wish": Change something; "other": Another idea; "show": the new one, which is there. */
export type Do = "use" | "remove" | "undo" | "wish" | "other" | "animate" | "show";
export const NAMES: Record<Do, string> = { use: "Use this", remove: "Remove", undo: "Undo", wish: "Change something", other: "Another idea", animate: "Animate it", show: "Show it" };
/** `first`: what has a button; `menu`: what is behind the ⋯; `off`: why those that need the model can't be pressed, "": they can. */
export interface Says { text: string; first: Do[]; menu: Do[]; off: string }

export const MOST_WISH = 300;
const NONE = "No animation";
/** Whether there is no more to say than that there is none. */
export const isBare = (s: Says): boolean => s.text === NONE && !s.first.length;
const SPENT = "This review has used its AI calls for changing animations.";
const DRAWS: ReadonlySet<Do> = new Set(["wish", "other", "animate"]);
export const isOff = (s: Says, d: Do): boolean => s.off !== "" && DRAWS.has(d);

/** `here`: what is on the screen: its own animation, its batch's in place of a point's, or none. `fresh`: there is another by now, or none any
 * more. `how` null: the server hasn't told yet. `by`: who confirmed what is on the screen. */
export function sceneSays({ row, how, here, fresh, point, by, me }:
  { row: SceneRow | undefined; how: Scenes | null; here: "own" | "batch" | "none"; fresh: "" | "new" | "gone"; point: boolean; by: string; me: string }): Says {
  const own = here === "own", model = !!how?.on, off = model && how.left < how.needs ? SPENT : "", just = (text: string, first: Do[] = [], menu: Do[] = []): Says => ({ text, first, menu, off });
  const confirmed = (who: string) => `Confirmed by ${who === me ? "you" : who}.`, plain = point ? "Suggested by AI. Only you see it." : "Suggested by AI. You haven't confirmed it.";
  const none = here === "batch" ? "This shows the whole batch." : NONE;
  if (fresh) return just(fresh === "gone" ? "This animation was removed." : own ? "The new animation is ready." : "The animation is ready.", ["show"]);
  if (!how) return just(own ? (by ? confirmed(by) : plain) : none);
  if (row?.drawing) return just(own ? "Drawing it again" : "Drawing it");
  if (row?.state === "removed") return just(own ? "This animation was removed." : "You removed the animation.", ["undo"]);
  if (!own) return just(row?.why || none, point && model ? ["animate"] : []);
  if (!row?.key) return just(by ? confirmed(by) : plain);
  const used = row.state === "used", redrawn = row.state === "redrawn" && row.undo, shownUndo = redrawn && !row.why;
  const text = row.why || (used ? confirmed(row.by) : !redrawn ? plain : row.wish ? `Changed as you asked: ${row.wish}` : "This is another idea, as you asked.");
  return just(text, [...(used || point ? [] : ["use" as const]), ...(shownUndo ? ["undo" as const] : [])],
    [...(model ? ["wish" as const, "other" as const] : []), "remove", ...(row.undo && !shownUndo ? ["undo" as const] : [])]);
}

export const rowAt = (how: Scenes | null, at: Place): SceneRow | undefined => how?.scenes.find((r) => r.slide === at.slide && r.point === at.point);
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
