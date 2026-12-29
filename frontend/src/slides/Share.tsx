import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import { useViewer } from "../viewer";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { allPoints, tally } from "./points";
import { useOnce } from "./useOnce";

/** "Share with reviewers", for the creator of a draft (§5). It asks once, and only when points are open, of which it asks the server: the page may
 * be older, or there may be none yet. Shared, the review shows what reviewers get. */
export default function Share() {
  const ws = useWs(), { data } = ws, me = useViewer(), navigate = useNavigate(), { busy, refused, run } = useOnce();
  const [open, setOpen] = useState(""), yes = useRef<HTMLButtonElement>(null), button = useRef<HTMLButtonElement>(null), back = useRef(false);
  useEffect(() => { if (open) yes.current!.focus(); else if (back.current) { back.current = false; button.current?.focus(); } }, [open]);
  if (!me?.is_owner || data.detail!.review.shared_at !== null) return null;
  const share = async () => {
    await api.share(data.id);
    await data.loadDetail();
    if (ws.home === "guided") navigate(ws.link(place({ kind: "guided", side: "reviewers" })));
  };
  const ask = async () => {
    const got = await api.slides(data.id).catch((e) => { if (e instanceof ApiError && e.status === 404) return null; throw e; });       // nothing explains it: there are no points
    const left = got ? tally(allPoints(got.value)) : "";
    if (left) setOpen(left); else await share();
  };
  const failed = "The review could not be shared.";
  return (
    <div className="sl-share">
      {open ? (
        <div role="group" aria-label="Share with points open?">
          <p>Still open: {open}. Reviewers won’t see any of it. Share anyway?</p>
          <button type="button" ref={yes} className="sl-btn first" disabled={busy} onClick={() => void run(share, failed)}>Share anyway</button>
          <button type="button" className="sl-btn" disabled={busy} onClick={() => { back.current = true; setOpen(""); }}>Not yet</button>
        </div>
      ) : <button type="button" ref={button} className="sl-btn" disabled={busy} onClick={() => void run(ask, failed)}>Share with reviewers</button>}
      {refused && <span className="error" role="alert">{refused}</span>}
    </div>
  );
}
