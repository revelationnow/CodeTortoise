import { useState } from "react";
import { Link } from "react-router-dom";
import type { Comment } from "../api";
import { ago } from "../lib/reviewFilter";
import { placeOpen } from "../reading/causes";
import { useWs } from "../workspace/context";
import useMarks from "../workspace/useMarks";
import { cut, shownLine } from "./anchors";
import { askedOn, questionOpen } from "./end";
import { useBatchLink } from "./links";
import { SaidOn, useAsk, useTalk } from "./talk";
import { spell } from "./text";
import type { ChapterView, QuestionRow } from "./types";

/** Settles checks with the mark everyone shares, which Explore shows too (§5.4). `what`: the words they stand under, for a button's
 * name. Nothing without checks, or until the marks are in. */
export function Settle({ checks, what }: { checks: string[]; what: string }) {
  const { marks } = useWs().data, { error, fine, reopen } = useMarks();
  if (!checks.length || !marks) return null;
  const left = checks.filter((k) => placeOpen(k, marks)), changed = left.map((k) => marks[k]).find(Boolean), done = marks[checks[0]];
  const settled = !left.length;
  return (
    <span className="gd-settle">
      <span role="status" className={settled ? "ok" : "muted"}>
        {settled ? `Looks right · ${done.user} · ${ago(done.at, Date.now())}` : changed && `Changed since marked by ${changed.user}`}
      </span>
      <button type="button" className={settled ? "link" : ""} aria-label={`${settled ? "Reopen" : "Looks right"}: ${spell(what)}`}
              onClick={() => (settled ? reopen(checks) : fine(left))}>{settled ? "Reopen" : "Looks right"}</button>
      {error && <span className="error" role="alert">{error}</span>}
    </span>
  );
}

/** A question's buttons, and what came of them: "Looks right" where it rests on checks, and the two ways to talk about it. */
export function Asked({ ch, q }: { ch: ChapterView; q: QuestionRow }) {
  const { data } = useWs(), ask = useAsk(), { view, index } = useTalk(), to = useBatchLink();
  const open = !data.marks || questionOpen(ch, q, data.marks, data.comments);
  const at = askedOn(ch, q, data.comments).filter((c) => c.anchor_kind === "line")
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
            <button type="button" onClick={() => ask(ch, q.text, q.text, q.cites)}>Ask the author</button>
            <button type="button" onClick={() => ask(ch, q.text, `${q.text}\n\nProblem: `, q.cites)}>Raise a problem</button>
          </>
        )}
        {at.map(({ c, n, where }) => <Link key={c.id} to={to(n, `comment-${c.id}`)}>{c.author} commented at {where}</Link>)}
      </div>
      <SaidOn ch={ch} text={q.text} />
    </>
  );
}

/** Asks the author something the page would ask them; `start`: what the box begins with. */
export function AskAuthor({ ch, text, start = text }: { ch: ChapterView; text: string; start?: string }) {
  const ask = useAsk();
  return (
    <>
      <div className="gd-asks"><button type="button" onClick={() => ask(ch, text, start)}>Ask the author</button></div>
      <SaidOn ch={ch} text={text} />
    </>
  );
}

/** What a resolved thread that came of a question offers, while the question is open: nothing is pressed for the reader. */
export function Offer({ root }: { root: Comment }) {
  const { view } = useTalk(), { marks } = useWs().data, text = root.anchor.question;
  const q = typeof text === "string" ? view.chapters.flatMap((c) => c.questions).find((x) => cut(x.text) === text) : undefined;
  const open = !!q && !!marks && q.checks.some((k) => placeOpen(k, marks)), [offered] = useState(open);
  if (!q || (!open && !offered)) return null;
  return <p className="gd-asks">Is the question settled? <Settle checks={q.checks} what={q.text} /></p>;
}
