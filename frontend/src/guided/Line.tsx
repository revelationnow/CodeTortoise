import { useState } from "react";
import { Link } from "react-router-dom";
import { onRead, useAway } from "../lib/useAway";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { hasFocus } from "../slides/PointCard";
import Again from "./Again";
import { offered, stateLine } from "./state";
import type { Guided } from "./useGuided";

/** Something new that is ready elsewhere, `what`, and the way there; `state`: of that address. */
export interface Waits { text: string; what: string; to: string; state: { film?: boolean; told?: boolean } }
/** How far the explanation is, above the page (§3): an offer once there is a new one, since the page never swaps under its reader.
 * On a phone the slides' bar has room for a word or two of a line that offers nothing: a tap on them tells the whole.
 * `quiet`: the offer stands on the slide itself; `waits`: an animation or a text that its creator asked for is ready, and stands elsewhere. */
export default function Line({ guided, quiet, waits, onShow }: { guided: Guided; quiet: boolean; waits: Waits | null; onShow: () => void }) {
  const { data } = useWs(), me = useViewer(), { guided: g, review } = data.detail!;
  const shown = !!guided.view, line = stateLine(g, { owner: !!me?.is_owner, failed: review.status === "failed", shown, same: guided.same });
  const offer = guided.offer && !quiet && offered(guided.offer, guided.view, guided.latest);
  const goes = !offer && !guided.error && !line?.act ? waits : null;
  const press = () => {                                    // the button goes, and the keys are the page's again
    onShow();
    requestAnimationFrame(() => { if (!hasFocus()) document.querySelector<HTMLElement>("main :is(.sl-slide, .sl-overview)")?.focus({ preventScroll: true }); });
  };
  const text = goes?.text || offer || (guided.error ? `The explanation could not be loaded: ${guided.error}` : line?.text);
  const short = !text || goes || offer ? "" : guided.error ? "Not loaded" : line!.short, [open, setOpen] = useState(""), whole = !!short && open === text;
  useAway(whole, () => setOpen(""), ".gd-short, .gd-whole");
  return (
    <div className={`gd-state${offer || goes ? " offer" : ""}${text ? "" : " none"}`}>
      <span role="status" title={text || undefined}>{text}</span>
      {short && <button type="button" className="gd-short" aria-expanded={whole} onClick={() => setOpen(whole ? "" : text!)}>{short}</button>}
      {whole && <div className="gd-whole" role="note" onClick={onRead(() => setOpen(""))}>{text}</div>}
      {goes ? <Link to={goes.to} state={goes.state} title={goes.text}><small>{goes.what}</small> Go to it</Link>
        : offer ? <button type="button" onClick={press}>{shown && <small>{guided.offer === "read" ? "New explanation" : guided.offer === "texts" ? "Explanation" : "Animations"}</small>} {shown && guided.offer !== "read" ? "Update" : "Show it"}</button>
        : guided.error ? <button type="button" onClick={guided.load}>Retry</button> : <Again act={line?.act ?? null} />}
    </div>
  );
}
