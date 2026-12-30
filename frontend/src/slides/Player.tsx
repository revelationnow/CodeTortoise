import { type CSSProperties, type ReactNode, useLayoutEffect, useMemo, useRef, useState } from "react";
import Prose from "../guided/Prose";
import { useShortcutsOn } from "../workspace/shortcuts";
import { roomFor } from "../scenes/layout";
import { Picture, type Side } from "../scenes/Picture";
import { type Act, SOURCE } from "../scenes/scene";
import { reckon } from "../scenes/words";
import { valuesAt } from "./moment";
import SceneLine, { type Acted } from "./SceneLine";
import type { SceneView } from "./types";
import type { Play } from "./usePlay";
import type { Own } from "./useScenes";

const AS_WORKED_OUT = "Worked out from the code, not recorded from a run";

/** How much wider than high the picture's room is on a phone. */
const ASPECT = 2;
/** The heights that the picture may have, by the height of the window: from the first that applies. */
const HEIGHTS = [[860, 300, 340], [741, 250, 300], [0, 226, 290]] as const;
/** Below this the picture is larger than its room, which then scrolls. */
const READABLE = 11;

/** How high the words beside a picture come out at the most, `wide` as their column is, so that they needn't scroll. Reckoned, for what stands
 * there changes as it plays. */
function tells(act: Act, wide: number): number {
  const lines = (text: string, size: number, room: number) => Math.ceil(reckon(text, size, false) / (room * 0.92)), names = new Map<string, number>();
  for (const v of act.steps.flatMap((s) => s.values ?? [])) {
    const name = v.actor ? `${v.actor}: ${v.name}` : v.name;
    names.set(name, Math.max(names.get(name) ?? 0, lines(name, 12.5, wide * 0.5), lines(v.value, 15, wide * 0.42)));
  }
  const rows = [...names.values()].reduce((n, l) => n + l * 16 + 5, names.size ? 26 : 0);
  return 38 + Math.max(...act.steps.map((s) => lines(s.text, 14.5, wide))) * 20 + rows;
}

/** How much of that column the creator's line takes. */
const OWN = 76;
/** With it the picture is seldom as low as it might be: this much less than the highest leaves seven lines of code in the smallest window. */
const KEPT = 6;

/** The room of a scene's picture, chosen before it is drawn and the same for all its moments and both its acts: as high as its words need. */
function useRoom(view: SceneView | null, own: boolean) {
  const film = useRef<HTMLDivElement>(null), [of, setOf] = useState<{ width: number; tell: number; high: number } | null>(null);
  useLayoutEffect(() => {
    const el = film.current;
    if (!el) return;
    const look = () => {
      const [picture, tell] = [...el.children].map((c) => (c as HTMLElement).clientWidth);
      const phone = getComputedStyle(el).display !== "grid";
      if (picture) setOf((was) => (phone ? null : was?.width === picture && was.tell === tell && was.high === window.innerHeight ? was : { width: picture, tell, high: window.innerHeight }));
    };
    look();
    const seen = new ResizeObserver(look);
    seen.observe(el);
    window.addEventListener("resize", look);
    return () => { seen.disconnect(); window.removeEventListener("resize", look); };
  }, [view]);
  const room = useMemo(() => {
    if (!view || !of) return null;
    const acts = [view.scene.before, view.scene.now].filter((a): a is Act => !!a), [, least, most] = HEIGHTS.find(([from]) => of.high >= from)!;
    const need = Math.ceil(Math.max(...acts.map((a) => tells(a, of.tell - 28)))) + (own ? OWN : 0);
    return { ...roomFor(view.scene.layout, acts, of.width, Math.max(least, Math.min(own ? most - KEPT : most, need)), most), width: of.width };
  }, [view, of, own]);
  return { film, room };
}

/** What stands above the code: the controls of the animation, the way on, and below them the picture with what it tells. `none`: said where
 * there is no animation, "" where one may come; `place`: whether the animation's place on a phone is there all the same; `nav`: Back and Next, which have one place on every slide;
 * `own`: what its creator can do with the animation, or where there is none. */
export default function Player({ view, side, play, none, nav, own, place }: { place: boolean; view: SceneView | null; side: Side; play: Play; none: string; nav: ReactNode; own: Own | null }) {
  const act = view?.scene[side], { shown, send, toggle } = play, { film, room } = useRoom(view, !!own), keys = useShortcutsOn(), acted = useRef<Acted>(null);
  const larger = room && room.size < READABLE ? READABLE / room.size : 1;
  const steps = act?.steps ?? [], last = steps.length - 1, at = shown?.step ?? 0;
  return (
    <section className="sl-player" aria-label={act ? "Animation" : "Ways through the review"}>
      <div className="sl-dock">
        <div className="sl-ctl">
          {act && shown ? (
            <>
              <b className={`sl-era ${side}`}>{side === "now" ? "New code" : "Old code"}</b>
              <div className="sl-bars">
                {steps.map((s, i) => <button key={i} type="button" className={`sl-bar${i <= at ? " on" : ""}`} aria-label={`Moment ${i + 1} of ${steps.length}`} title={keys ? `${s.text} (J, K)` : s.text}
                  aria-current={i === at ? "step" : undefined} onClick={(e) => { send({ do: "go", step: i }); if (e.detail) toSlide(e.currentTarget); }} />)}
              </div>
              <button type="button" className="sl-btn sl-play" title={`${play.playing ? "Pause" : "Play"} the animation${keys ? " (Space)" : ""}`} onClick={toggle}>{play.playing ? "Pause" : at === last && play.still ? "Replay" : "Play"}</button>
            </>
          ) : own ? <SceneLine own={own} bar acted={acted} /> : <span className="sl-none">{none}</span>}
        </div>
        {nav}
      </div>
      {act && shown && (
        <div className={`sl-film${own ? " mine" : ""}`} ref={film} style={room ? { "--film": `${room.height + 1}px` } as CSSProperties : undefined}>
          <div className={`sl-picture${larger > 1 ? " larger" : ""}`} title="Click to play or pause" onClick={toggle}>
            <Picture scene={view.scene} side={side} t={shown.t} step={play.still ? at : undefined} aspect={ASPECT} drawn={room?.plan}
              style={larger > 1 ? { width: `${larger * 100}%`, height: `${larger * 100}%` } : undefined} />
          </div>
          <div className="sl-tell" tabIndex={-1}>
            <p className="sl-said" aria-live="polite" title={SOURCE[steps[at].source]}><Prose text={steps[at].text} /></p>
            {!own && <p className="sl-by">{view.by ? `Confirmed by ${view.by}.` : "Suggested by AI. Not confirmed by the creator."}</p>}
            <Values rows={valuesAt(act, at, shown.told, shown.t)} />
          </div>
          {own && <SceneLine key={`${own.at.slide} ${own.at.point}`} own={own} said={steps[at].text} acted={acted} />}
          <ol className="vh">{steps.map((s, i) => <li key={i}><Prose text={s.text} /></li>)}</ol>
        </div>
      )}
      {!act && own && place && <div className="sl-nofilm"><SceneLine own={own} bar acted={acted} /></div>}
    </section>
  );
}

/** After the mouse pressed a control of the slide, Space is the animation's again. */
export const toSlide = (from: HTMLElement) => from.closest<HTMLElement>(".sl-slide")?.focus({ preventScroll: true });

function Values({ rows }: { rows: ReturnType<typeof valuesAt> }) {
  if (!rows.length) return null;
  return (
    <table className="sl-values" title={AS_WORKED_OUT}>
      <caption>Variables, with example values</caption>
      <tbody>
        {rows.map((v) => (
          <tr key={v.key} className={v.was === null ? undefined : "changed"}>
            <th scope="row"><Prose text={v.name} /></th>
            <td title={v.source ? `${SOURCE[v.source]}. ${AS_WORKED_OUT}.` : undefined}>{v.was && <><s>{v.was}</s> </>}{v.value || <span aria-label="not known yet">–</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
