import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { Guided } from "../guided/useGuided";
import { pollLoop } from "../lib/poll";
import { useViewer } from "../viewer";
import { type Do, type Place, rowAt, sceneSays, type Says, sceneAt } from "./scenes";
import type { Scenes, SceneView, SlidesView } from "./types";
import { useOnce } from "./useOnce";

/** The animations of the review for its creator. `there`: the explanation that the page can be updated to; null: there is a new one, which may be of
 * other code. `shared`: whether reviewers have the review. */
export interface Changing { how: Scenes | null; there: SlidesView | null; tell: (how: Scenes) => void; take: Guided["take"]; show: Guided["show"]; id: number; shared: boolean }
export const ScenesContext = createContext<Changing | null>(null);

/** Asks how far they are when the page opens, when another explanation or its animations come (`stage`: how far these are), and while one is being
 * drawn. */
export function useScenes(id: number, guided: Guided, on: boolean, shared: boolean, stage: string): Changing | null {
  const [how, tell] = useState<Scenes | null>(null), { latest, load, take, show, offer } = guided;
  const look = useCallback(() => api.scenes(id).then(tell), [id]);
  useEffect(() => { if (on) look().catch(() => { /* asked again below */ }); }, [on, look, latest, stage]);
  const waits = on && (!how || how.scenes.some((r) => r.drawing));
  useEffect(() => (waits ? pollLoop(look, 1500) : undefined), [waits, look]);
  const is = how && JSON.stringify(how.scenes.map((r) => [r.slide, r.point, r.tag, r.state])), was = useRef(is);
  useEffect(() => {                                        // something was done in another window
    if (was.current !== null && is !== was.current) load();
    was.current = is;
  }, [is, load]);
  const there = offer === "read" ? null : latest;
  return useMemo(() => (on ? { how, there, tell, take, show, id, shared } : null), [on, how, there, take, show, id, shared]);
}

/** What the creator can do with the animation at one place of the page. `asked`: what they wished for when it brought nothing. */
export interface Own extends Says { at: Place; busy: boolean; key: string; asked: string; run: (what: Exclude<Do, "wish">) => Promise<boolean>; ask: (wish: string) => Promise<void> }

/** `at` null: nobody does anything there. `scene`: what is on the screen; `here`: whose it is. */
export function useOwn(at: Place | null, scene: SceneView | null, here: "own" | "batch" | "none"): Own | null {
  const all = useContext(ScenesContext), me = useViewer()?.user ?? "", place = at ?? { slide: "", point: "" }, once = useOnce(`scene ${place.slide} ${place.point}`);
  if (!all || !at) return null;
  const { id, how, there, take, show, shared } = all, row = rowAt(how, at, (here === "own" && scene?.key) || ""), tag = (here === "own" && scene?.tag) || "", key = row?.key ?? "", step = row?.step ?? "";
  const says = sceneSays({ row, how, here, tag, there: there && (sceneAt(there, at)?.tag ?? ""), point: at.point !== "", by: scene?.by ?? "", me, shared });
  const settle = (what: "use" | "remove" | "undo" | "show") => api.settleScene(id, key, what, what === "show" ? row!.ready : tag, step).then(async (how) => { await take(at); all.tell(how); },
    (e: unknown) => { api.scenes(id).then(all.tell, () => { /* the refusal says enough */ }); throw e; });           // another window was first
  return {
    ...says, text: once.refused || says.text, full: once.refused || says.full, at, key, busy: once.busy, asked: row?.why ? row.asked : "",
    run: (what) => {
      if (what === "update") { once.clear(); show(at); return Promise.resolve(true); }
      return once.run(() => (what === "animate" ? api.animatePoint(id, at.point).then(all.tell) : what === "other" ? api.redrawScene(id, key, "").then(all.tell) : settle(what)), "It could not be done.");
    },
    ask: (wish) => { once.clear(); return api.redrawScene(id, key, wish).then(all.tell); },
  };
}
