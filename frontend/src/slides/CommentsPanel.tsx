import { useId, useMemo, useSyncExternalStore } from "react";
import { Link } from "react-router-dom";
import type { Comment } from "../api";
import Comments, { answersTo, startOf } from "../components/Comments";
import { aboutHere } from "../guided/anchors";
import Prose from "../guided/Prose";
import { Threads, useTalk } from "../guided/talk";
import { count } from "../guided/text";
import { hereKey } from "../lib/drafts";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { type Spot, stopsOf } from "./order";
import { spotOfItem } from "./points";
import { isOpen, mayShow, type Placed, spotOf, thingOf, type Unsent } from "./places";
import type { SlidesView } from "./types";

const NONE: Comment[] = [], WHOLE = {}, ON_ALL = hereKey("review", WHOLE);

/** Every comment that the reader may see here and draft of theirs, with the batch and topic that show it. */
export function usePlaced(v: SlidesView): Placed {
  const { comments } = useWs().data, { index, drafts, pending } = useTalk();
  const written = useSyncExternalStore(drafts.subscribe, () => JSON.stringify([drafts.written().map((b) => [b.key, drafts.own(b) ? drafts.text(b.key) : ""]), drafts.answers().map((a) => [a.key, drafts.text(a.key)]), drafts.text(ON_ALL)]));
  return useMemo(() => {
    const by = new Map(comments.map((c) => [c.id, c])), answers = new Map<number, Comment[]>();
    for (const c of comments) if (c.parent_id !== null) answers.set(c.parent_id, [...(answers.get(c.parent_id) ?? []), c]);
    const roots = comments.filter((c) => c.parent_id === null && mayShow(c, v.role))
      .map((root) => ({ root, at: spotOf(root.anchor_kind, root.anchor, v, index), open: isOpen(root, answers.get(root.id) ?? NONE) }));
    const boxes: Unsent[] = drafts.written().filter((b) => b.kind !== "point" || v.role === "creator").map((box) => ({ key: box.key, text: drafts.own(box) ? drafts.text(box.key)! : "", at: spotOf(box.kind, box.anchor, v, index, true), kind: box.kind, anchor: box.anchor, box }));
    const all = drafts.text(ON_ALL)?.trim() ? [{ key: ON_ALL, text: drafts.text(ON_ALL)!, at: null, kind: "review", anchor: WHOLE }] : [];
    const replies: Unsent[] = drafts.answers().flatMap(({ key, to }) => {
      const c = by.get(to), r = c && roots.find(({ root }) => root.id === (c.parent_id ?? c.id));
      return r && drafts.text(key) !== (key.startsWith("edit:") ? c.body : "") ? [{ key, text: drafts.text(key)!, at: r.at, kind: r.root.anchor_kind, anchor: r.root.anchor, to }] : [];
    });
    return { roots, drafts: [...(pending ? boxes.filter((b) => b.at) : boxes), ...replies, ...all] };       // a line of a file that is on its way isn't gone
  }, [comments, v, index, drafts, pending, written]);      // eslint-disable-line react-hooks/exhaustive-deps
}

/** All that was said in the review: what the reader hasn't sent, what is on the whole of it, on each batch, with a link to where it stands, and
 * what no batch shows, which is told with what it was about. */
export default function CommentsPanel({ view: v, placed }: { view: SlidesView; placed: Placed }) {
  const { data } = useWs(), others = placed.roots.filter(({ root, at }) => !at && root.anchor_kind !== "review");
  const lost = placed.drafts.filter((d) => d.box && !d.at), kept = placed.drafts.filter((d) => d.text && !lost.includes(d));
  return (
    <div className="sl-comments">
      {kept.length + lost.length > 0 && (
        <Part title="Not sent yet">
          {kept.length > 0 && <ul>{kept.map((d) => <Kept key={d.key} draft={d} view={v} />)}</ul>}
          {lost.map(({ box }) => <div key={box!.key}><p className="cm-about">{aboutHere({ anchor_kind: box!.kind, anchor: box!.anchor } as Comment)}</p><Threads roots={NONE} boxes={[box!]} /></div>)}
        </Part>)}
      <Part title="On the whole review">
        <Threads roots={placed.roots.filter(({ root }) => root.anchor_kind === "review").map(({ root }) => root)} boxes={[]} />
        <Comments reviewId={data.id} comments={NONE} kind="review" anchor={WHOLE} onChange={data.loadComments} />
      </Part>
      {stopsOf(v).map((b) => {
        const here = placed.roots.filter(({ at }) => at?.batch === b.n);
        return here.length > 0 && <Part key={b.n} title={b.short}><ul>{here.map(({ root, at }) => <Entry key={root.id} root={root} view={v} at={at!} />)}</ul></Part>;
      })}
      {others.length > 0 && (
        <Part title="Not shown in a batch">
          {others.map(({ root }) => <div key={root.id}><p className="cm-about">{aboutHere(root)}</p><Threads roots={[root]} boxes={[]} /></div>)}
        </Part>)}
    </div>
  );
}

function Part({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId();
  return <section aria-labelledby={id}><h3 id={id}><Prose text={title} /></h3>{children}</section>;
}

/** What a link of the list says of where it leads, for the page: Back returns to the list, and `draft` is what it goes to. */
export interface From { from: "comments"; draft?: string }
const guided = (at: Spot, spot?: string) => place({ kind: "guided", ...(at.batch === null ? {} : { batch: at.batch }), ...(at.side ? { side: at.side } : {}), ...(spot ? { spot } : {}) });

function Entry({ root: c, view, at }: { root: Comment; view: SlidesView; at: Spot }) {
  const ws = useWs(), answers = answersTo(c, ws.data.comments).length;
  return (
    <li className={c.resolved ? "done" : undefined}>
      <Link to={ws.link(guided({ ...at, topic: 0 }, `comment-${c.id}`))} state={{ from: "comments" } satisfies From}><span><b>{c.author}:</b> {startOf(c.body)}</span>
        <small>{[thingOf(c, view), answers && count(answers, "answer"), c.resolved && "Resolved"].filter(Boolean).join(", ")}</small></Link>
    </li>
  );
}

/** Something unsent that has its place, with the way there. */
function Kept({ draft: d, view }: { draft: Unsent; view: SlidesView }) {
  const ws = useWs(), slide = d.at && stopsOf(view).find((b) => b.n === d.at!.batch), whole = d.kind === "review" && !d.to;
  const thing = slide ? `${thingOf({ anchor_kind: d.kind, anchor: d.anchor } as Comment, view)}, ${slide.short}` : d.kind === "review" ? "The whole review" : aboutHere({ anchor_kind: d.kind, anchor: d.anchor } as Comment);
  const spot = whole ? "comments" : d.at && !d.to ? (d.kind === "point" ? spotOfItem(slide!, d.at.topic) : d.at.topic > 0 ? "solution" : undefined) : `comment-${d.to}`;
  return (
    <li>
      <Link to={ws.link(guided(d.at ?? { batch: null, topic: 0 }, spot))} state={{ from: "comments", draft: d.key } satisfies From}><span><span aria-hidden>✎ </span>{startOf(d.text)}</span>
        <small>{[d.to && (d.key.startsWith("edit:") ? "An edit" : "An answer"), <Prose key="at" text={thing} />].flatMap((x, i) => (x ? [i > 0 && d.to ? ", " : "", x] : []))}</small></Link>
    </li>
  );
}
