import { useState } from "react";
import { Link } from "react-router-dom";
import type { Comment } from "../api";
import { ago } from "../lib/reviewFilter";
import { useViewer } from "../viewer";
import { placeOpen } from "../reading/causes";
import { useWs } from "../workspace/context";
import useMarks from "../workspace/useMarks";
import { asksAt, cut, findRow, rowKey, shownLine } from "./anchors";
import { askedOn, questionOpen } from "./end";
import { spotId, useBatchLink } from "./links";
import { SaidOn, useAsk, useTalk } from "./talk";
import { spell } from "./text";
import type { ChapterView, PlaceRow, QuestionRow } from "./types";

/** Settles checks with the mark everyone shares, which Explore shows too (§5.4). `what`: the words they stand under, for a button's
 * name; `all`: they are of several rows, each with a button of its own, so this one says how many it settles. Nothing without checks,
 * or until the marks are in. */
export function Settle({ checks, what, all = false }: { checks: string[]; what: string; all?: boolean }) {
  const { marks } = useWs().data, { error, fine, reopen } = useMarks(), me = useViewer()?.user;
  if (!checks.length || !marks) return null;
  const left = checks.filter((k) => placeOpen(k, marks)), changed = left.map((k) => marks[k]).find(Boolean);
  const settled = !left.length, done = checks.filter((k) => !left.includes(k)).map((k) => marks[k]);
  const who = [...new Set(done.map((m) => m.user))], last = done.map((m) => m.at).sort().at(-1), others = who.filter((u) => u !== me);
  const many = !all ? "" : done.length ? ` (the other ${left.length})` : ` (all ${checks.length})`;
  const press = !settled ? `Looks right${many}` : others.length ? `Reopen, also for ${others.join(", ")}` : "Reopen";
  const partly = done.length ? `${done.length} of ${checks.length} checked` : "";
  return (
    <span className="gd-settle">
      <span role="status" className={settled ? "ok" : "muted"}>
        {settled ? `Looks right · ${who.join(", ")} · ${ago(last!, Date.now())}`
          : [partly, changed && `Changed since marked by ${changed.user}`].filter(Boolean).join(" · ")}
      </span>
      <button type="button" className={settled ? "link" : ""} aria-label={`${press}: ${spell(what)}`}
              onClick={() => (settled ? reopen(checks) : fine(left))}>{press}</button>
      {error && <span className="error" role="alert">{error}</span>}
    </span>
  );
}

/** That a comment here asks something nobody has settled yet. */
const Waiting = ({ asked }: { asked: Comment[] }) => (asked.some((c) => !c.resolved) ? <span className="muted">Asked, waiting for an answer</span> : null);

/** What people do about a place: "Looks right", and where the change does harm there, or may, also ask the author at its marked line. */
export function AtPlace({ ch, place: p }: { ch: ChapterView; place: PlaceRow }) {
  const { data } = useWs(), { view, index } = useTalk(), ask = useAsk();
  if (!asksAt(p)) return <Settle checks={p.checks} what={p.text} />;
  const open = !data.marks || !p.checks.length || p.checks.some((k) => placeOpen(k, data.marks!)), keys = new Set(p.rows.map((r) => rowKey(p.path, r)));
  const asked = askedOn(ch, p.text, data.comments).filter((c) => c.anchor_kind !== "line" || keys.has(shownLine(c.anchor, view.files, index) ?? ""));
  const row = p.rows.find((r) => r.marks.length) ?? p.rows.find((r) => r.new !== null && r.new === p.line) ?? p.rows[0];
  return (
    <>
      <div className="gd-asks">
        <Settle checks={p.checks} what={p.text} />
        {open && <button type="button" onClick={() => ask(ch, p.text, `${p.text} Is that meant?`.trim(), row ? { path: p.path, row } : null, spotId(ch.n, p.at))}>Ask the author</button>}
        {open && <Waiting asked={asked} />}
      </div>
      <SaidOn ch={ch} text={p.text} />
    </>
  );
}

/** A question's buttons, and what came of them: "Looks right" where it rests on checks, and the two ways to talk about it. */
export function Asked({ ch, q }: { ch: ChapterView; q: QuestionRow }) {
  const { data } = useWs(), ask = useAsk(), { view, index } = useTalk(), to = useBatchLink();
  const open = !data.marks || questionOpen(ch, q, data.marks, data.comments);
  const asked = askedOn(ch, q.text, data.comments), cited = findRow(ch, q.cites);
  const at = asked.filter((c) => c.anchor_kind === "line")
    .flatMap((c) => {                                       // where the link leads, by the number the line has on this page
      const key = shownLine(c.anchor, view.files, index);
      if (key === null) return [];
      const [path, , no] = key.split("|");
      return [{ c, n: index.get(key)!.n, where: `${spell(path.split("/").at(-1)!)}:${no}` }];
    });
  return (
    <>
      <div className="gd-asks">
        <Settle checks={q.checks} what={q.text} />
        {open && (
          <>
            <button type="button" onClick={() => ask(ch, q.text, q.text, cited)}>Ask the author</button>
            <button type="button" onClick={() => ask(ch, q.text, `${q.text}\n\nProblem: `, cited)}>Raise a problem</button>
          </>
        )}
        {open && <Waiting asked={asked} />}
        {at.map(({ c, n, where }) => <Link key={c.id} to={to(n, `comment-${c.id}`)}>{c.author} commented at {where}</Link>)}
      </div>
      <SaidOn ch={ch} text={q.text} />
    </>
  );
}

/** Asks the author something the page would ask them; `start`: what the box begins with. */
export function AskAuthor({ ch, text, start = text }: { ch: ChapterView; text: string; start?: string }) {
  const ask = useAsk(), { comments } = useWs().data;
  return (
    <>
      <div className="gd-asks"><button type="button" onClick={() => ask(ch, text, start)}>Ask the author</button><Waiting asked={askedOn(ch, text, comments)} /></div>
      <SaidOn ch={ch} text={text} />
    </>
  );
}

/** What a resolved thread that came of a question offers, while the question is open: nothing is pressed for the reader. */
export function Offer({ root }: { root: Comment }) {
  const { view } = useTalk(), { marks } = useWs().data, text = root.anchor.question;
  const q = typeof text === "string" ? view.chapters.filter((c) => (root.anchor.batch ?? c.key) === c.key).flatMap((c) => c.questions)
    .find((x) => cut(x.text) === text) : undefined;
  const open = !!q && !!marks && q.checks.some((k) => placeOpen(k, marks)), [offered] = useState(open);
  if (!q || (!open && !offered)) return null;
  return <p className="gd-asks">Is the question settled? <Settle checks={q.checks} what={q.text} /></p>;
}
