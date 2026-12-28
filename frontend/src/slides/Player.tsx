import { type ReactNode } from "react";
import Prose from "../guided/Prose";
import { Picture, type Side } from "../scenes/Picture";
import { SOURCE } from "../scenes/scene";
import { valuesAt } from "./moment";
import type { SceneView } from "./types";
import type { Play } from "./usePlay";

const AS_WORKED_OUT = "Worked out from the code, not recorded from a run";

/** How much wider than high the picture's room is on a wide screen; on a phone the picture is as wide either way. */
const ASPECT = 2;

/** What stands above the code: the controls of the animation, the way on, and below them the picture with what it tells. `none`: said where
 * there is no animation; `nav`: Back and Next, which have one place on every slide. */
export default function Player({ view, side, play, none, nav }: { view: SceneView | null; side: Side; play: Play; none: string; nav: ReactNode }) {
  const act = view?.scene[side], { shown, send, toggle } = play;
  const steps = act?.steps ?? [], last = steps.length - 1, at = shown?.step ?? 0;
  return (
    <section className="sl-player" aria-label={act ? "Animation" : "Ways through the review"}>
      <div className="sl-dock">
        <div className="sl-ctl">
          {act && shown ? (
            <>
              <b className={`sl-era ${side}`}>{side === "now" ? "New code" : "Old code"}</b>
              <div className="sl-bars">
                {steps.map((s, i) => <button key={i} type="button" className={`sl-bar${i <= at ? " on" : ""}`} aria-label={`Moment ${i + 1} of ${steps.length}`} title={s.text}
                  aria-current={i === at ? "step" : undefined} onClick={() => send({ do: "go", step: i })} />)}
              </div>
              <button type="button" className="sl-btn sl-play" onClick={toggle}>{play.playing ? "Pause" : at === last && play.still ? "Replay" : "Play"}</button>
            </>
          ) : <span className="sl-none">{none}</span>}
        </div>
        {nav}
      </div>
      {act && shown && (
        <div className="sl-film">
          <div className="sl-picture" title="Click to play or pause" onClick={toggle}>
            <Picture scene={view.scene} side={side} t={shown.t} step={play.still ? at : undefined} aspect={ASPECT} />
            <p>{view.by ? `Confirmed by ${view.by}.` : "Suggested by AI. Not confirmed by the creator."}</p>
          </div>
          <div className="sl-tell" tabIndex={-1}>
            <p className="sl-said" aria-live="polite" title={SOURCE[steps[at].source]}><Prose text={steps[at].text} /></p>
            <Values rows={valuesAt(act, at, shown.told, shown.t)} />
          </div>
          <ol className="vh">{steps.map((s, i) => <li key={i}><Prose text={s.text} /></li>)}</ol>
        </div>
      )}
    </section>
  );
}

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
