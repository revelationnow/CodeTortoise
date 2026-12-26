import { useState } from "react";
import { api, type ClRow, errorText } from "../api";

/** Posts the summary link to a changelist's Swarm review; before a second one it asks. */
export const postSummary = (reviewId: number, cl: number): Promise<unknown> => api.swarmPost(reviewId, cl).catch((e) => {
  if (e.status === 409 && window.confirm("A summary was already posted. Post again?")) return api.swarmPost(reviewId, cl, true);
  throw e;
});
export const POSTED = "Summary link posted to Swarm", NOT_POSTED = "The summary link could not be posted to Swarm.";

/** A changelist's Swarm review: its state and votes, and the owner's buttons. */
export default function SwarmPanel({ reviewId, row, isOwner, onChange }:
  { reviewId: number; row: ClRow; isOwner: boolean; onChange: () => void }) {
  const cl = row.cl;
  const [msg, setMsg] = useState<{ text: string; failed?: boolean } | null>(null);
  const run = (act: () => Promise<unknown>, ok: string, failed: string) => {    // a new press clears the last answer; `failed`: said when the server says nothing
    setMsg(null);
    act().then(() => { setMsg({ text: ok }); onChange(); }).catch((e) => setMsg({ text: errorText(e, failed), failed: true }));
  };
  return (
    <section aria-labelledby={`ws-swarm-${cl}`} className="ws-swarm">
      <h3 id={`ws-swarm-${cl}`}>Swarm</h3>
      {msg && <div className="banner" role={msg.failed ? "alert" : undefined}>{msg.text}</div>}
      {row.swarm ? (
        <p><a href={row.swarm.url} target="_blank" rel="noreferrer" title={`Open Swarm review ${row.swarm.id}`}>Review #{row.swarm.id}</a>{" "}
          <span className="ws-badge">{row.swarm.state_label ?? row.swarm.state}</span>
          {Object.keys(row.swarm.votes).length > 0 && <span className="muted small"> · votes {Object.entries(row.swarm.votes)
            .map(([u, v]) => `${u} ${v > 0 ? "+" : ""}${v}`).join(", ")}</span>}</p>
      ) : <p className="muted">No Swarm review.</p>}
      {isOwner && (
        <p className="ws-tools">
          <button onClick={() => run(() => api.swarmRefresh(reviewId, cl), "Swarm state refreshed", "The Swarm state could not be refreshed.")}>Refresh</button>
          {!row.swarm && row.status === "pending" && <button onClick={() => run(() => api.swarmCreate(reviewId, cl), "Swarm review created",
                                                                             "The Swarm review could not be created.")}>Create review</button>}
          {row.swarm && <button onClick={() => run(() => postSummary(reviewId, cl), POSTED, NOT_POSTED)}>Post summary link</button>}
        </p>
      )}
    </section>
  );
}
