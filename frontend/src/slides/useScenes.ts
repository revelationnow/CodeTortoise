import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { draftsOf } from "../lib/drafts";
import { api, type GuidedState, type MissingScenes } from "../api";
import type { ReadTicks } from "../reading/plan";
import type { Guided } from "../guided/useGuided";
import { pollLoop } from "../lib/poll";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { type Do, type Place, rowAt, sceneSays, type Says, sceneAt } from "./scenes";
import { type TextAt, type TextDo, textRowAt, textSays, type TextSays, textTag } from "./texts";
import type { Scenes, SceneView, SlidesView, TopicView } from "./types";
import { textWishKey, wishKey } from "./places";
import { useOnce, useWhile } from "./useOnce";

/** The animations of the review, and its texts, for its creator. `latest`: the explanation that `how` is of; `there`: the same where the page can be updated to it;
 * null: it is a new one, which may be of other code. `shared`: whether reviewers have the review. `missing`: those that are missing or on their way; `state`: how far all are. */
export interface Changing { state: GuidedState["scenes"]; how: Scenes | null; latest: SlidesView | null; there: SlidesView | null; tell: (how: Scenes) => void; take: Guided["take"]; during: Guided["during"]; show: Guided["show"]; id: number; shared: boolean; missing: MissingScenes | null; drawMissing: () => Promise<unknown> }
export const ScenesContext = createContext<Changing | null>(null);

/** Asks how far they are when the page opens, when another explanation or its animations come or the same one does again (`heard`), and while one is being drawn or written; and when somebody may have
 * approved a batch: the creator (`ticks`, their own), or others while they were away, for
 * which `ticks` are fetched again at their return. The slides don't say when who had approved it before does so again. */
export function useScenes(id: number, guided: Guided, on: boolean, shared: boolean, ticks: ReadTicks | null, missing: MissingScenes | null, state: GuidedState["scenes"], drawMissing: () => Promise<unknown>): Changing | null {
  const [how, setHow] = useState<Scenes | null>(null), asked = useRef(0), { latest, heard, load, take, during, show, offer } = guided;
  const last = useRef<Promise<void>>(Promise.resolve()), tell = useCallback((how: Scenes) => { asked.current++; last.current = Promise.resolve(); setHow(how); }, []);
  /** An answer that was overtaken is old: who waits for it waits for the one that overtook it. */
  const look = useCallback((): Promise<void> => { const n = ++asked.current; return (last.current = api.scenes(id).then((how) => { if (n !== asked.current) return last.current; setHow(how); })); }, [id]);
  useEffect(() => { if (on) look().catch(() => { /* asked again below */ }); }, [on, look, latest, heard, ticks]);
  const [lacks, setLacks] = useState(missing);             // those that come stand as on their way until it is told what came
  const held = !!lacks?.drawing && !missing?.drawing;
  useEffect(() => {
    if (!on || !held) { setLacks(missing); return; }
    let here = true;
    look().catch(() => { /* asked again at the next look */ }).then(() => { if (here) setLacks(missing); });
    return () => { here = false; };
  }, [on, look, missing, held]);                            // eslint-disable-line react-hooks/exhaustive-deps
  const waits = on && (!how || how.scenes.some((r) => r.drawing) || how.texts.some((r) => r.writing));
  useEffect(() => (waits ? pollLoop(look, 1500) : undefined), [waits, look]);
  const me = useViewer()?.user ?? "";
  useEffect(() => {                                        // a wish that was sent when the page was left
    const drafts = draftsOf(id, me);
    for (const r of how?.scenes ?? []) drafts.asked(wishKey(r), r.asked, r.drawing);
    for (const r of how?.texts ?? []) drafts.asked(textWishKey(r), r.asked, r.writing);
  }, [id, me, how]);
  const is = how && JSON.stringify([how.scenes.map((r) => [r.slide, r.point, r.tag, r.state]), how.texts.map((r) => [r.slide, r.topic, r.tag])]), was = useRef(is);
  useEffect(() => {                                        // something was done in another window
    if (was.current !== null && is !== was.current) load();
    was.current = is;
  }, [is, load]);
  const there = offer === "read" ? null : latest;
  return useMemo(() => (on ? { how, latest, there, tell, take, during, show, id, shared, missing: held ? lacks : missing, state, drawMissing } : null), [on, how, latest, there, tell, take, during, show, id, shared, missing, held, lacks, state, drawMissing]);
}

/** What the creator can do with the animation at one place of the page. `asked`: what they wished for when it brought nothing. */
export interface Own extends Says { at: Place; busy: boolean; key: string; asked: string; run: (what: Exclude<Do, "wish">) => Promise<boolean>; ask: (wish: string) => Promise<void> }

/** `at` null: nobody does anything there. `scene`: what is on the screen; `here`: whose it is. */
export function useOwn(at: Place | null, scene: SceneView | null, here: "own" | "batch" | "none"): Own | null {
  const all = useContext(ScenesContext), me = useViewer()?.user ?? "", place = at ?? { slide: "", point: "" }, once = useOnce(`scene ${place.slide} ${place.point}`);
  useWhile(once, JSON.stringify([all?.state, all?.missing]), useWs().data.detail);
  if (!all || !at) return null;
  const { id, how, there, take, during, show, shared, missing } = all, row = rowAt(how, at, (here === "own" && scene?.key) || ""), tag = (here === "own" && scene?.tag) || "", key = row?.key ?? "", step = row?.step ?? "";
  const says = sceneSays({ row, how, here, tag, there: there && (sceneAt(there, at)?.tag ?? ""), point: at.point !== "", by: scene?.by ?? "", me, shared,
    lacks: missing?.at.some((x) => x.point === at.point && (at.point !== "" || x.slide === at.slide)) ? missing : null });
  const settle = (what: "use" | "remove" | "undo" | "show") => during(at, api.settleScene(id, key, what, what === "show" ? row!.ready : tag, step).then(async (how) => { await take(at); all.tell(how); },
    (e: unknown) => { api.scenes(id).then(all.tell, () => { /* the refusal says enough */ }); throw e; }));           // another window was first
  return {
    ...says, text: once.refused || says.text, full: once.refused || says.full, at, key, busy: once.busy, asked: row?.why ? row.asked : "",
    run: (what) => {
      if (what === "update") { once.clear(); show(at); return Promise.resolve(true); }
      return once.run(() => (what === "missing" ? all.drawMissing() : what === "animate" ? api.animatePoint(id, at.point).then(all.tell) : what === "other" ? api.redrawScene(id, key, "").then(all.tell) : settle(what)), "It could not be done.");
    },
    ask: (wish) => { once.clear(); return api.redrawScene(id, key, wish).then(all.tell); },
  };
}

/** The same with a text of a batch. `before`: who reviewed the batch while another text stood there; `there`: the text that the page can be updated to, null: the
 * one on the screen is it; `edit`: what they wrote by hand in the place of the one with this tag. */
export interface OwnText extends TextSays { at: TextAt; busy: boolean; asked: string; before: string[]; shared: boolean; there: TopicView | null; run: (what: Exclude<TextDo, "again" | "edit">) => Promise<boolean>; update: () => void; edit: (title: string, text: string, from: string) => Promise<void>; ask: (wish: string) => Promise<void> }

/** `at` null: nobody does anything there. `tag`: of the text on the screen. */
export function useOwnText(at: TextAt | null, tag: string): OwnText | null {
  const all = useContext(ScenesContext), once = useOnce(`text ${at?.slide} ${at?.topic}`);
  useWhile(once, "", useWs().data.detail);
  if (!all || !at) return null;
  const { id, how, there, take, during, show, shared } = all, row = textRowAt(how, at, tag), says = textSays({ row, how, tag, there: there && textTag(there, at), shared });
  const failed = (e: unknown) => { api.scenes(id).then(all.tell, () => { /* the refusal says enough */ }); throw e; };                     // another window was first
  const other = there?.batches.find((b) => b.key === at.slide)?.[at.topic] ?? null, put = (act: Promise<Scenes>) => during(at, act.then(async (how) => { await take(at); all.tell(how); }, failed));
  return {
    ...says, text: once.refused || says.text, full: once.refused || says.full, at, busy: once.busy, asked: row?.why || row?.gone ? row.asked : "", before: row?.tag === tag ? row.before : [], shared, there: other?.tag && other.tag !== tag ? other : null, update: () => show(at),
    run: (what) => {
      if (what === "update") { once.clear(); show(at); return Promise.resolve(true); }
      return once.run(() => put(api.settleText(id, row!.batch, at.topic, what, what === "show" ? row!.ready : what === "mine" ? row!.mine! : tag, row!.step, tag)), "It could not be done.");
    },
    edit: async (title, text, from) => {
      once.clear();
      let to = row;
      if (!to && says.comes) { const now = await api.scenes(id); all.tell(now); to = textRowAt(now, at, tag); }        // it was run again a moment ago
      if (!to) throw new Error(says.comes ? "The review is being run again. Save this when that is done. Your words stay here." : "The present text is in the new explanation. Open that first. Your words stay here.");
      await put(api.editText(id, to.batch, at.topic, title, text, from));
    },
    ask: (wish) => { once.clear(); return api.rewriteText(id, row!.batch, at.topic, wish, tag).then(all.tell, failed); },
  };
}
