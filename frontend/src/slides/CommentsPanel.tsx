import { useId, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Link } from "react-router-dom";
import type { Comment } from "../api";
import Comments, { answersTo, startOf } from "../components/Comments";
import { aboutHere } from "../guided/anchors";
import Prose from "../guided/Prose";
import { Threads, useTalk } from "../guided/talk";
import { count } from "../guided/text";
import { hereKey } from "../lib/drafts";
import Press from "../lib/Press";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { answerKey } from "./answers";
import { type Spot, stopsOf } from "./order";
import { itemAt, spotOfItem } from "./points";
import { keysOn, unsentOn } from "./PointCard";
import { editsOn, isOpen, mayShow, type Placed, spotOf, thingOf, type Unsent, wishesOn } from "./places";
import type { SlidesView } from "./types";

const NONE: Comment[] = [], WHOLE = {}, ON_ALL = hereKey("review", WHOLE);

/** Every comment that the reader may see here and draft of theirs, with the batch and topic that show it. */
export function usePlaced(v: SlidesView): Placed {
  const { comments, commentsLoaded } = useWs().data, { index, drafts, pending } = useTalk();
  const written = useSyncExternalStore(drafts.subscribe, () => JSON.stringify([drafts.written().map((b) => [b.key, drafts.own(b) ? drafts.text(b.key) : ""]), drafts.answers().map((a) => [a.key, drafts.text(a.key)]), drafts.text(ON_ALL), drafts.under("wish:"), drafts.under("text:"), drafts.here("point").map((a) => [a, drafts.text(hereKey("point", a))])]));
  return useMemo(() => {
    const by = new Map(comments.map((c) => [c.id, c])), answers = new Map<number, Comment[]>();
    for (const c of comments) if (c.parent_id !== null) answers.set(c.parent_id, [...(answers.get(c.parent_id) ?? []), c]);
    const roots = comments.filter((c) => c.parent_id === null && mayShow(c, v.role))
      .map((root) => ({ root, at: spotOf(root.anchor_kind, root.anchor, v, index), open: isOpen(root, answers.get(root.id) ?? NONE) }));
    const boxes: Unsent[] = drafts.written().filter((b) => b.kind !== "point" || v.role === "creator").map((box) => ({ key: box.key, text: drafts.own(box) ? drafts.text(box.key)! : "", at: spotOf(box.kind, box.anchor, v, index, true), kind: box.kind, anchor: box.anchor, box }));
    const all = drafts.text(ON_ALL)?.trim() ? [{ key: ON_ALL, text: drafts.text(ON_ALL)!, at: null, kind: "review", anchor: WHOLE }] : [];
    const replies: Unsent[] = drafts.answers().flatMap(({ key, to }): Unsent[] => {
      const c = by.get(to);
      if (!c && commentsLoaded) return [{ key, text: drafts.text(key)!, at: null, kind: "batch", anchor: {}, gone: true, to }];              // deleted while the page was shut
      const r = c && roots.find(({ root }) => root.id === (c.parent_id ?? c.id));
      return r && drafts.text(key) !== (key.startsWith("edit:") ? c.body : "") ? [{ key, text: drafts.text(key)!, at: r.at, kind: r.root.anchor_kind, anchor: r.root.anchor, to }] : [];
    });
    const points: Unsent[] = [];                           // the creator's words on their points, and on what isn't asked any more
    if (v.role === "creator") {
      const found = new Set<string>();
      for (const s of v.batches) for (const p of s.points ?? []) for (const { key, text, noun } of unsentOn(p, (k) => drafts.text(k))) {
        if (!found.has(key)) points.push({ key, text, noun, at: { batch: s.n, topic: itemAt(s, p.key) }, kind: "point", anchor: { key: p.key, text: p.title } });
        found.add(key);
      }
      const known = new Set(v.batches.flatMap((s) => (s.points ?? []).flatMap(keysOn)));
      for (const a of drafts.here("point")) {
        const key = hereKey("point", a), home = v.batches.find((s) => s.issue?.quotes.some((q) => q.by && answerKey(q) === key));
        if (!known.has(key) && home) points.push({ key, text: drafts.text(key)!, noun: "reason", at: { batch: home.n, topic: 0, side: "reviewers" }, kind: "batch", anchor: { key: home.key, text: home.issue!.name } });
        else if (!known.has(key)) points.push({ key, text: drafts.text(key)!, noun: "about" in a ? "reason" : "sentence", at: null, kind: "point", anchor: a, gone: true });
      }
    }
    return { roots: roots.filter(({ root }) => !root.deleted), deleted: roots.filter(({ root }) => root.deleted), drafts: [...(pending ? boxes.filter((b) => b.at) : boxes), ...points, ...wishesOn(v, drafts.under("wish:")), ...editsOn(v, drafts.under("text:")), ...replies, ...all] };       // a line of a file that is on its way isn't gone
  }, [comments, commentsLoaded, v, index, drafts, pending, written]);      // eslint-disable-line react-hooks/exhaustive-deps
}

/** All that was said in the review: what the reader hasn't sent elsewhere (what is written in this list itself stands there, and a line about it would move
 * its button), what is on the whole of it, on each batch, with a link to where it stands, and
 * what no batch shows, which is told with what it was about. */
export default function CommentsPanel({ view: v, placed }: { view: SlidesView; placed: Placed }) {
  const { data } = useWs(), all = [...placed.roots, ...placed.deleted].sort((a, b) => a.root.id - b.root.id), others = all.filter(({ root, at }) => !at && root.anchor_kind !== "review");
  const lost = placed.drafts.filter((d) => d.box && !d.at), gone = placed.drafts.filter((d) => d.gone), kept = placed.drafts.filter((d) => d.text && d.at), box = useRef<HTMLDivElement>(null);
  return (
    <div className="sl-comments" ref={box} tabIndex={-1}>
      {!data.commentsLoaded && <p className="muted" role="status">The comments are on their way.</p>}
      {kept.length + lost.length + gone.length > 0 && (
        <Part title="Not sent yet">
          {kept.length > 0 && <ul>{kept.map((d) => <Kept key={d.key} draft={d} view={v} />)}</ul>}
          {gone.map((d) => <Gone key={d.key} draft={d} onDrop={() => box.current!.focus({ preventScroll: true })} />)}
          {lost.map(({ box }) => <div key={box!.key}><p className="cm-about">{aboutHere({ anchor_kind: box!.kind, anchor: box!.anchor } as Comment)}</p><Threads roots={NONE} boxes={[box!]} /></div>)}
        </Part>)}
      <Part title="On the whole review">
        <Threads roots={all.filter(({ root }) => root.anchor_kind === "review").map(({ root }) => root)} boxes={[]} />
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
  const ws = useWs(), answers = answersTo(c, ws.data.comments).filter((a) => !a.deleted).length;
  return (
    <li className={c.resolved ? "done" : undefined}>
      <Link to={ws.link(guided({ ...at, topic: 0 }, `comment-${c.id}`))} state={{ from: "comments" } satisfies From}><span><b>{c.author}:</b> {startOf(c.body)}</span>
        <small>{[thingOf(c, view), answers && count(answers, "answer"), c.resolved && "Resolved"].filter(Boolean).join(", ")}</small></Link>
    </li>
  );
}

/** What was written on a point or a question that a newer explanation doesn't have, on a text that isn't there any more, or on a comment that was deleted while the page was shut: to be read, copied and thrown away. */
function Gone({ draft: d, onDrop }: { draft: Unsent; onDrop: () => void }) {
  const { drafts } = useTalk(), text = useRef<HTMLTextAreaElement>(null), [copied, setCopied] = useState(false), cl = Number(d.anchor.cl);
  const copy = () => {                                     // the browser's own clipboard is there only for a page with a certificate
    text.current!.select();
    const byHand = () => { try { return document.execCommand("copy"); } catch { return false; } };
    if (navigator.clipboard) void navigator.clipboard.writeText(d.text).then(() => setCopied(true), () => setCopied(byHand())); else setCopied(byHand());
  };
  return (
    <div className="sl-gone">
      <p className="cm-about">{d.to ? (d.key.startsWith("edit:") ? "An edit of your comment. It was deleted." : "An answer. The comment it was for was deleted.") : d.noun === "edit" ? "Your edit of a text. A new explanation has another in its place." : <>{d.noun === "reason" && cl > 0 ? `A reason for CL ${cl}. ` : ""}This isn’t asked any more.</>}</p>
      <textarea ref={text} readOnly rows={2} value={d.text} aria-label="What you wrote" />
      <div className="sl-acts"><button type="button" className="sl-btn" onClick={copy}>Copy</button><Press what="drop" className="sl-btn" onClick={() => { drafts.drop(d.key); onDrop(); }}>Throw away</Press>
        <span role="status" className="muted">{copied ? "Copied" : ""}</span></div>
    </div>
  );
}

/** Something unsent that has its place, with the way there. */
function Kept({ draft: d, view }: { draft: Unsent; view: SlidesView }) {
  const ws = useWs(), slide = d.at && stopsOf(view).find((b) => b.n === d.at!.batch), whole = d.kind === "review" && !d.to;
  const thing = slide ? `${thingOf({ anchor_kind: d.kind, anchor: d.anchor } as Comment, view)}, ${slide.short}` : d.kind === "review" ? "The whole review" : aboutHere({ anchor_kind: d.kind, anchor: d.anchor } as Comment);
  const spot = whole ? "comments" : d.at && !d.to ? (d.kind === "point" || (view.role === "creator" && !d.at.side) ? spotOfItem(slide!, d.at.topic) : d.at.topic > 0 ? "solution" : undefined) : `comment-${d.to}`;
  return (
    <li>
      <Link to={ws.link(guided(d.at ?? { batch: null, topic: 0 }, spot))} state={{ from: "comments", draft: d.key } satisfies From}><span><span aria-hidden>✎ </span>{startOf(d.text)}</span>
        <small>{[d.to && (d.key.startsWith("edit:") ? "An edit" : "An answer"), <Prose key="at" text={thing} />].flatMap((x, i) => (x ? [i > 0 && d.to ? ", " : "", x] : []))}</small></Link>
    </li>
  );
}
