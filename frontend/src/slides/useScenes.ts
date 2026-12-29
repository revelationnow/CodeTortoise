import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { Guided } from "../guided/useGuided";
import { pollLoop } from "../lib/poll";
import { useViewer } from "../viewer";
import { type Do, type Place, rowAt, sceneSays, type Says, sameScene, sceneAt } from "./scenes";
import type { Scenes, SceneView, SlidesView } from "./types";
import { useOnce } from "./useOnce";

/** The animations of the review for its creator. `there`: the explanation with what was drawn since; null: there is none that belongs to the code
 * on the page. */
export interface Changing { how: Scenes | null; there: SlidesView | null; tell: (how: Scenes) => void; take: Guided["take"]; show: Guided["show"]; id: number }
export const ScenesContext = createContext<Changing | null>(null);

/** Asks how far they are when the page opens, when another explanation comes, and while one is being drawn. */
export function useScenes(id: number, guided: Guided, on: boolean): Changing | null {
  const [how, tell] = useState<Scenes | null>(null), { latest, load, take, show, offer } = guided;
  const look = useCallback(() => api.scenes(id).then(tell), [id]);
  useEffect(() => { if (on) look().catch(() => { /* asked again below */ }); }, [on, look, latest]);
  const waits = on && (!how || how.scenes.some((r) => r.drawing));
  useEffect(() => (waits ? pollLoop(look, 1500) : undefined), [waits, look]);
  const is = how && JSON.stringify(how.scenes.map((r) => [r.slide, r.point, r.tag, r.state])), was = useRef(is);
  useEffect(() => {                                        // one is ready, or something was done in another window
    if (was.current !== null && is !== was.current) load();
    was.current = is;
  }, [is, load]);
  const there = offer === "read" ? null : latest;
  return useMemo(() => (on ? { how, there, tell, take, show, id } : null), [on, how, there, take, show, id]);
}

/** What the creator can do with the animation at one place of the page. */
export interface Own extends Says { at: Place; busy: boolean; key: string; run: (what: Exclude<Do, "wish">) => Promise<boolean>; ask: (wish: string) => Promise<void> }

/** `at` null: nobody does anything there. `scene`: what is on the screen; `here`: whose it is. */
export function useOwn(at: Place | null, scene: SceneView | null, here: "own" | "batch" | "none"): Own | null {
  const all = useContext(ScenesContext), me = useViewer()?.user ?? "", place = at ?? { slide: "", point: "" }, once = useOnce(`scene ${place.slide} ${place.point}`);
  const row = rowAt(all?.how ?? null, place), what = JSON.stringify(scene?.scene ?? null), seen = useRef({ what: "", tag: "" });
  if (row && !row.drawing && seen.current.what !== what) seen.current = { what, tag: row.tag };          // that of the drawing which is looked at
  if (!all || !at) return null;
  const { id, how, there, take, show } = all, own = here === "own" ? scene : null, now = there ? sceneAt(there, at) : undefined;
  const fresh = now === undefined || sameScene(own, now) ? "" : now ? "new" : "gone", key = row?.key ?? "";
  const says = sceneSays({ row, how, here, fresh, point: at.point !== "", by: scene?.by ?? "", me });
  const settle = (what: "use" | "remove" | "undo") => api.settleScene(id, key, what, what === "undo" ? "" : seen.current.tag).then(async (how) => { await take(at); all.tell(how); });
  return {
    ...says, text: once.refused || says.text, at, key, busy: once.busy,
    run: (what) => {
      if (what === "show") { once.clear(); show(at); return Promise.resolve(true); }
      return once.run(() => (what === "animate" ? api.animatePoint(id, at.point).then(all.tell) : what === "other" ? api.redrawScene(id, key, "").then(all.tell) : settle(what)), "It could not be done.");
    },
    ask: (wish) => { once.clear(); return api.redrawScene(id, key, wish).then(all.tell); },
  };
}
