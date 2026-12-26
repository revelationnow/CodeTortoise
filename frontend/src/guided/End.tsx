import { useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { errorText } from "../api";
import AiText from "../components/AiText";
import { NOT_POSTED, POSTED, postSummary } from "../components/SwarmPanel";
import { useViewer } from "../viewer";
import { useWs } from "../workspace/context";
import { aboutHere, placeOf } from "./anchors";
import { leftOpen, nothingLeft } from "./end";
import { useBatchLink } from "./links";
import Prose from "./Prose";
import { Threads, useTalk, useUnplaced } from "./talk";
import { spell } from "./text";
import type { ReadView } from "./types";

/** The end of the page (§5.3): what is still open, each a link to it, the owner's way to tell Swarm, and the comments and drafts whose
 * place this read doesn't have. */
export default function End({ view }: { view: ReadView }) {
  const { data } = useWs(), { index } = useTalk(), to = useBatchLink(), id = useId();
  const { comments, commentsLoaded, marks } = data;
  const left = useMemo(() => (marks && commentsLoaded ? leftOpen(view, marks, comments) : null), [view, marks, comments, commentsLoaded]);
  const others = useMemo(() => comments.filter((c) => c.parent_id === null && !placeOf(c, view, index)), [comments, view, index]);
  const drafts = useUnplaced();
  return (
    <div className="gd-end">
      {left && nothingLeft(left) && <p tabIndex={-1}>Nothing is left open.</p>}
      {left && !nothingLeft(left) && (
        <section aria-labelledby={id}>
          <h2 id={id} tabIndex={-1}>Still open</h2>
          {left.questions.length > 0 && (
            <><h3>Questions</h3><ul className="gd-rows">{left.questions.map((q) => (
              <li key={`${q.n}${q.at}`}><AiText><Link to={to(q.n, q.at)}><Prose text={q.text} /></Link></AiText></li>))}</ul></>
          )}
          {left.also.length > 0 && (
            <><h3>Also affected</h3><ul className="gd-rows">{left.also.map((r) => (
              <li key={`${r.n}${r.at}`}><Link to={to(r.n, r.at)}><Prose text={r.text} /></Link></li>))}</ul></>
          )}
          {left.comments.length > 0 && (
            <><h3>Comments awaiting an answer</h3><ul className="gd-rows">{left.comments.map(({ root: c, n }) => (
              <li key={c.id}><Link to={to(n, `comment-${c.id}`)}>{c.author}: {short(c.body)}</Link></li>))}</ul></>
          )}
        </section>
      )}
      <Post />
      {drafts.length > 0 && (
        <Listed title="Comments you haven't sent">
          {drafts.map((b) => (
            <div key={b.key}>
              <p className="cm-about">{aboutHere({ anchor_kind: b.kind, anchor: b.anchor } as never)}</p>
              <Threads roots={[]} boxes={[b]} />
            </div>
          ))}
        </Listed>
      )}
      {others.length > 0 && (
        <Listed title="Comments on other things">
          {others.map((c) => <div key={c.id}><p className="cm-about">{aboutHere(c)}</p><Threads roots={[c]} boxes={[]} /></div>)}
        </Listed>
      )}
    </div>
  );
}

function Listed({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId();
  return <section aria-labelledby={id} className="gd-others"><h2 id={id} className="gd-h3">{title}</h2>{children}</section>;
}

const SHORT = 120;
/** The start of a comment, on one line. */
const short = (body: string) => { const t = spell(body.replace(/\s+/g, " ").trim()); return t.length > SHORT ? `${t.slice(0, SHORT - 1)}…` : t; };

/** The owner's "Post summary link", one for each Swarm review the changelists have. */
function Post() {
  const { data } = useWs(), me = useViewer(), [said, setSaid] = useState<{ text: string; failed: boolean } | null>(null), [busy, setBusy] = useState(false);
  const { cls } = data.detail!, reviews = cls.filter((c, i) => c.swarm && cls.findIndex((x) => x.swarm?.id === c.swarm!.id) === i);
  if (!me?.is_owner || !reviews.length) return null;
  const post = (cl: number) => {
    setSaid(null);
    setBusy(true);
    postSummary(data.id, cl).then(() => { setSaid({ text: POSTED, failed: false }); void data.loadDetail(); },
                                  (e) => setSaid({ text: errorText(e, NOT_POSTED), failed: true })).finally(() => setBusy(false));
  };
  return (
    <div className="gd-post">
      {reviews.map((c) => (
        <div key={c.cl} className="gd-asks">
          <button type="button" disabled={busy} onClick={() => post(c.cl)}>Post summary link</button>
          <span className="muted">Sends the headline and what is still open to <a href={c.swarm!.url} target="_blank" rel="noreferrer">Swarm review #{c.swarm!.id}</a>.</span>
        </div>
      ))}
      {said && <p className={said.failed ? "error" : "ok"} role={said.failed ? "alert" : "status"}>{said.text}</p>}
    </div>
  );
}
