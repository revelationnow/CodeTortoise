import { type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { Side } from "../scenes/Picture";
import Change, { type Now, type Target } from "./Change";
import { useCallers } from "./callers";
import { toDraft } from "./draft";
import { linesAt, linesOf, valuesAt } from "./moment";
import { OTHER, topicsOf } from "./order";
import Player from "./Player";
import { anyPath, reachAt } from "./reach";
import Topics from "./Topics";
import type { LineAt, Slide } from "./types";
import { usePlay } from "./usePlay";

const NO_LINES: LineAt[] = [];
/** The callers come this soon, or late: until then nobody sees the code, which would jump once it is known whether there is a call path. */
const SOON = 250;
type Part = "left" | "film" | "code";

/** One batch at one of its topics: what is told, the picture of it, and the code, all on one screen. `keys`: gets the keys that are the slide's
 * own while it stands. On a phone it shows one `part` at a time. `to`: the comment that its address leads to. `unsent`: how
 * much the reader has written on a topic and its code, and not sent. */
export default function SlideView({ slide: s, topic, read, unsent, onTopic, nav, keys, to }:
  { unsent: (topic: number) => number; slide: Slide; topic: number; read: (topic: number) => boolean; onTopic: (topic: number, byMouse: boolean) => void; nav: ReactNode; to: Target | null;
    keys: React.MutableRefObject<((key: string) => boolean) | null> }) {
  const all = topicsOf(s), t = all[topic] ?? null, lines = t?.lines ?? NO_LINES;
  const side: Side = t && t !== s.solution ? "before" : "now", view = s.scene?.scene[side] ? s.scene : null, act = view?.scene[side] ?? null;
  const play = usePlay(act, `${s.key} ${side}`), { shown, toggle, send } = play, callers = useCallers();
  const [full, setFull] = useState(false), opens: Part = to?.line || s.n === OTHER ? "code" : "left", [part, setPart] = useState<Part>(opens), [of, setOf] = useState({ topic, to });
  if (of.topic !== topic || (to && of.to !== to)) { setOf({ topic, to }); setFull(false); setPart(opens); }                  // another topic opens as every slide does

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
  const parts: [Part, string][] = [["left", "Explanation"], ...(act ? [["film", "Animation"] as [Part, string]] : []), ["code", "Code"]];
  return (
    <div ref={box} tabIndex={-1} onFocusCapture={(e) => { if (e.target instanceof HTMLTextAreaElement && play.playing) send({ do: "pause" }); }}
      className={`sl-slide show-${part}${full ? " full" : ""}${act ? "" : " still"}${soon ? " soon" : ""}`}>
      <div className="sl-parts" role="group" aria-label="What the slide shows">
        {parts.map(([p, name]) => <button key={p} type="button" aria-pressed={part === p} onClick={() => { if (p !== "film") send({ do: "pause" }); setPart(p); }}>{name}</button>)}
      </div>
      <Topics slide={s} at={topic} read={read} unsent={unsent} onTopic={onTopic} />
      <div className="sl-right">
        <Player view={view} side={side} play={play} nav={nav} none={s.scene ? "The animation is with the solution" : "No animation"} />
        <Change slide={s} lines={lines} runs={runs} before={side === "before"} now={same.current.now} full={full} onFull={onFull} to={to} comment={comment}
          title={t ? `${s.short}. ${t.name}: ${t.title}` : s.short} />
      </div>
    </div>
  );
}
