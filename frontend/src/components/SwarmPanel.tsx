import { useEffect, useRef, useState } from "react";
import { api, type ApiError, type ClRow, errorText, type SwarmInfo, type SwarmSummary } from "../api";
import { spell } from "../guided/text";
import Press from "../lib/Press";

/** "Post summary link" (R27): shows the text the server would send and where to, both from its answer, and sends that text there or nothing.
 * When either changed in the meantime the owner reads the new one; when a summary went there before, it asks in the same place. `swarm`: the review
 * as the page knows it, which may be out of date, or null where the changelist has none, or none any more: then only what a press was answered
 * is left. `name`: of the button, for a review that has more to say than a link. `begins`: it shows the text at once, with no button of its own: what
 * had the focus gets it back in `onClose`. */
export function PostSummary({ reviewId, cl, swarm, onPosted, name, note, begins = false, onClose }:
  { reviewId: number; cl: number; swarm: SwarmInfo | null; onPosted: () => void; name?: string; note?: string; begins?: boolean; onClose?: () => void }) {
  const [shown, setShown] = useState<{ now: SwarmSummary; was?: SwarmSummary } | null>(null), [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ text: string; failed?: boolean } | null>(null);
  const start = useRef<HTMLButtonElement>(null), box = useRef<HTMLDivElement>(null), open = shown !== null;
  useEffect(() => { if (open) box.current!.focus(); }, [open]);
  const run = (act: () => Promise<void>, failed: string) => {
    if (busy) return;
    setSaid(null);
    setBusy(true);
    act().catch((e) => {
      setSaid({ text: errorText(e, failed), failed: true });
      if ((e as ApiError).status === 409) onPosted();                         // refused: the changelist may have lost its Swarm review
    }).finally(() => setBusy(false));
  };
  const show = async () => setShown({ now: await api.swarmSummary(reviewId, cl) }), begun = useRef(false);
  useEffect(() => {
    if (!begins || begun.current) return;
    begun.current = true;
    run(show, FAILED);
  });
  const close = () => {
    if (shown && shown.now.swarm !== swarm?.id) onPosted();                    // the page's own is out of date
    setShown(null);
    setSaid(null);
    start.current?.focus();
    onClose?.();
  };
  const post = async (was: SwarmSummary) => {
    try {
      await api.swarmPost(reviewId, cl, was, was.posted);
    } catch (e) {
      const now = (e as ApiError).body as SwarmSummary | null;
      if ((e as ApiError).status !== 409 || typeof now?.text !== "string") throw e;
      setShown({ now, was });                              // it says something else now, goes elsewhere, or somebody posted one
      return;
    }
    close();
    setSaid({ text: name ? "Posted to Swarm" : "Summary link posted to Swarm" });
    onPosted();
  };
  const answer = said && <p className={said.failed ? "error" : "ok"} role={said.failed ? "alert" : "status"}>{said.text}</p>;
  if (!swarm) return answer && <div className="sw-post">{answer}</div>;
  return (
    <div className="sw-post">
      {!begins && <button type="button" ref={start} aria-disabled={busy || undefined} onClick={() => run(show, FAILED)}>{name ?? "Post summary link"}</button>}
      {shown && (
        <div ref={box} className="sw-box" role="group" tabIndex={-1} aria-label={`Summary for Swarm review #${shown.now.swarm}`}>
          <p>This will be posted to <a href={shown.now.url} target="_blank" rel="noreferrer">Swarm review #{shown.now.swarm}</a>:</p>
          <pre>{spell(shown.now.text)}</pre>
          {note && <p>{note}</p>}
          {shown.was && shown.was.swarm !== shown.now.swarm && <p role="status">It now goes to another Swarm review.</p>}
          {shown.was && shown.was.text !== shown.now.text && <p role="status">It has changed since you read it. This is the new text.</p>}
          {shown.now.posted && <p>A summary was already posted there. Post again?</p>}
          <div className="sw-row">
            <Press what={JSON.stringify([shown.now.swarm, shown.now.text, shown.now.posted])} disabled={busy} onClick={() => run(() => post(shown.now), `The ${name ? "review" : "summary link"} could not be posted to Swarm.`)}>{shown.now.posted ? "Post again" : "Post"}</Press>
            <button type="button" className="link" disabled={busy} onClick={close}>Cancel</button>
          </div>
        </div>
      )}
      {answer}
    </div>
  );
}

/** Swarm's own word for a state, as one reads it: "needsReview" is "Needs review". */
const stateOf = (s: SwarmInfo) => { const words = (s.state_label ?? s.state).replace(/([a-z])([A-Z])/g, "$1 $2").toLowerCase(); return words.charAt(0).toUpperCase() + words.slice(1); };
function Review({ swarm: s }: { swarm: SwarmInfo }) {
  return (
    <><a href={s.url} target="_blank" rel="noreferrer" title={`Open Swarm review ${s.id}`}>Review #{s.id}</a>{" "}
      <span className="ws-badge">{stateOf(s)}</span>
      {Object.keys(s.votes).length > 0 && <span className="muted small"> · votes {Object.entries(s.votes)
        .map(([u, v]) => `${u} ${v > 0 ? "+" : ""}${v}`).join(", ")}</span>}</>
  );
}

/** The Swarm reviews of all the changelists, each once. The owner has one Refresh for them; a review is posted from the overview. */
export function SwarmReviews({ reviewId, cls, isOwner, onChange }: { reviewId: number; cls: ClRow[]; isOwner: boolean; onChange: () => void }) {
  const [said, setSaid] = useState<{ text: string; failed?: boolean } | null>(null), [busy, setBusy] = useState(false);
  const of = new Map<number, ClRow[]>(), none = cls.filter((c) => !c.swarm), names = (some: ClRow[]) => joined(some.map((c) => `CL ${c.cl}`));
  for (const c of cls) if (c.swarm) of.set(c.swarm.id, [...(of.get(c.swarm.id) ?? []), c]);
  const run = (all: Promise<unknown>[], ok: string, failed: string) => {
    setSaid(null);
    setBusy(true);
    void Promise.allSettled(all).then((done) => {
      const bad = done.find((d) => d.status === "rejected");
      setSaid(bad ? { text: errorText(bad.reason, failed), failed: true } : { text: ok });
      setBusy(false);
      onChange();
    });
  };
  return (
    <div className="ws-swarm">
      {[...of].map(([id, some]) => <p key={id}><Review swarm={some[0].swarm!} /> <span className="muted">for {names(some)}</span></p>)}
      {none.length > 0 && <p className="muted">No Swarm review for {names(none)}.</p>}
      {isOwner && (
        <p className="ws-tools">
          <button type="button" disabled={busy} onClick={() => run(cls.map((c) => api.swarmRefresh(reviewId, c.cl)), "Swarm state refreshed", "The Swarm state could not be refreshed.")}>Refresh</button>
          {none.filter((c) => c.status === "pending").map((c) => <button key={c.cl} type="button" disabled={busy} onClick={() => run([api.swarmCreate(reviewId, c.cl)], "Swarm review created", "The Swarm review could not be created.")}>Create review for CL {c.cl}</button>)}
        </p>)}
      {said && <p className={said.failed ? "error" : "ok"} role={said.failed ? "alert" : "status"}>{said.text}</p>}
    </div>
  );
}
const joined = (all: string[]) => (all.length < 2 ? all.join("") : `${all.slice(0, -1).join(", ")} and ${all.at(-1)}`);

const FAILED = "The summary could not be loaded.";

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
        <p><Review swarm={row.swarm} /></p>
      ) : <p className="muted">No Swarm review.</p>}
      {isOwner && (
        <p className="ws-tools">
          <button onClick={() => run(() => api.swarmRefresh(reviewId, cl), "Swarm state refreshed", "The Swarm state could not be refreshed.")}>Refresh</button>
          {!row.swarm && row.status === "pending" && <button onClick={() => run(() => api.swarmCreate(reviewId, cl), "Swarm review created",
                                                                             "The Swarm review could not be created.")}>Create review</button>}
        </p>
      )}
      {isOwner && <PostSummary reviewId={reviewId} cl={cl} swarm={row.swarm} onPosted={onChange} />}
    </section>
  );
}
