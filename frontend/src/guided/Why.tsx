import { Fragment } from "react";
import AiText from "../components/AiText";
import Code from "./Code";
import Prose from "./Prose";
import { count, spell } from "./text";
import type { ChapterView, DisputeRow, ReasonRow } from "./types";

/** Why the change exists (§5.6): a person's words, what the descriptions leave open, then what was read from the code. */
export default function Why({ ch }: { ch: ChapterView }) {
  const { reasons, disputes, open, asked_more } = ch.why;
  const people = reasons.filter((r) => r.source === "description"), code = reasons.filter((r) => r.source === "code");
  if (!reasons.length && !disputes.length && !open.length && !asked_more) return null;
  return (
    <section className="gd-why" aria-labelledby={`gd-why-${ch.n}`}>
      <h3 id={`gd-why-${ch.n}`}>Why this change exists</h3>
      <Reasons rows={people} />
      {open.map((g, i) => (
        <Fragment key={i}>
          {g.text && <p>{spell(g.text)}</p>}
          {g.asked.map((q, k) => <AiText key={k} ai={q.ai}><span className="muted">Worth asking the author:</span> <Prose text={q.text} /></AiText>)}
        </Fragment>
      ))}
      {asked_more > 0 && <p className="muted">And {count(asked_more, "more question")} like this.</p>}
      {code.length > 0 && <><h4>Inferred from the code</h4><Reasons rows={code} /></>}
      {disputes.map((d, i) => <Dispute key={i} dispute={d} />)}
    </section>
  );
}

function Reasons({ rows }: { rows: ReasonRow[] }) {
  const kinds = [...new Set(rows.map((r) => r.told))];
  if (!rows.length) return null;
  return (
    <dl className="gd-reasons">
      {kinds.map((told) => (
        <div key={told}>
          <dt>{told}</dt>
          {rows.filter((r) => r.told === told).map((r, i) => (
            <dd key={i}>
              {r.text && <AiText><Prose text={r.text} /></AiText>}
              <blockquote>“{spell(r.quote)}” <cite>CL {r.cl}{r.source === "description" ? "'s description" : ", changed lines"}</cite></blockquote>
            </dd>
          ))}
        </div>
      ))}
    </dl>
  );
}

/** What the author says and the code contradicts: asked of the author, not judged. */
function Dispute({ dispute: d }: { dispute: DisputeRow }) {
  return (
    <div className="gd-ask">
      <h4>Is the message still right?</h4>
      <p>The change's message says <q className="gd-q">{spell(d.quote)}</q>.</p>
      <AiText><Prose text={d.text} /></AiText>
      {d.code.map((c, i) => (
        <div key={i} className="gd-snip">
          <header><h4>{spell(c.path)}</h4><span>line {c.line}{c.side === "before" ? ", before the change" : ""}</span></header>
          <Code rows={c.rows} side={c.side} label={`Code of ${c.path}`} />
        </div>
      ))}
    </div>
  );
}
