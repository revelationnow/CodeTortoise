import { useRef } from "react";
import { useNavigate } from "react-router-dom";
import ChangesPage from "../changes/ChangesPage";
import { at } from "../workspace/address";
import { useWs } from "../workspace/context";
import { useAct } from "./Again";
import Line from "./Line";
import SlidesPage, { type Above } from "../slides/SlidesPage";
import Making from "../slides/Making";
import Share from "../slides/Share";
import { ScenesContext, useScenes } from "../slides/useScenes";
import { Asked, DidContext, type Guided, NewerContext } from "./useGuided";
import "./guided.css";

/** What a review opens on (spec 2026-12-24-guided-read §3): its slides, or its changes while there are none, at their own
 * address, and for a review without AI. One component for all, so that a review that turns from one to another takes no draft away. */
export default function GuidedHome({ guided }: { guided: Guided }) {
  const ws = useWs(), navigate = useNavigate(), { guided: { state }, mode } = ws.data.detail!, ai = ws.home === "guided";
  const rerun = useAct() === "rerun" && state === "failed";                   // the line above holds it then
  const show = () => {
    if (guided.view && guided.offer !== "read") { guided.update(); return; }         // the same texts and code: they stay where they are
    guided.accept();
    navigate(ws.link(at({ kind: "guided" })), { replace: true });
  };
  const line: Above = (quiet, waits) => ai && <Line guided={guided} quiet={quiet} waits={waits} onShow={show} />;
  const scenes = useScenes(ws.data.id, guided, ai && ws.side !== null && !!guided.view, ws.data.detail!.review.shared_at !== null, ws.data.ticks,
    ws.data.detail!.guided.missing ?? null, ws.data.detail!.guided.scenes, ws.data.drawMissing);
  const making = ws.data.detail!.guided.scenes === "making", before = useRef<typeof guided.latest | undefined>(undefined);
  if (making) before.current = guided.latest;              // what they bring isn't here before the page has got another
  const coming = making || before.current !== undefined && before.current === guided.latest;
  if (ai && guided.opening) return <main className="page"><p className="muted" role="status">Loading…</p></main>;
  return (
    <Asked.Provider value={guided.asked}><DidContext.Provider value={guided.did}><NewerContext.Provider value={guided.newer}><ScenesContext.Provider value={scenes}>
      {guided.view ? <SlidesPage key={`${ws.side} ${guided.shown}`} view={guided.view} latest={guided.latest} coming={coming} line={line} asked={guided.shown > 0} />
        : <ChangesPage data={ws.data} above={<>{line(false, null)}{ai ? <Making /> : <div className="sl-alone"><Share room /></div>}</>} explore={ai && mode === "full" ? ws.whole : undefined} rerun={!ai || !rerun} />}
    </ScenesContext.Provider></NewerContext.Provider></DidContext.Provider></Asked.Provider>
  );
}
