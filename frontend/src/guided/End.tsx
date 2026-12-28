import { Fragment, useId, useMemo } from "react";
import { Link } from "react-router-dom";
import type { Comment } from "../api";
import AiText from "../components/AiText";
import { PostSummary } from "../components/SwarmPanel";
import { useViewer } from "../viewer";
import { at } from "../workspace/address";
import { STATE_LABEL } from "../workspace/findings";
import { useWs } from "../workspace/context";
import { aboutHere, askOf, placeOf } from "./anchors";
import { countLeft, doneOf, type Left, leftOpen, type Marks } from "./end";
import Fold from "./Fold";
import { VERDICT } from "./Connected";
import { spotId, useBatchLink } from "./links";
import { Settle, Waiting } from "./Settle";
import Prose from "./Prose";
import { Threads, Under, useAsk, useTalk, useUnplaced } from "./talk";
import { count, spell } from "./text";
import type { ChapterView, OpenRow, ReadView } from "./types";

/** The end of the page (§5.3): what is still open, a list to work through, each a link to it, the owner's way to tell Swarm, and the comments
 * and drafts whose place this read doesn't have. */
export default function End({ view }: { view: ReadView }) {
  const { data } = useWs(), { index } = useTalk(), to = useBatchLink(), id = useId();
  const { comments, commentsLoaded, marks, ticks } = data;
  const left = useMemo(() => (marks && commentsLoaded ? leftOpen(view, marks, comments, index) : null), [view, marks, comments, commentsLoaded, index]);
  const others = useMemo(() => comments.filter((c) => c.parent_id === null && !placeOf(c, view, index)), [comments, view, index]);
  const drafts = useUnplaced(), n = left ? countLeft(left) : 0, all = view.chapters.length;
  const read = all > 0 && view.chapters.every((c) => ticks?.batches?.includes(c.key));
  const listed = ([kind, title]: readonly [string, string]) => {
    const rows = left!.rows.filter((r) => r.row.kind === kind);
    return rows.length > 0 && <Fragment key={kind}><h3>{title}</h3><ul className="gd-rows">{rows.map((r) => <Entry key={`${r.row.n}${r.row.at}`} view={view} left={r} marks={marks!} />)}</ul></Fragment>;
  };
  const less = left ? LESS.map(([kind, , one, many]) => [left.rows.filter((r) => r.row.kind === kind).length, one, many] as const).filter(([k]) => k) : [];
  const small = less.reduce((sum, [k]) => sum + k, 0);
  return (
    <div className="gd-end">
      <Unjudged view={view} />
      {left && !n && <p tabIndex={-1}>Nothing is left open.</p>}
      {n > 0 && (
        <section aria-labelledby={id}>
          {read && <p tabIndex={-1}>You've read {all === 1 ? "the batch" : all === 2 ? "both batches" : `all ${all} batches`}. {count(n, "thing")} {n === 1 ? "is" : "are"} still open.</p>}
          <h2 id={id} tabIndex={-1}>Still open: {count(n, "thing")}</h2>
          {KINDS.map(listed)}
          {left!.comments.length > 0 && (
            <><h3>Comments awaiting an answer</h3><ul className="gd-rows">{left!.comments.map(({ root: c, n: b }) => (
              <li key={c.id}><Link to={to(b, `comment-${c.id}`)}>{c.author}: {short(c.body)}</Link><In n={b} /></li>))}</ul></>
          )}
          {small > 0 && (
            <Fold summary={`${small < n ? `${small} more` : count(small, "check")}: ${less.map(([k, one, many]) => `${k} ${k === 1 ? one : many}`).join(", ")}`}>{LESS.map(([kind, title]) => listed([kind, title]))}</Fold>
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

const KINDS = [["place", "Side effects and unclear places"], ["unjudged", "Not judged"], ["question", "Questions"]] as const;
/** The smaller checks, which stand in one fold. */
const LESS = [["also", "Also affected", "also affected", "also affected"], ["other", "Other checks", "other check", "other checks"]] as const;
const Said = ({ row: r }: { row: OpenRow }) => <>{r.verdict && <b className={r.verdict}>{VERDICT[r.verdict]}. </b>}{r.asks && `${r.asks} `}<Prose text={r.text} /></>;
const In = ({ n }: { n: number | null }) => (n !== null && n > 0 ? <> <span className="muted gd-in">Batch {n}</span></> : null);

/** One open thing: a link to it, the batch it is in, and where it is for the author to answer, a way to ask. */
function Entry({ view, left: { row: r, asked }, marks }: { view: ReadView; left: Left["rows"][number]; marks: Marks }) {
  const to = useBatchLink(), done = doneOf(r, marks), ch = view.chapters.find((c) => c.n === r.n), of = ch ? askOf(ch, r.at) : null;
  return (
    <li>
      <AiText ai={!!r.verdict || r.kind === "question"}>
        {r.n >= 0 ? <Link to={to(r.n || null, r.at)}><Said row={r} /></Link> : <Said row={r} />}
        {r.kind === "also" && done > 0 && <span className="muted"> ({done} of {r.checks.length} checked)</span>}<In n={r.n} />
      </AiText>
      {of && <AskHere ch={ch!} of={of} asked={asked} />}
    </li>
  );
}

/** Asks the author from here, in a box under the button; what was asked stands in the batch. */
function AskHere({ ch, of, asked }: { ch: ChapterView; of: NonNullable<ReturnType<typeof askOf>>; asked: Comment[] }) {
  const to = useBatchLink(), asks = useAsk(ch, of.text, of.row);
  return (
    <>
      <div className="gd-asks">
        <button type="button" onClick={() => asks.ask(of.start)}>Ask the author</button>
        <Waiting asked={asked} />
        {asked.map((c, i) => <Link key={c.id} to={to(ch.n, `comment-${c.id}`)}>{asked.length > 1 ? `See comment ${i + 1}` : "See the comment"}</Link>)}
      </div>
      <Under roots={[]} of={asks} />
    </>
  );
}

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
          const state = f.state === "open" ? "" : STATE_LABEL[f.state];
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
export function Post() {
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
