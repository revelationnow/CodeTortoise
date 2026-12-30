import { type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Side } from "../scenes/Picture";
import Change, { type Now, type Target } from "./Change";
import { useCallers } from "./callers";
import { toDraft } from "./draft";
import { type At, linesAt, linesOf, valuesAt } from "./moment";
import { OTHER } from "./order";
import Player from "./Player";
import { allPaths, anyPath, reachAt } from "./reach";
import type { LineAt, SceneView, Slide } from "./types";
import { isBare, type Place } from "./scenes";
import { usePlay } from "./usePlay";
import type { TextAt } from "./texts";
import { useOwn, useOwnText } from "./useScenes";

/** What one stop of a batch shows beside its text: the lines it speaks of, and of its scene the act that belongs to it. `title`: for the panel of the
 * code alone in the window; `none`: what stands where there is no animation; `at`: the place whose animation its
 * creator can change, `here`: whose the one that is shown is; `still`: the line whose function the call stack is of then, null: the one
 * that is read; `text`: the one that its creator can have written again. */
export interface Shows { at: Place | null; here: "own" | "batch" | "none"; lines: LineAt[]; scene: SceneView | null; side: Side; title: string; none: string; still: At | null; text: { at: TextAt; tag: string } | null }
/** The callers come this soon, or late: until then nobody sees the code, which would jump once it is known whether there is a call path. */
const SOON = 250;
type Part = "left" | "film" | "code";

/** One batch at one of its topics: what is told, the picture of it, and the code, all on one screen. `keys`: gets the keys that are the slide's
 * own while it stands. On a phone it shows one `part` at a time. `to`: the comment that its address leads to; `film`: the reader was led
 * here to its animation. `left`: what is told, given the way to a line in the code. */
export default function SlideView({ slide: s, topic, shows, left, nav, keys, to: asked, film }:
  { slide: Slide; topic: number; shows: Shows; left: (onLine: (at: At) => void) => ReactNode; nav: ReactNode; to: Target | null; film: boolean;
    keys: React.MutableRefObject<((key: string) => boolean) | null> }) {
  const { lines, side } = shows, view = shows.scene?.scene[side] ? shows.scene : null, act = view?.scene[side] ?? null;
  const own = useOwn(view || !shows.scene ? shows.at : null, shows.scene, shows.here), held = useRef(-1), has = !!act || !!own && !isBare(own) || held.current === topic;
  if (has) held.current = topic;                           // the button that leads to it doesn't go while they read this topic
  const told = useOwnText(shows.text?.at ?? null, shows.text?.tag ?? "");
  const drawn = useMemo(() => JSON.stringify(view?.scene ?? null), [view]), play = usePlay(act, `${view?.key ?? s.key} ${side} ${drawn}`), { shown, toggle, send } = play, callers = useCallers();
  const [line, setLine] = useState<{ topic: number; asked: Target | null; to: Target } | null>(null);              // one that was pressed on the left, until the reader goes on
  const about = shows.still, opened = useMemo((): Target | null => (about && { id: 0, line: about }), [topic]);               // eslint-disable-line react-hooks/exhaustive-deps
  const led = line && line.topic === topic && line.asked === asked ? line.to : asked, to = led ?? opened, onLine = useCallback((at: At) => setLine({ topic, asked, to: { id: 0, line: at } }), [topic, asked]);
  const [full, setFull] = useState(false), opens: Part = film ? "film" : led?.line || s.n === OTHER ? "code" : "left", [part, setPart] = useState<Part>(opens), [of, setOf] = useState({ topic, to: led });
  if (of.topic !== topic || (led && of.to !== led)) { setOf({ topic, to: led }); setFull(false); setPart(opens); }                  // another topic opens as every slide does

  const runs = useMemo(() => (view ? linesOf(view, side) : []), [view, side]);
  const known = useMemo(() => !!view && anyPath(view, side, callers), [view, side, callers]), waits = callers === undefined, topicKey = `${s.key} ${side}`;
  const [late, setLate] = useState("");                    // the topic that is shown while its callers are on their way: what stands there keeps its height
  useEffect(() => {
    if (!waits) return;
    const t = setTimeout(() => setLate(topicKey), SOON);
    return () => clearTimeout(t);
  }, [waits, topicKey]);
  const soon = !!act && waits && late !== topicKey, box = useRef<HTMLDivElement>(null), comment = useRef<(() => boolean) | null>(null), went = useRef<Target | null>(null);
  useLayoutEffect(() => {                                  // to the comment that the address leads to, once it can be seen
    if (to?.draft) {                                       // its box comes with what is drawn next
      if (soon || went.current === to) return;
      let frame = 0, tries = 0;
      const look = () => { if (toDraft(box.current!, to.draft!) || ++tries > 60) went.current = to; else frame = requestAnimationFrame(look); };
      look();
      return () => cancelAnimationFrame(frame);
    }
    const el = to && !soon && went.current !== to && box.current!.querySelector<HTMLElement>(`[data-comment="${to.id}"]`);
    if (!el) return;
    went.current = to;
    if (!to.line) el.scrollIntoView({ block: "nearest" });                               // the code goes to a line's by itself
    el.focus({ preventScroll: true });
  }, [to, soon]);
  const ways = useMemo(() => (view && !waits && late !== topicKey ? allPaths(view, callers) : null), [view, waits, late, topicKey, callers]);
  const paths = known || waits || late === topicKey, run = view && act && shown && linesAt(view, side, shown.told, shown.t);
  const next: Now | null = view && act && shown && run ? {
    key: JSON.stringify([s.key, side, shown.step, run.lines, run.ran]), lines: run.lines, ran: run.ran, reach: reachAt(view, side, shown.told, shown.t, callers), paths,
    values: valuesAt(act, shown.step, shown.told, shown.t).filter((v) => v.was !== null).map((v) => ({ name: v.name, was: v.was!, value: v.value })) } : null;
  const same = useRef<{ key: string; now: Now | null }>({ key: "", now: null }), key = JSON.stringify([s.key, side, shown?.step, next]);
  if (same.current.key !== key) same.current = { key, now: next };                     // the code is drawn again when something else runs, not at every frame

  const onFull = useCallback((on: boolean) => { if (on) send({ do: "pause" }); setFull(on); }, [send]);
  useEffect(() => {
    keys.current = (k) => {
      if (k === " " && act && !full) { toggle(); return true; }
      if (k === "Escape" && full) { setFull(false); return true; }
      if (act && shown && (k === "j" || k === "k")) { send({ do: "go", step: shown.step + (k === "j" ? 1 : -1) }); return true; }
      if (k === "c") return comment.current?.() ?? false;
      return false;
    };
    return () => { keys.current = null; };
  });
  const parts: [Part, string][] = [["left", "Explanation"], ...(has ? [["film", "Animation"] as [Part, string]] : []), ["code", "Code"]];
  const news = { left: !!told?.waits && part !== "left", film: !!own?.waits && part !== "film", code: false };                       // what is new and out of sight
  return (
    <div ref={box} tabIndex={-1} onFocusCapture={(e) => { if (e.target instanceof HTMLTextAreaElement && play.playing) send({ do: "pause" }); }}
      className={`sl-slide show-${part}${full ? " full" : ""}${act ? "" : " still"}${soon ? " soon" : ""}`}>
      <div className="sl-parts" role="group" aria-label="What the slide shows">
        {parts.map(([p, name]) => <button key={p} type="button" aria-pressed={part === p} aria-label={news[p] ? `${name}, a new one is ready` : undefined} onClick={() => { if (p !== "film") send({ do: "pause" }); setPart(p); }}>{name}{news[p] && <i className="sl-news" aria-hidden />}</button>)}
        <span className="vh" role="status">{[news.left && "A new text is ready.", news.film && "A new animation is ready."].filter(Boolean).join(" ")}</span>
      </div>
      {left(onLine)}
      <div className="sl-right">
        <Player view={view} side={side} play={play} nav={nav} none={shows.none} own={own} place={has} />
        <Change slide={s} scene={shows.scene} lines={lines} runs={runs} ways={ways} before={side === "before"} now={same.current.now} still={act ? undefined : shows.still} full={full} onFull={onFull} to={to} comment={comment}
          topic={topic} title={shows.title} />
      </div>
    </div>
  );
}
