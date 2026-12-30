import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api";
import { count } from "../guided/text";
import { dropStored } from "./answers";
import { DraftsContext, draftsOf } from "../lib/drafts";
import Press from "../lib/Press";
import { useViewer } from "../viewer";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { notSent } from "./places";
import { allPoints, promised, tally } from "./points";
import { lacksSaid } from "./lacks";
import { useOnce } from "./useOnce";

/** What the page that a creator is led to after sharing gets of it. */
export interface Just { shared: true }
/** That it is done, once, with the focus on it: where they are, or where they land. */
export function Shared() {
  const box = useRef<HTMLParagraphElement>(null);
  const { state, read } = useWs().data.detail!.guided, coming = !read && (state === "waiting" || state === "making");
  useEffect(() => { box.current!.focus({ preventScroll: true }); }, []);
  return <p ref={box} role="status" tabIndex={-1} className="sl-shared">{coming ? "Shared. Reviewers can see the changes now, and the explanation when it is ready." : "Shared. Reviewers can see this review now."}</p>;
}

interface Props { lands?: boolean; room?: boolean; missing?: number; unsure?: string; onShared?: () => void }
/** "Share with reviewers", for the creator of a draft (§5). It asks once, and only when points are open, something is to fix that they said they'd fix, words aren't sent, or reviewers will miss
 * something. It asks the server: the page may be older, or there may be none yet. `lands`: the slides are on the screen, and show what reviewers get then; else
 * it says here that it is shared, until they go on. `room`: a line above the button says who sees the review, and gives its place to the question, so
 * that this covers nothing. `unsure`: what is said under the button of the animations, whose place is kept while there is nothing to say.
 * `missing`: how many reasons are known to be missing before there are points. */
export default function Share(p: Props) {
  const { data } = useWs(), me = useViewer(), drafts = useMemo(() => draftsOf(data.id, me?.user ?? ""), [data.id, me?.user]);
  return <DraftsContext.Provider value={drafts}><Ask {...p} /></DraftsContext.Provider>;
}

function Ask({ lands = false, room = false, missing = 0, unsure, onShared }: Props) {
  const ws = useWs(), { data } = ws, me = useViewer(), navigate = useNavigate(), { busy, refused, run } = useOnce("share"), drafts = draftsOf(data.id, me?.user ?? "");
  const [open, setOpen] = useState<{ left: string; fixes: number; lacks: string } | null>(null), [done, setDone] = useState<string | null>(null), { pathname, search, hash } = useLocation(), here = pathname + search + hash, no = useRef<HTMLButtonElement>(null), button = useRef<HTMLButtonElement>(null), back = useRef(false);
  const unsentNow = () => notSent([...drafts.here("point").map((a) => ({ noun: "about" in a ? "reason" as const : "sentence" as const })), ...drafts.under("text:").map(() => ({ noun: "edit" as const }))]), unsent = useSyncExternalStore(drafts.subscribe, unsentNow);
  const fresh = useRef(false);
  useEffect(() => { fresh.current = open !== null; if (open === null && back.current) { back.current = false; button.current?.focus(); } }, [open]);
  useEffect(() => { if (fresh.current && !busy) { fresh.current = false; no.current?.focus(); } }, [open, busy]);           // the answer that can be taken back has the focus
  if (done !== null && done !== here) setDone(null);
  if (done === here) return <Shared />;
  if (!me?.is_owner || data.detail!.review.shared_at !== null) return null;
  const share = async () => {
    await api.share(data.id);
    if (!lands) { setDone(here); onShared?.(); }
    await data.loadDetail().catch(() => { /* it is shared all the same */ });
    if (lands) navigate(ws.link(place({ kind: "guided", side: "reviewers" })), { state: { shared: true } satisfies Just });
  };
  const ask = async () => {
    const got = await api.slides(data.id).catch((e) => { if (e instanceof ApiError && e.status === 404) return null; throw e; });       // nothing explains it: there are no points
    dropStored(drafts, got ? allPoints(got.value) : [], drafts.here("point").length ? await api.reasons(data.id) : []);          // what is stored was sent, whatever the page heard of it
    const left = got ? tally(allPoints(got.value)) : missing ? `${count(missing, "reason")} missing` : "", lacks = got ? lacksSaid(got.value) : "";
    const fixes = got ? allPoints(got.value).filter((p) => p.state === "fixing") : [];
    if (left || lacks || unsentNow() || fixes.some((p) => p.kind === "fix")) setOpen({ left, fixes: promised(fixes), lacks }); else await share();
  };
  const failed = "The review could not be shared.";
  return (
    <div className={`sl-share${room ? " room" : ""}`}>
      {room && open === null && <p>Only you see this review until you share it.</p>}
      {open !== null ? (
        <div role="group" aria-label="Share it as it is?">
          <p>{unsent && <b>{`${unsent}. `}</b>}<span>{open.left && `Still open: ${open.left}. `}{open.fixes > 0 && `${open.fixes} you said you’d fix. `}{(open.left || open.fixes > 0 || unsent) && "Reviewers won’t see any of it. "}{open.lacks && `${open.lacks} `}Share anyway?</span></p>
          <Press what="no" ref={no} className="sl-btn" disabled={busy} onClick={() => { back.current = true; setOpen(null); }}>Not yet</Press>
          <Press what="yes" className="sl-btn first" disabled={busy} onClick={() => void run(share, failed)}>Share anyway</Press>
        </div>
      ) : <Press what="share" ref={button} className="sl-btn" disabled={busy} onClick={() => void run(ask, failed)}>Share with reviewers</Press>}
      {refused && <span className="error" role="alert">{refused}</span>}
      {unsure !== undefined && <p className="sl-unsure">{unsure}</p>}
    </div>
  );
}
