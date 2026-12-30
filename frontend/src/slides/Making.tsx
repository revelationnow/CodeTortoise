import { useEffect, useMemo, useState } from "react";
import { api, meanwhile } from "../api";
import { DraftsContext, draftsOf } from "../lib/drafts";
import { pollLoop } from "../lib/poll";
import { answerHint, MOST_ANSWER, reasonKey } from "./answers";
import { spell } from "../guided/text";
import Share from "./Share";
import type { Asked, Became, Told } from "./types";
import Words from "./Words";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import "./slides.css";

/** What is being done, in the words of the page. */
const STEPS: Record<Told["step"], string> = { "": "Getting ready", reasons: "Looking for why each changelist was made", batches: "Putting the changes in batches",
  chapters: "Writing the issue and the solution of each batch", points: "Looking for what could go wrong", opening: "Writing the overview" };
const ORDER = Object.keys(STEPS) as Told["step"][];
const idOf = (a: Asked) => `${a.cl} ${a.about}`;

/** What the creator has above the changes until there is an explanation (spec 2026-12-27-issue-then-solution §5): how far it is, the reasons that
 * are missing as soon as they are known, one at a time, which they can skip, and the way to share. Nothing waits for an answer. What is asked stays
 * until they leave the page: nobody loses a sentence because the explanation is ready. */
export default function Making() {
  const { data } = useWs(), me = useViewer(), { guided: { state }, review } = data.detail!, on = !!me?.is_owner && (state === "waiting" || state === "making");
  const [told, setTold] = useState<Told | null>(null), [asks, setAsks] = useState<Asked[]>([]), [over, setOver] = useState<ReadonlyMap<string, boolean>>(() => new Map()), [thanks, setThanks] = useState(false), [met, setMet] = useState<{ of: string; now: Became } | null>(null);       // `met`: what was done there in another window
  const [shared, setShared] = useState(false), [far, setFar] = useState(0);        // `far`: the last step it got to; `over`: the questions they are through with, and whether they answered
  const drafts = useMemo(() => draftsOf(data.id, me?.user ?? ""), [data.id, me?.user]);
  useEffect(() => {
    if (!on) return;
    let live = true;
    const look = () => api.making(data.id).then((t) => {
      if (!live) return;
      if (t) { setTold(t); setFar((was) => Math.max(was, ORDER.indexOf(t.step))); }
      for (const a of t?.asks ?? []) if (a.said) drafts.landed(reasonKey(a.cl, a.about), a.said.trim());        // sent when the page was left
      if (t) setAsks((was) => { const now = [...was, ...t.asks.filter((a) => !was.some((b) => idOf(a) === idOf(b)))]; return now.length === was.length ? was : now; });       // one that is being answered stays
    });
    look().catch(() => { /* the next look */ });
    const stop = pollLoop(look, 1500);
    return () => { live = false; stop(); };
  }, [on, data.id]);
  if (!me?.is_owner) return null;
  const left = asks.filter((a) => !a.said && !over.has(idOf(a))), ask = left[0], step = told ? ORDER.indexOf(told.step) : 0, draft = review.shared_at === null, again = [...over.values()].includes(true) && step < far;
  if (!on && !ask && !draft && !shared) return null;
  const doing = STEPS[told?.step ?? ""] + (told && told.of > 0 ? `: ${told.done} of ${told.of}` : "");
  const next = (sent: boolean) => { setOver((was) => new Map(was).set(idOf(ask), sent)); setThanks(sent); }, now = ask && met?.of === idOf(ask) ? met.now : null;
  return (
    <DraftsContext.Provider value={drafts}>
      <section className="sl-making" aria-label="The explanation">
        <div>
          {(on || ask) && <p role="status" className="sl-step">{!on ? "The writing is over." : again ? `Starting again with your reason. ${doing}` : doing}</p>}
          {(on || ask) && <progress max={ORDER.length} value={!on ? ORDER.length : step + (told?.of ? told.done / told.of : 0)} aria-label="How far the explanation is" />}
          {(draft || shared) && <Share room missing={asks.filter((a) => !a.said && !over.get(idOf(a))).length} onShared={() => setShared(true)} />}
        </div>
        {ask && (
          <div>
            <p className="muted">{left.length > 1 ? `${left.length} reasons are missing.` : "One reason is missing."} Nothing waits for your answer.</p>
            {now && now.state !== "open" && (now.said ? <blockquote>{spell(now.said)}<small>{now.by}</small></blockquote> : <p className="muted">Nothing to add.</p>)}
            <Words key={idOf(ask)} draft={reasonKey(ask.cl, ask.about)} label={`CL ${ask.cl}: ${ask.text}`} hint={answerHint(ask.text, ask.shown)} send="Post the reason" cancel="Skip" most={MOST_ANSWER} focus={over.size > 0}
                   post={(text) => api.giveReason(data.id, ask.cl, { text, about: ask.about, was: now?.sign ?? "" }).catch((e) => { const now = meanwhile(e); if (now) setMet({ of: idOf(ask), now }); throw e; })} onDone={next} />
            <p className="muted sl-thanks">{thanks && "Thank you, that goes into the issue."}</p>
          </div>)}
        {!ask && thanks && <p className="muted">Thank you, that goes into the issue.</p>}
      </section>
    </DraftsContext.Provider>
  );
}
