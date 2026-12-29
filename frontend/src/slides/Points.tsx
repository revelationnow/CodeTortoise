import { useLayoutEffect, useRef, useSyncExternalStore } from "react";
import Again, { useAct } from "../guided/Again";
import Prose from "../guided/Prose";
import { useTalk } from "../guided/talk";
import { useWs } from "../workspace/context";
import type { At } from "./moment";
import MorePlaces from "./MorePlaces";
import { type Item, itemsOf, waits, WORD } from "./points";
import { notSent } from "./places";
import PointCard, { BECAME, unsentOn } from "./PointCard";
import type { Slide } from "./types";

/** What became of a point, in the words that its row has room for; "": it still waits. The other places say it in their title. */
export const statusOf = (i: Item): string => (i.point && i.point.state !== "open" ? BECAME[i.point.state] : "");

/** That something was written there and not sent. */
export const Pencil = ({ says }: { says: string }) => <span className="sl-mark unsent" title={says}><span aria-hidden>✎</span><span className="vh">{says}</span></span>;

/** The left of a slide on the creator's side: what the batch is about in two lines, the open one of its points, and under it all of them. */
export default function Points({ slide: s, at, read, onTopic, onLine }:
  { slide: Slide; at: number; read: (id: string) => boolean; onTopic: (topic: number, byMouse: boolean) => void; onLine: (at: At) => void }) {
  const items = itemsOf(s), item = items[at], { drafts } = useTalk(), act = useAct(), again = useWs().data.detail!.guided.why ? null : act;
  const written = useSyncExternalStore(drafts.subscribe, () => JSON.stringify(Object.fromEntries(items.flatMap((i) => { const some = i.point ? unsentOn(i.point, (k) => drafts.text(k)) : []; return some.length ? [[i.id, notSent(some)]] : []; }))));
  const unsent = JSON.parse(written) as Record<string, string>;
  const list = useRef<HTMLOListElement>(null);
  useLayoutEffect(() => {                                  // the list alone moves, and only as far as it must
    const ol = list.current, row = ol?.children[at] as HTMLElement | undefined;
    if (!ol || !row) return;
    const box = ol.getBoundingClientRect(), r = row.getBoundingClientRect();
    if (r.top < box.top) ol.scrollTop -= box.top - r.top; else if (r.bottom > box.bottom) ol.scrollTop += r.bottom - box.bottom;
  }, [at, s.key]);
  return (
    <div className="sl-left sl-points">
      <h1 title={s.title}><Prose text={s.short} /></h1>
      <dl className="sl-facts">
        {[s.issue, s.solution].map((t) => t && <div key={t.name}><dt>{t.name}</dt><dd title={t.title}><Prose text={t.title} /></dd></div>)}
        {!s.issue && !s.solution && <div><dd>Nothing explains this batch yet.</dd>{s.n > 0 && <Again act={again} />}</div>}
      </dl>
      {!item ? <div className="sl-bare"><p>Nothing to settle here. The code is here to read.</p></div>
        : item.point ? <PointCard key={item.id} slide={s} point={item.point} onLine={onLine} /> : <MorePlaces key={item.id} slide={s} more={item.more} title={item.title} onLine={onLine} />}
      {items.length > 0 && (
        <ol ref={list} className="sl-items" aria-label="To settle in this batch">
          {items.map((i, n) => {
            const status = statusOf(i), now = n === at;
            return (
              <li key={i.id} className={i.point && status ? "done" : undefined}>
                <button type="button" aria-current={now || undefined} onClick={(e) => onTopic(n, e.detail > 0)}>
                  {i.point && <span className={`sl-tag ${i.point.kind}`}>{WORD[i.point.kind]}</span>}<span className="sl-what"><Prose text={i.title} /></span>
                  <small>{unsent[i.id] ? <Pencil says={unsent[i.id]} /> : status || (!now && !read(i.id) ? "Unread" : now || !waits(i) ? "" : "Open")}</small>
                </button>
              </li>);
          })}
        </ol>)}
    </div>
  );
}
