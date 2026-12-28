import { useState } from "react";
import type { Comment } from "../api";
import { ago } from "../lib/reviewFilter";
import { useViewer } from "../viewer";
import { placeOpen } from "../reading/causes";
import { useWs } from "../workspace/context";
import useMarks from "../workspace/useMarks";
import { asksAt, cut, findRow, rowOf } from "./anchors";
import { askedAt, askedOn, questionOpen } from "./end";
import { Under, useAsk, useRead, useTalk } from "./talk";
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
export const Waiting = ({ asked }: { asked: Comment[] }) => (asked.some((c) => !c.resolved) ? <span className="muted">Asked, waiting for an answer</span> : null);

/** What people do about a place: "Looks right", and where the change does harm there, or may, also ask the author at its marked line. */
export function AtPlace({ ch, place: p }: { ch: ChapterView; place: PlaceRow }) {
  return asksAt(p) ? <AskAt ch={ch} place={p} /> : <Settle checks={p.checks} what={p.text} />;
}

function AskAt({ ch, place: p }: { ch: ChapterView; place: PlaceRow }) {
  const { data } = useWs(), view = useRead(), { index } = useTalk(), asks = useAsk(ch, p.text, rowOf(p));
  const open = !data.marks || !p.checks.length || p.checks.some((k) => placeOpen(k, data.marks!)), asked = askedAt(ch, p, data.comments, view, index);
  return (
    <>
      <div className="gd-asks">
        <Settle checks={p.checks} what={p.text} />
        {open && <button type="button" onClick={() => asks.ask(`${p.text} Is that meant?`.trim())}>Ask the author</button>}
        {open && <Waiting asked={asked} />}
      </div>
      <Under roots={asked} of={asks} />
    </>
  );
}

/** A question's buttons, and what came of them: "Looks right" where it rests on checks, and the two ways to talk about it. */
export function Asked({ ch, q }: { ch: ChapterView; q: QuestionRow }) {
  const { data } = useWs(), asks = useAsk(ch, q.text, findRow(ch, q.cites)), asked = askedOn(ch, q.text, data.comments);
  const open = !data.marks || questionOpen(ch, q, data.marks, data.comments);
  return (
    <>
      <div className="gd-asks">
        <Settle checks={q.checks} what={q.text} />
        {open && (
          <>
            <button type="button" onClick={() => asks.ask(q.text)}>Ask the author</button>
            <button type="button" onClick={() => asks.ask(`${q.text}\n\nProblem: `)}>Raise a problem</button>
          </>
        )}
        {open && <Waiting asked={asked} />}
      </div>
      <Under roots={asked} of={asks} />
    </>
  );
}

/** Asks the author something the page would ask them; `start`: what the box begins with. */
export function AskAuthor({ ch, text, start = text }: { ch: ChapterView; text: string; start?: string }) {
  const asks = useAsk(ch, text), asked = askedOn(ch, text, useWs().data.comments);
  return (
    <>
      <div className="gd-asks"><button type="button" onClick={() => asks.ask(start)}>Ask the author</button><Waiting asked={asked} /></div>
      <Under roots={asked} of={asks} />
    </>
  );
}

/** What a resolved thread that came of a question offers, while the question is open: nothing is pressed for the reader. */
export function Offer({ root }: { root: Comment }) {
  const view = useRead(), { marks } = useWs().data, text = root.anchor.question;
  const q = typeof text === "string" ? view.chapters.filter((c) => (root.anchor.batch ?? c.key) === c.key).flatMap((c) => c.questions)
    .find((x) => cut(x.text) === text) : undefined;
  const open = !!q && !!marks && q.checks.some((k) => placeOpen(k, marks)), [offered] = useState(open);
  if (!q || (!open && !offered)) return null;
  return <p className="gd-asks">Is the question settled? <Settle checks={q.checks} what={q.text} /></p>;
}
