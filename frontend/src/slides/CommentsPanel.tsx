import { useId, useSyncExternalStore } from "react";
import { Link } from "react-router-dom";
import type { Comment } from "../api";
import Comments from "../components/Comments";
import { aboutHere } from "../guided/anchors";
import Prose from "../guided/Prose";
import { Threads, useTalk } from "../guided/talk";
import { count, spell } from "../guided/text";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { mayShow, type Placed, spotOf, thingOf } from "./places";
import { stopsOf } from "./order";
import type { SlidesView } from "./types";

/** Every comment that the reader may see here and draft of theirs, with the batch and topic that show it. */
export function usePlaced(v: SlidesView): Placed {
  const { comments } = useWs().data, { index, drafts, pending } = useTalk();
  useSyncExternalStore(drafts.subscribe, () => drafts.written().map((b) => `${drafts.own(b) ? "!" : "?"}${b.key}`).join("\n") + drafts.here("review").length);
  const roots = comments.filter((c) => c.parent_id === null && mayShow(c, v.role)).map((root) => ({ root, at: spotOf(root.anchor_kind, root.anchor, v, index) }));
  const boxes = drafts.written().map((box) => ({ box, own: drafts.own(box), at: spotOf(box.kind, box.anchor, v, index, true) }));
  return { roots, drafts: pending ? boxes.filter((b) => b.at) : boxes, review: drafts.here("review").length > 0 };       // a line of a file that is on its way isn't gone
}

const SHORT = 140;
/** The start of a comment, on one line. */
const short = (body: string) => { const t = spell(body.replace(/\s+/g, " ").trim()); return t.length > SHORT ? `${t.slice(0, SHORT - 1)}…` : t; };

/** All that was said in the review: on the whole of it, on each batch, with a link to where it stands, and what no batch shows, which is
 * told with what it was about. */
export default function CommentsPanel({ view: v, placed }: { view: SlidesView; placed: Placed }) {
  const { data } = useWs(), lost = placed.drafts.filter((d) => !d.at), others = placed.roots.filter(({ root, at }) => !at && root.anchor_kind !== "review");
  return (
    <div className="sl-comments">
      {lost.length > 0 && (
        <Part title="Not sent yet">
          {lost.map(({ box }) => <div key={box.key}><p className="cm-about">{aboutHere({ anchor_kind: box.kind, anchor: box.anchor } as Comment)}</p><Threads roots={[]} boxes={[box]} /></div>)}
        </Part>)}
      <Part title="On the whole review">
        <Threads roots={placed.roots.filter(({ root }) => root.anchor_kind === "review").map(({ root }) => root)} boxes={[]} />
        <Comments reviewId={data.id} comments={NONE} kind="review" anchor={WHOLE} onChange={data.loadComments} />
      </Part>
      {stopsOf(v).map((b) => {
        const here = placed.roots.filter(({ at }) => at?.batch === b.n);
        return here.length > 0 && <Part key={b.n} title={b.short}><ul>{here.map(({ root }) => <Entry key={root.id} root={root} view={v} batch={b.n} />)}</ul></Part>;
      })}
      {others.length > 0 && (
        <Part title="Not shown in a batch">
          {others.map(({ root }) => <div key={root.id}><p className="cm-about">{aboutHere(root)}</p><Threads roots={[root]} boxes={[]} /></div>)}
        </Part>)}
    </div>
  );
}
const NONE: Comment[] = [], WHOLE = {};

function Part({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId();
  return <section aria-labelledby={id}><h3 id={id}><Prose text={title} /></h3>{children}</section>;
}

function Entry({ root: c, view, batch }: { root: Comment; view: SlidesView; batch: number }) {
  const ws = useWs(), answers = ws.data.comments.filter((x) => x.parent_id === c.id).length;
  return (
    <li className={c.resolved ? "done" : undefined}>
      <Link to={ws.link(place({ kind: "guided", batch, spot: `comment-${c.id}` }))}><span><b>{c.author}:</b> {short(c.body)}</span>
        <small>{[thingOf(c, view), answers && count(answers, "answer"), c.resolved && "Resolved"].filter(Boolean).join(", ")}</small></Link>
    </li>
  );
}
