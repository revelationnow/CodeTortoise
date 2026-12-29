import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import { count } from "../guided/text";
import { DraftsContext, draftsOf } from "../lib/drafts";
import Press from "../lib/Press";
import { useViewer } from "../viewer";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { notSent } from "./places";
import { allPoints, tally } from "./points";
import { useOnce } from "./useOnce";

/** What the page that a creator is led to after sharing gets of it. */
export interface Just { shared: true }
/** That it is done, once, with the focus on it: where they are, or where they land. */
export function Shared() {
  const box = useRef<HTMLParagraphElement>(null);
  useEffect(() => { box.current!.focus({ preventScroll: true }); }, []);
  return <p ref={box} role="status" tabIndex={-1} className="sl-shared">Shared. Reviewers can see this review now.</p>;
}

interface Props { lands?: boolean; missing?: number; onShared?: () => void }
/** "Share with reviewers", for the creator of a draft (§5). It asks once, and only when points are open or words on them aren't sent. Of the points
 * it asks the server: the page may be older, or there may be none yet. `lands`: the slides are on the screen, and show what reviewers get then; else
 * it says here that it is shared. `missing`: how many reasons are known to be missing before there are points. */
export default function Share(p: Props) {
  const { data } = useWs(), me = useViewer(), drafts = useMemo(() => draftsOf(data.id, me?.user ?? ""), [data.id, me?.user]);
  return <DraftsContext.Provider value={drafts}><Ask {...p} /></DraftsContext.Provider>;
}

function Ask({ lands = false, missing = 0, onShared }: Props) {
  const ws = useWs(), { data } = ws, me = useViewer(), navigate = useNavigate(), { busy, refused, run } = useOnce("share"), drafts = draftsOf(data.id, me?.user ?? "");
  const [open, setOpen] = useState<string | null>(null), [done, setDone] = useState(false), no = useRef<HTMLButtonElement>(null), button = useRef<HTMLButtonElement>(null), back = useRef(false);
  const unsent = useSyncExternalStore(drafts.subscribe, () => notSent(drafts.here("point").map((a) => ({ noun: "about" in a ? "reason" as const : "sentence" as const }))));
  const fresh = useRef(false);
  useEffect(() => { fresh.current = open !== null; if (open === null && back.current) { back.current = false; button.current?.focus(); } }, [open]);
  useEffect(() => { if (fresh.current && !busy) { fresh.current = false; no.current?.focus(); } }, [open, busy]);           // the answer that can be taken back has the focus
  if (done) return <Shared />;
  if (!me?.is_owner || data.detail!.review.shared_at !== null) return null;
  const share = async () => {
    await api.share(data.id);
    if (!lands) { setDone(true); onShared?.(); }
    await data.loadDetail().catch(() => { /* it is shared all the same */ });
    if (lands) navigate(ws.link(place({ kind: "guided", side: "reviewers" })), { state: { shared: true } satisfies Just });
  };
  const ask = async () => {
    const got = await api.slides(data.id).catch((e) => { if (e instanceof ApiError && e.status === 404) return null; throw e; });       // nothing explains it: there are no points
    const left = got ? tally(allPoints(got.value)) : missing ? `${count(missing, "reason")} missing` : "";
    if (left || unsent) setOpen(left); else await share();
  };
  const failed = "The review could not be shared.";
  return (
    <div className="sl-share">
      {open !== null ? (
        <div role="group" aria-label="Share with points open?">
          <Press what="no" ref={no} className="sl-btn" disabled={busy} onClick={() => { back.current = true; setOpen(null); }}>Not yet</Press>
          <Press what="yes" className="sl-btn first" disabled={busy} onClick={() => void run(share, failed)}>Share anyway</Press>
          <p>{open && `Still open: ${open}. `}{unsent && `${unsent}. `}Reviewers won’t see any of it. Share anyway?</p>
        </div>
      ) : <Press what="share" ref={button} className="sl-btn" disabled={busy} onClick={() => void run(ask, failed)}>Share with reviewers</Press>}
      {refused && <span className="error" role="alert">{refused}</span>}
    </div>
  );
}
