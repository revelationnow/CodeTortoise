import { Fragment } from "react";
import { Link } from "react-router-dom";
import AiText, { AiName } from "../components/AiText";
import { useWs } from "../workspace/context";
import { BatchLinks, useBatchLink } from "./links";
import { LOST } from "./Connected";
import Prose from "./Prose";
import { clName, count, firstLines, reachParts, spell } from "./text";
import type { BatchRow, Passes, ReadView, Risk } from "./types";

/** Files named for a batch in the list; its chapter has them all. */
const FILES = 4;

/** What the whole change does, its batches, and the parts of the code they land in (§5.1). */
export default function Opening({ view: v }: { view: ReadView }) {
  return (
    <>
      <h1 tabIndex={-1}><AiName><Prose text={v.headline} /></AiName></h1>
      {v.whole && <AiText><Prose text={v.whole} /></AiText>}
      {v.whole_cut && <p className="muted">{LOST}</p>}
      <section aria-labelledby="gd-batches">
        <h2 id="gd-batches" className="gd-h3" tabIndex={-1}>{v.count}</h2>
        {v.why && <p className="muted">{v.why}</p>}
        <p className="muted">Click any line of code to comment on it.</p>
        <ol className="gd-batches">{v.batches.map((b) => <Batch key={b.n} batch={b} />)}</ol>
      </section>
      {v.systems.length > 0 && <Systems view={v} />}
    </>
  );
}

function Batch({ batch: b }: { batch: BatchRow }) {
  const to = useBatchLink(), read = useWs().data.ticks?.batches?.includes(b.key), [reaches, rest] = reachParts(b.reach), more = b.files.length - FILES;
  return (
    <li>
      <span className="n" aria-hidden>{b.n}</span>
      <div>
        <Link className="title" to={to(b.n)}><span className="vh">Batch {b.n}: </span><AiName ai={b.ai}><Prose text={b.title} /></AiName></Link>
        {read && <span className="ok gd-read"> Read</span>}
        {b.risk && <Danger n={b.n} risk={b.risk} />}
        {b.disputed && <p className="risk"><Link to={to(b.n, b.disputed)}>Is the message still right?</Link></p>}
        {b.changelists.map((c) => {
          const { text } = firstLines(c.author_text);
          return <p key={c.cl} className="said">{clName(c)}{text && <> “{text}”</>}</p>;
        })}
        {b.why && <p className={b.why.startsWith("Why") ? "why" : "said"}><Prose text={b.why} /></p>}
      </div>
      <div className="files">{b.files.slice(0, FILES).map((f) => <code key={f}>{spell(f)}</code>)}{more > 0 && <span>and {count(more, "more file")}</span>}</div>
      <div className="reach">{reaches && <b>{spell(reaches)}</b>}{spell(rest)}</div>
    </li>
  );
}

/** What is most worth knowing of a batch, and the way to it. */
function Danger({ n, risk: r }: { n: number; risk: Risk }) {
  const to = useBatchLink();
  if (r.kind === "question") return <p className="risk"><Link to={to(n, r.at)}>{r.text}</Link></p>;
  return (
    <AiText className="risk">
      <Link to={to(n, r.at)}><b className="side_effect">Side effect.</b> <Prose text={r.text} /></Link>{r.more > 0 && ` and ${r.more} more`}
    </AiText>
  );
}

/** The parts of the code in their order, with what passes between neighbours between them, and any other passes below. */
function Systems({ view: v }: { view: ReadView }) {
  const between = v.systems.slice(1).map((s, i) => v.passes.filter((p) => same(p, v.systems[i].name, s.name)));
  const rest = v.passes.filter((p) => !between.some((b) => b.includes(p)));
  return (
    <section aria-labelledby="gd-systems">
      <h2 id="gd-systems" className="gd-h3">How this code works, and where the batches land</h2>
      <AiText as="div" className="gd-picture">
        <div className={`gd-systems${v.systems.length > 4 ? " tall" : ""}`}>
          {v.systems.map((s, i) => (
            <Fragment key={s.name}>
              {i > 0 && (
                <div className="pass">{between[i - 1].map((p, k) => {
                  const on = p.src === v.systems[i - 1].name;
                  return <p key={k}><i aria-hidden className={on ? "" : "back"}>→</i><span className="vh">{spell(p.src)} to {spell(p.dst)}: </span><Prose text={p.text} /></p>;
                })}</div>
              )}
              <div className={`box${s.batches.length ? " on" : ""}`}>
                <strong>{spell(s.name)}</strong><span><Prose text={s.does} /></span>
                {s.batches.length > 0 && <span className="lands"><BatchLinks ns={s.batches} capital /></span>}
              </div>
            </Fragment>
          ))}
        </div>
        {rest.length > 0 && <ul className="gd-passes">{rest.map((p, i) => <li key={i}><b>{spell(p.src)}</b> → <b>{spell(p.dst)}</b>: <Prose text={p.text} /></li>)}</ul>}
      </AiText>
    </section>
  );
}
const same = (p: Passes, a: string, b: string) => (p.src === a && p.dst === b) || (p.src === b && p.dst === a);
