import type { ReactNode } from "react";
import AiText from "../components/AiText";
import Fold from "./Fold";
import { spotId } from "./links";
import Prose from "./Prose";
import { Asked, Settle } from "./Settle";
import { spell } from "./text";
import type { AlsoRows, ChapterView } from "./types";

/** What nothing above speaks of, what a person has to settle, and what isn't known (§5.3 items 5 to 7). */
export default function OpenEnds({ ch }: { ch: ChapterView }) {
  return (
    <>
      {ch.also.length > 0 && <Titled ch={ch} id="also" title="Also affected">{ch.also.map((a, i) => <Also key={i} rows={a} n={ch.n} titled={a.label !== ch.also[i - 1]?.label} />)}</Titled>}
      {ch.questions.length > 0 && (
        <section className="gd-ask" aria-labelledby={`gd-settle-${ch.n}`}>
          <h3 id={`gd-settle-${ch.n}`}>To settle</h3>
          <ul className="gd-rows">
            {ch.questions.map((q, i) => (
              <li key={i} id={spotId(ch.n, q.at)} tabIndex={-1}>
                <AiText className="gd-question"><Prose text={q.text} /></AiText>
                {q.about.length > 0 && <p className="muted">About {q.about.map((a, k) => (
                  <span key={k}>{k > 0 && "; "}<code>{spell(a.name)}</code> in {spell(a.path)}</span>))}</p>}
                <Asked ch={ch} q={q} />
              </li>
            ))}
          </ul>
        </section>
      )}
      {ch.to_check.length > 0 && (
        <Titled ch={ch} id="check" title="Worth checking">
          <ul className="gd-rows">{ch.to_check.map((t, i) => <li key={i}><AiText><Prose text={t} /></AiText></li>)}</ul>
        </Titled>
      )}
      {(ch.unknown.length > 0 || ch.untested) && (
        <Titled ch={ch} id="unknown" title="Not known">
          <ul className="gd-rows">
            {ch.unknown.map((u, i) => <li key={i} id={spotId(ch.n, u.at)} tabIndex={-1}><AiText ai={!u.checks.length}><Prose text={u.text} /></AiText><Settle checks={u.checks} what={u.text} /></li>)}
            {ch.untested && <Untested rows={ch.untested} n={ch.n} />}
          </ul>
        </Titled>
      )}
    </>
  );
}

function Titled({ ch, id, title, children }: { ch: ChapterView; id: string; title: string; children: ReactNode }) {
  return <section aria-labelledby={`gd-${id}-${ch.n}`}><h3 id={`gd-${id}-${ch.n}`}>{title}</h3>{children}</section>;
}

/** The open checks of one kind; those past the first few fold, and only where they say the same is that "more like this". `titled`: the kind isn't the one above. */
function Also({ rows: a, n, titled }: { rows: AlsoRows; n: number; titled: boolean }) {
  const list = (rows: AlsoRows["rows"]) => (
    <ul className="gd-rows">
      {rows.map((r) => (
        <li key={r.check} id={spotId(n, r.at)} tabIndex={-1}><Prose text={r.text} />{r.path && <span className="gd-at">{spell(r.path)}{r.line ? `, line ${r.line}` : ""}</span>}
          <Settle checks={[r.check]} what={r.text} /></li>
      ))}
    </ul>
  );
  const rest = a.rows.slice(a.shown);
  return (
    <>
      {titled && <h4>{a.label}</h4>}
      {a.text && (
        <div className="gd-alike" id={spotId(n, a.at)} tabIndex={-1}><Prose text={a.text} /><Settle checks={a.rows.map((r) => r.check)} what={a.text} all /></div>
      )}
      {a.shown > 0 && list(a.rows.slice(0, a.shown))}
      {rest.length > 0 && <Fold summary={!a.shown ? `Show all ${rest.length}` : a.text ? `${rest.length} more like this` : `${rest.length} more places`} has={(s) => rest.some((r) => r.at === s.id)}>{list(rest)}</Fold>}
    </>
  );
}

function Untested({ rows: u, n }: { rows: NonNullable<ChapterView["untested"]>; n: number }) {
  const rest = u.rows.slice(u.shown);
  return (
    <li id={spotId(n, u.at)} tabIndex={-1}>
      <Prose text={u.text} />
      {rest.length > 0 && <Fold summary={`The other ${rest.length}`}><p><Prose text={rest.map((r) => r.text).join(", ")} /></p></Fold>}
      <Settle checks={u.rows.map((r) => r.check)} what={u.text} />
    </li>
  );
}
