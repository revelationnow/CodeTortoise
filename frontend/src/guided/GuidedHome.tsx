import { useNavigate } from "react-router-dom";
import ChangesPage from "../changes/ChangesPage";
import { at } from "../workspace/address";
import { useWs } from "../workspace/context";
import { useAct } from "./Again";
import Line from "./Line";
import SlidesPage from "../slides/SlidesPage";
import Making from "../slides/Making";
import Share from "../slides/Share";
import { Asked, DidContext, type Guided, NewerContext } from "./useGuided";
import "./guided.css";

/** What a review opens on (spec 2026-12-24-guided-read §3): its slides, or its changes while there are none, at their own
 * address, and for a review without AI. One component for all, so that a review that turns from one to another takes no draft away. */
export default function GuidedHome({ guided }: { guided: Guided }) {
  const ws = useWs(), navigate = useNavigate(), { guided: { state }, mode } = ws.data.detail!, ai = ws.home === "guided";
  const rerun = useAct() === "rerun" && state === "failed";                   // the line above holds it then
  const line = ai && <Line guided={guided} onShow={() => { guided.accept(); navigate(ws.link(at({ kind: "guided" })), { replace: true }); }} />;
  if (ai && guided.opening) return <main className="page"><p className="muted" role="status">Loading…</p></main>;
  return (
    <Asked.Provider value={guided.asked}><DidContext.Provider value={guided.did}><NewerContext.Provider value={guided.offer === "read"}>
      {guided.view ? <SlidesPage key={`${ws.side} ${guided.shown}`} view={guided.view} line={line} asked={guided.shown > 0} />
        : <ChangesPage data={ws.data} above={<>{line}{ai ? <Making /> : <div className="sl-alone"><Share /></div>}</>} explore={ai && mode === "full" ? ws.whole : undefined} rerun={!ai || !rerun} />}
    </NewerContext.Provider></DidContext.Provider></Asked.Provider>
  );
}
