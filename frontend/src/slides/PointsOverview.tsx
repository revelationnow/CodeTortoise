import { type ReactNode, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AiName } from "../components/AiText";
import Prose from "../guided/Prose";
import { dayOf } from "../lib/day";
import { useWs } from "../workspace/context";
import { at as place } from "../workspace/address";
import CommentsPanel from "./CommentsPanel";
import { toDraft } from "./draft";
import { unsureSaid } from "./lacks";
import Missing from "./Missing";
import { type Spot, topicsOf } from "./order";
import { Map } from "./Overview";
import { notSent, type Placed, unsentIn } from "./places";
import { allPoints, isDone, isOpen, isSettled, listOf, fixesSaid, placesSaid, tally, worstOf, WORD } from "./points";
import { Pencil, statusOf } from "./Points";
import { Lost, TakenBack } from "./Reads";
import Share from "./Share";
import type { Slide, SlidesView } from "./types";

/** How a batch stands on the creator's map: by the worst that is still open in it, then by what they said they'd fix. */
function look(b: Slide): { cls: string; says: string } {
  const worst = worstOf(b), n = (b.points ?? []).filter(isOpen).length, fixes = fixesSaid(b.points ?? []);
  return worst ? { cls: worst, says: `${[`${n} open`, fixes].filter(Boolean).join(", ")}: ` } : fixes ? { cls: "owed", says: `${fixes}: ` } : { cls: isSettled(b) ? "ok" : "", says: "" };
}

/** The creator's overview (§5): what could go wrong in the change, the most harmful first, and the way to share it. The rest is as on the reviewers'
 * (`Overview`), and in the same places. */
export default function PointsOverview({ view: v, to, nav, lost, placed, comments, comment, draft }:
  { view: SlidesView; to: (at: Spot) => string; nav: ReactNode; lost: string; placed: Placed; comments: boolean; comment: number | null; draft: string | null }) {
  const ws = useWs(), shared = ws.data.detail!.review.shared_at, box = useRef<HTMLDivElement>(null), [map, setMap] = useState(false), unsent = placed.drafts.filter((d) => d.text), said = placed.roots.length ? `Comments ${placed.roots.length}` : "Comments";
  useLayoutEffect(() => {
    const el = comment === null ? null : box.current!.querySelector<HTMLElement>(`[data-comment="${comment}"]`);
    el?.scrollIntoView({ block: "nearest" });
    el?.focus({ preventScroll: true });
  }, [comment]);
  useLayoutEffect(() => { if (draft !== null) toDraft(box.current!, draft); }, [draft, comment]);
  const items = listOf(v), points = allPoints(v), places = placesSaid(v.batches.map((b) => b.more)), bare = v.batches.length > 0 && !v.batches.some((b) => topicsOf(b).length);
  const head = [tally(points), fixesSaid(points)].filter(Boolean).join(", ") || (places ? `Other places: ${places}` : items.length ? "Everything is settled" : "Nothing to settle");
  return (
    <div ref={box} tabIndex={-1} className={`sl-overview${map ? " with-map" : ""}`}>
      <div className="sl-about">
        <h1 tabIndex={-1}><AiName><Prose text={v.headline} /></AiName></h1>
        <p className="muted">{lost && <span role="status">{lost} </span>}Only you see this page. {shared !== null ? "The review is shared. " : tally(points) ? "Settle these points before you share the review. " : ""}Reviewers get the issue and the solution of each batch.</p>
      </div>
      {v.systems.length > 0 && <Map view={v} look={look} to={(n) => to({ batch: n, topic: 0 })} legend="Red: something to fix, a ring once you said you’ll fix it. Yellow: to check. Blue: a reason is missing. Green: settled." />}
      <section className="sl-list" aria-labelledby="sl-list">
        <div className="sl-listhead">
          <h2 id="sl-list">{comments ? "Comments" : head}</h2>
          <Link className="sl-btn" aria-label={comments || !unsent.length ? undefined : `${said}. ${notSent(unsent)}`} title={comments ? undefined : "All that was said in this review"} to={ws.link(place({ kind: "guided", ...(comments ? {} : { spot: "comments" }) }))}>
            {comments ? "Back to the points" : <>{said}{unsent.length > 0 && <span className="sl-mark unsent">✎ {unsent.length} not sent</span>}</>}</Link>
        </div>
        {comments ? <CommentsPanel view={v} placed={placed} /> : !items.length
          ? <p>{bare ? "Nothing explains this change, so there are no points." : "The AI found nothing to fix, to check or to ask, and no open check is left."} You can look at what reviewers get, and share it.</p>
          : <ol>
            {items.map(({ slide: b, topic, item }) => {
              const status = statusOf(item), unsent = item.point ? unsentIn(placed, b.n, topic) : [];
              return (
                <li key={item.id} className={isDone(item) ? "done" : undefined}>
                  <Link to={to({ batch: b.n, topic })}>{item.point ? <span className={`sl-tag ${item.point.kind}`}>{WORD[item.point.kind]}</span> : <span className="sl-tag more" aria-hidden>+</span>}
                    <span className="sl-what">{unsent.length > 0 && <><Pencil says={notSent(unsent)} /> </>}<Prose text={item.title} /></span><small><Prose text={b.short} />{status && `. ${status}`}</small></Link>
                </li>);
            })}
          </ol>}
        {!comments && <div className="sl-post sl-foot"><TakenBack each slides={v.batches} /><Lost each slides={v.batches} /><Missing /><Share lands unsure={unsureSaid(v)} />{shared !== null && <p className="muted">Shared with reviewers on {dayOf(shared)}.</p>}</div>}
      </section>
      <div className="sl-start">{nav}</div>
      {v.systems.length > 0 && <button type="button" className="sl-btn sl-showmap" aria-pressed={map} onClick={() => setMap(!map)}>{map ? "Show the list" : "Show the map"}</button>}
    </div>
  );
}
