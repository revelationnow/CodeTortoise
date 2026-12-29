import { useRef } from "react";
import { Link } from "react-router-dom";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { hasFocus } from "../slides/PointCard";
import Again from "./Again";
import { OFFERED, stateLine } from "./state";
import type { Guided } from "./useGuided";

/** Something new that is ready elsewhere, `what`, and the way there; `state`: of that address. */
export interface Waits { text: string; what: string; to: string; state: { film?: boolean; told?: boolean } }
/** How far the explanation is, above the page (§3): an offer once there is a new one, since the page never swaps under its reader.
 * `quiet`: the offer stands on the slide itself; `waits`: an animation or a text that its creator asked for is ready, and stands elsewhere. */
export default function Line({ guided, quiet, waits, onShow }: { guided: Guided; quiet: boolean; waits: Waits | null; onShow: () => void }) {
  const { data } = useWs(), me = useViewer(), { guided: g, review } = data.detail!;
  const shown = !!guided.view, line = stateLine(g, { owner: !!me?.is_owner, failed: review.status === "failed", shown, same: guided.same });
  const offered = guided.offer && !quiet && OFFERED[guided.offer][shown ? "again" : "first"];
  const goes = !offered && !guided.error && !line?.act ? waits : null, box = useRef<HTMLDivElement>(null);
  const press = () => {                                    // the button goes, and the keys are the page's again
    onShow();
    requestAnimationFrame(() => { if (!hasFocus()) box.current?.closest("main")?.querySelector<HTMLElement>(".sl-slide, .sl-overview")?.focus({ preventScroll: true }); });
  };
  const text = goes?.text || offered || (guided.error ? `The explanation could not be loaded: ${guided.error}` : line?.text);
  return (
    <div className={`gd-state${offered || goes ? " offer" : ""}${text ? "" : " none"}`} ref={box}>
      <span role="status" title={text || undefined}>{text}</span>
      {goes ? <Link to={goes.to} state={goes.state} title={goes.text}><small>{goes.what}</small> Go to it</Link>
        : offered ? <button type="button" onClick={press}>{shown && <small>{guided.offer === "read" ? "New explanation" : guided.offer === "texts" ? "Explanation" : "Animations"}</small>} {shown && guided.offer !== "read" ? "Update" : "Show it"}</button>
        : guided.error ? <button type="button" onClick={guided.load}>Retry</button> : <Again act={line?.act ?? null} />}
    </div>
  );
}
