import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import Again from "./Again";
import { OFFERED, stateLine } from "./state";
import type { Guided } from "./useGuided";

/** How far the explanation is, above the page (§3): an offer once there is a new one, since the page never swaps under its reader.
 * `quiet`: the offer stands on the slide itself. */
export default function Line({ guided, quiet, onShow }: { guided: Guided; quiet: boolean; onShow: () => void }) {
  const { data } = useWs(), me = useViewer(), { guided: g, review } = data.detail!;
  const shown = !!guided.view, line = stateLine(g, { owner: !!me?.is_owner, failed: review.status === "failed", shown, same: guided.same });
  const offered = guided.offer && !quiet && OFFERED[guided.offer][shown ? "again" : "first"];
  const text = offered || (guided.error ? `The explanation could not be loaded: ${guided.error}` : line?.text);
  return (
    <div className={`gd-state${offered ? " offer" : ""}${text ? "" : " none"}`}>
      <span role="status" title={text || undefined}>{text}</span>
      {offered ? <button type="button" onClick={onShow}>{shown && <small>{guided.offer === "read" ? "New explanation" : "Animations"}</small>} Show it</button>
        : guided.error ? <button type="button" onClick={guided.load}>Retry</button> : <Again act={line?.act ?? null} />}
    </div>
  );
}
