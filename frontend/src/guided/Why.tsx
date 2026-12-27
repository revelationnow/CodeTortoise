import { Fragment } from "react";
import AiText from "../components/AiText";
import Code from "./Code";
import Fold from "./Fold";
import Prose from "./Prose";
import { cut, noReason, WHY } from "./anchors";
import { BatchLinks, spotId } from "./links";
import { AskAuthor } from "./Settle";
import { count, spell } from "./text";
import type { ChapterView, DisputeRow, ReasonRow } from "./types";

/** What a chapter without any reason says of that: what isn't given and what the author would be asked; only a model's question has the edge. */
export function NoReason({ ch }: { ch: ChapterView }) {
  const { disputes, open, asked_more } = ch.why, [first, ...rest] = open.flatMap((g) => g.asked), above = askedIn(ch);
  const told = noReason(ch);
  return (
    <>
      {(told || first || above.length > 0) && (
        <div className="gd-noreason">
          {(told || first) && <p>{told && `${spell(told)} `}{first && "Worth asking the author:"}{first && !first.ai && <> <Prose text={first.text} /></>}</p>}
          {first?.ai && <AiText><Prose text={first.text} /></AiText>}
          <AskedIn ns={above} />
          {(first || !above.length) && <AskAuthor ch={ch} text={first?.text ?? told} start={first?.text ?? ""} />}
        </div>
      )}
      {(rest.length > 0 || asked_more > 0) && (
        <Fold summary={`${count(rest.length + asked_more, "more question")} for the author`} has={(s) => !!s.text && rest.some((q) => cut(q.text) === s.text)}>
          <ul className="gd-rows">{rest.map((q, i) => <li key={i}><AiText ai={q.ai}><Prose text={q.text} /></AiText><AskAuthor ch={ch} text={q.text} /></li>)}
            {asked_more > 0 && <li>{rest.length > 0 && "And "}{count(asked_more, "question")} like {rest.length > 0 ? "these" : "this"}.</li>}</ul>
        </Fold>
      )}
      {disputes.map((d, i) => <Dispute key={i} ch={ch} dispute={d} heading="h3" />)}
    </>
  );
}

const askedIn = (ch: ChapterView) => [...new Set(ch.why.open.flatMap((g) => g.asked_in))].sort((a, b) => a - b);
/** Where the author is asked what this chapter would ask them too. */
const AskedIn = ({ ns }: { ns: number[] }) => (ns.length ? <p className="muted">Asked in <BatchLinks ns={ns} /></p> : null);

/** Why the change exists (§5.6): a person's words, what the descriptions leave open, then what was read from the code. */
export default function Why({ ch }: { ch: ChapterView }) {
  const { reasons, disputes, open, asked_more } = ch.why;
  const people = reasons.filter((r) => r.source === "description"), code = reasons.filter((r) => r.source === "code");
  return (
    <section className="gd-why" aria-labelledby={`gd-why-${ch.n}`}>
      <h3 id={`gd-why-${ch.n}`}>{WHY}</h3>
      <Reasons rows={people} />
      {open.map((g, i) => (
        <Fragment key={i}>
          {g.text && <p>{spell(g.text)}</p>}
          {g.asked.map((q, k) => (
            <Fragment key={k}>
              <AiText ai={q.ai}><span className="muted">Worth asking the author:</span> <Prose text={q.text} /></AiText>
              <AskAuthor ch={ch} text={q.text} />
            </Fragment>
          ))}
          <AskedIn ns={g.asked_in} />
        </Fragment>
      ))}
      {asked_more > 0 && <p className="muted">And {count(asked_more, "more question")} like this.</p>}
      {code.length > 0 && <><h4>Inferred from the code</h4><Reasons rows={code} /></>}
      {!open.some((g) => g.asked.length || g.asked_in.length) && <AskAuthor ch={ch} text={WHY} start="" />}
      {disputes.map((d, i) => <Dispute key={i} ch={ch} dispute={d} />)}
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
function Dispute({ ch, dispute: d, heading: H = "h4" }: { ch: ChapterView; dispute: DisputeRow; heading?: "h3" | "h4" }) {
  return (
    <div className="gd-ask" id={spotId(ch.n, d.at)} tabIndex={-1}>
      <H>Is the message still right?</H>
      <p>The change's message says <q className="gd-q">{spell(d.quote)}</q>.</p>
      <AiText><Prose text={d.text} /></AiText>
      {d.code.map((c, i) => (
        <div key={i} className="gd-snip">
          <header><h4>{spell(c.path)}</h4><span>line {c.line}{c.side === "before" ? ", before the change" : ""}</span></header>
          <Code path={c.path} rows={c.rows} side={c.side} label={`Code of ${c.path}`} />
        </div>
      ))}
      <AskAuthor ch={ch} text={d.text} />
    </div>
  );
}
