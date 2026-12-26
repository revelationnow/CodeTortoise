import { Fragment, useId, useMemo } from "react";
import { Link } from "react-router-dom";
import AiText from "../components/AiText";
import { PostSummary } from "../components/SwarmPanel";
import { useViewer } from "../viewer";
import { at } from "../workspace/address";
import { STATE_LABEL } from "../workspace/findings";
import { useWs } from "../workspace/context";
import { aboutHere, placeOf } from "./anchors";
import { doneOf, leftOpen, nothingLeft } from "./end";
import { VERDICT } from "./Connected";
import { spotId, useBatchLink } from "./links";
import { Settle } from "./Settle";
import Prose from "./Prose";
import { Threads, useTalk, useUnplaced } from "./talk";
import { spell } from "./text";
import type { OpenRow, ReadView } from "./types";

/** The end of the page (§5.3): what is still open, each a link to it, the owner's way to tell Swarm, and the comments and drafts whose
 * place this read doesn't have. */
export default function End({ view }: { view: ReadView }) {
  const { data } = useWs(), { index } = useTalk(), to = useBatchLink(), id = useId();
  const { comments, commentsLoaded, marks, findings } = data;
  const left = useMemo(() => (marks && commentsLoaded ? leftOpen(view, marks, comments, findings) : null), [view, marks, comments, commentsLoaded, findings]);
  const others = useMemo(() => comments.filter((c) => c.parent_id === null && !placeOf(c, view, index)), [comments, view, index]);
  const drafts = useUnplaced();
  return (
    <div className="gd-end">
      <Unjudged view={view} />
      {left && nothingLeft(left) && <p tabIndex={-1}>Nothing is left open.</p>}
      {left && !nothingLeft(left) && (
        <section aria-labelledby={id}>
          <h2 id={id} tabIndex={-1}>Still open</h2>
          {KINDS.map(([kind, title]) => [title, left.rows.filter((r) => r.kind === kind)] as const).map(([title, rows]) => rows.length > 0 && (
            <Fragment key={title}><h3>{title}</h3><ul className="gd-rows">{rows.map((r) => (
              <li key={`${r.n}${r.at}`}><AiText ai={!!r.verdict || r.kind === "question"}>
                {r.n >= 0 ? <Link to={to(r.n || null, r.at)}><Said row={r} /></Link> : <Said row={r} />}
                {r.kind === "also" && doneOf(r, marks!) > 0 && <span className="muted"> ({doneOf(r, marks!)} of {r.checks.length} checked)</span>}</AiText></li>))}</ul></Fragment>
          ))}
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

const KINDS = [["place", "Side effects and unclear places"], ["unjudged", "Not judged"], ["question", "Questions"], ["also", "Also affected"], ["other", "Other checks"]] as const;
const Said = ({ row: r }: { row: OpenRow }) => <>{r.verdict && <b className={r.verdict}>{VERDICT[r.verdict]}. </b>}<Prose text={r.text} /></>;

/** The findings no model has judged that no chapter holds: nobody would hear of them otherwise. One without a check is settled by its
 * state, which only the owner sets. */
function Unjudged({ view }: { view: ReadView }) {
  const ws = useWs(), id = useId(), me = useViewer();
  if (!view.unjudged.length) return null;
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="gd-h3">Not judged</h2>
      <p className="muted">The analysis found this, and no model has judged it.</p>
      <ul className="gd-rows">
        {view.unjudged.map((f) => {
          const now = ws.data.findings.find((x) => x.id === f.finding)?.state ?? f.state, state = now === "open" ? "" : STATE_LABEL[now];
          return (
            <li key={f.at} id={spotId(0, f.at)} tabIndex={-1}>
              <Prose text={f.text} />{f.path && <span className="gd-at">{spell(f.path)}{f.line ? `, line ${f.line}` : ""}</span>}
              {f.checks.length > 0 ? <Settle checks={f.checks} what={f.text} />
                : <span className="gd-settle">{state && <span className="ok">{state[0].toUpperCase() + state.slice(1)}</span>}
                  <Link to={ws.link(at({ kind: "finding", fid: f.finding }))}>{state || !me?.is_owner ? "See it in Explore" : "Settle it in Explore"}</Link></span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Listed({ title, children }: { title: string; children: React.ReactNode }) {
  const id = useId();
  return <section aria-labelledby={id} className="gd-others"><h2 id={id} className="gd-h3">{title}</h2>{children}</section>;
}

const SHORT = 120;
/** The start of a comment, on one line. */
const short = (body: string) => { const t = spell(body.replace(/\s+/g, " ").trim()); return t.length > SHORT ? `${t.slice(0, SHORT - 1)}…` : t; };

/** The owner's "Post summary link", one for each Swarm review the changelists have; for a changelist without one, nothing but why its
 * button went, if it was there. */
function Post() {
  const { data } = useWs(), me = useViewer();
  const { cls } = data.detail!, reviews = cls.filter((c, i) => !c.swarm || cls.findIndex((x) => x.swarm?.id === c.swarm!.id) === i);
  if (!me?.is_owner) return null;
  return (
    <div className="gd-post">
      {reviews.map((c) => (
        <PostSummary key={c.cl} reviewId={data.id} cl={c.cl} swarm={c.swarm ?? null} onPosted={() => void data.loadDetail()}>
          <span className="muted">Shows you the headline and what is still open, to post to Swarm review #{c.swarm?.id}.</span>
        </PostSummary>
      ))}
    </div>
  );
}
