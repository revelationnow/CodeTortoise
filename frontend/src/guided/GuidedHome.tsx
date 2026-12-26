import { useNavigate } from "react-router-dom";
import ChangesPage from "../changes/ChangesPage";
import { useWs } from "../workspace/context";
import { useAct } from "./Again";
import GuidedPage from "./GuidedPage";
import Line from "./Line";
import type { Guided } from "./useGuided";
import "./guided.css";

/** What a review with AI opens on (spec 2026-12-24-guided-read §3): its guided read, or its changes while there is none. */
export default function GuidedHome({ guided }: { guided: Guided }) {
  const ws = useWs(), navigate = useNavigate(), { state } = ws.data.detail!.guided;
  const rerun = useAct() === "rerun" && state === "failed";                   // the line above holds it then
  const line = <Line guided={guided} onShow={() => { guided.accept(); navigate(ws.base, { replace: true }); }} />;
  if (guided.view) return <GuidedPage key={guided.shown} view={guided.view} line={line} asked={guided.shown > 0} />;
  if (guided.opening) return <main className="page">{guided.error ? line : <p className="muted" role="status">Loading…</p>}</main>;
  return <ChangesPage data={ws.data} above={line} explore={ws.whole} rerun={!rerun} />;
}
