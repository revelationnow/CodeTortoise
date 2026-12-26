import { type ReactNode, useEffect, useRef, useState } from "react";
import { api, type ClRow, errorText, type SwarmInfo } from "../api";
import { spell } from "../guided/text";

/** "Post summary link" (R27): shows the text the server would send and where to, and sends that text and no other. When it changed in the
 * meantime the owner reads the new one; when a summary went there before, it asks in the same place. `children`: beside the button. */
export function PostSummary({ reviewId, cl, swarm, onPosted, children }:
  { reviewId: number; cl: number; swarm: SwarmInfo; onPosted: () => void; children?: ReactNode }) {
  const [shown, setShown] = useState<{ text: string; posted: boolean; late: boolean } | null>(null), [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ text: string; failed?: boolean } | null>(null);
  const start = useRef<HTMLButtonElement>(null), box = useRef<HTMLDivElement>(null), open = shown !== null;
  useEffect(() => { if (open) box.current!.focus(); }, [open]);
  const run = (act: () => Promise<void>, failed: string) => {
    if (busy) return;
    setSaid(null);
    setBusy(true);
    act().catch((e) => setSaid({ text: errorText(e, failed), failed: true })).finally(() => setBusy(false));
  };
  const show = async (was?: string) => {
    const { text, posted } = await api.swarmSummary(reviewId, cl);
    setShown({ text, posted, late: was !== undefined && was !== text });
  };
  const close = () => { setShown(null); setSaid(null); start.current?.focus(); };
  const post = async ({ text, posted }: { text: string; posted: boolean }) => {
    try {
      await api.swarmPost(reviewId, cl, text, posted);
    } catch (e) {
      if ((e as { status?: number }).status !== 409) throw e;
      return show(text);                                   // it says something else now, or somebody posted one
    }
    close();
    setSaid({ text: "Summary link posted to Swarm" });
    onPosted();
  };
  return (
    <div className="sw-post">
      <div className="sw-row"><button type="button" ref={start} aria-disabled={busy || undefined} onClick={() => run(() => show(), "The summary could not be loaded.")}>Post summary link</button>{children}</div>
      {shown && (
        <div ref={box} className="sw-box" role="group" tabIndex={-1} aria-label={`Summary for Swarm review #${swarm.id}`}>
          <p>This will be posted to <a href={swarm.url} target="_blank" rel="noreferrer">Swarm review #{swarm.id}</a>:</p>
          <pre>{spell(shown.text)}</pre>
          {shown.late && <p role="status">It has changed since you read it. This is the new text.</p>}
          {shown.posted && <p>A summary was already posted there. Post again?</p>}
          <div className="sw-row">
            <button type="button" disabled={busy} onClick={() => run(() => post(shown), "The summary link could not be posted to Swarm.")}>{shown.posted ? "Post again" : "Post"}</button>
            <button type="button" className="link" disabled={busy} onClick={close}>Cancel</button>
          </div>
        </div>
      )}
      {said && <p className={said.failed ? "error" : "ok"} role={said.failed ? "alert" : "status"}>{said.text}</p>}
    </div>
  );
}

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
        </p>
      )}
      {isOwner && row.swarm && <PostSummary reviewId={reviewId} cl={cl} swarm={row.swarm} onPosted={onChange} />}
    </section>
  );
}
