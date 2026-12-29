import { type ReactNode, useContext, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import AiText from "../components/AiText";
import Prose from "../guided/Prose";
import { count, plain, spell } from "../guided/text";
import { DidContext } from "../guided/useGuided";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { LineLink } from "./Lines";
import type { At } from "./moment";
import { openPlaces, placesOf } from "./points";
import type { More, Slide } from "./types";
import { useOnce } from "./useOnce";

interface Row { keys: string[]; text: string; path: string; line: number | null; ai?: boolean; finding?: string; settled?: boolean }

/** What no point of a batch holds, so that nothing is hidden by not being mentioned: the open checks in groups, each settled with one press, what a
 * model said and nobody confirmed, what was never judged and what isn't known. "Looks fine" is the mark that Explore shows. */
export default function MorePlaces({ slide: s, more: m, title, onLine }: { slide: Slide; more: More; title: string; onLine: (at: At) => void }) {
  const { loadMarks } = useWs().data, all = placesOf(m).length, open = openPlaces(m);
  useEffect(() => { void loadMarks().catch(() => { /* it is not told whose they are */ }); }, [loadMarks]);
  return (
    <section className="sl-card" aria-label={title}>
      <header><b>{title}</b></header>
      <div className="sl-cardin" tabIndex={0} role="group" aria-label="The places">
        {m.rows.map((g, i) => <Group key={i} slide={s} more={m} label={g.label} says={g.text} shown={g.shown} onLine={onLine}
          rows={g.rows.map((r) => ({ keys: [r.check], text: r.text, path: r.path, line: r.line }))} />)}
        {m.unjudged.length > 0 && <Group slide={s} more={m} label="Not judged by the AI" onLine={onLine}
          rows={m.unjudged.map((u) => ({ keys: u.checks, text: u.text, path: u.path, line: u.line, finding: u.finding, settled: u.state !== "open" }))} />}
        {m.effects.length > 0 && <Group slide={s} more={m} label="Suggested by AI, confirmed by nobody" onLine={onLine}
          rows={m.effects.map((e) => ({ keys: [e.key], text: e.text, path: e.path, line: e.line, ai: true }))} />}
        {m.unknown.length > 0 && <Group slide={s} more={m} label="Not known" onLine={onLine} rows={m.unknown.map((u) => ({ keys: u.checks, text: u.text, path: "", line: null }))} />}
        {(m.left_out.length > 0 || m.look.length > 0) && (
          <Plain title="The AI wasn’t shown all of it">
            {m.left_out.map((t, i) => <li key={i}><Prose text={t} /></li>)}{m.look.map((t, i) => <li key={`l${i}`}>Look at: <Prose text={t} /></li>)}
          </Plain>)}
        {m.taken_out.length > 0 && (
          <details className="sl-out"><summary>{count(m.taken_out.length, "sentence")} of the AI taken out by its second look</summary>
            <p className="muted">Nobody confirmed these, nor why they went.</p>
            <ul>{m.taken_out.map((t, i) => <AiText as="li" key={i}><Prose text={t.text} />{t.why && <small>Taken out because: <Prose text={t.why} /></small>}</AiText>)}</ul>
          </details>)}
      </div>
      <footer><div className="sl-acts"><span className="muted">{!all ? "Only to know" : open ? `${all - open} of ${all} looked over` : "All looked over"}</span></div></footer>
    </section>
  );
}

function Plain({ title, children }: { title: string; children: ReactNode }) {
  return <section className="sl-group"><h3>{title}</h3><ul>{children}</ul></section>;
}

/** Places of one kind. `says`: what they all say, in one line; `shown`: how many are seen before the rest is asked for. */
function Group({ slide: s, more: m, label, says = "", shown = Infinity, rows, onLine }: { slide: Slide; more: More; label: string; says?: string; shown?: number; rows: Row[]; onLine: (at: At) => void }) {
  const ws = useWs(), { data } = ws, did = useContext(DidContext), { busy, refused, run } = useOnce(), [all, setAll] = useState(false), on = new Set(m.marked);
  const fine = (r: Row) => !!r.settled || (r.keys.length > 0 && r.keys.every((k) => on.has(k)));
  const left = rows.filter((r) => r.keys.length && !fine(r)), seen = all ? rows : rows.slice(0, shown);
  const mark = (keys: string[], fine: boolean) => void run(() => (fine ? api.markChecks(data.id, keys) : api.unmarkChecks(data.id, keys)).then(() => { did.checks(keys, fine); void data.refreshMarks(); }), "It could not be saved.");
  const inCode = (r: Row) => s.files.some((f) => f.path === r.path) || s.reached.some((x) => x.path === r.path && x.rows.some((l) => l.new === r.line));
  return (
    <section className="sl-group">
      <h3>{label}{rows.length > 1 && ` (${rows.length})`}
        {left.length > 1 && <button type="button" className="sl-btn" disabled={busy} aria-label={`All look fine: ${label}`} onClick={() => mark(left.flatMap((r) => r.keys), true)}>All look fine</button>}</h3>
      {says && <p><Prose text={says} /></p>}
      <ul>
        {seen.map((r, i) => {
          const ok = fine(r), who = r.keys.length ? data.marks?.[r.keys[0]]?.user : undefined, what = plain(r.text);
          return (
            <li key={i} className={ok ? "done" : undefined}>
              <div>{r.ai ? <AiText as="span"><Prose text={r.text} /></AiText> : <Prose text={r.text} />}{" "}
                {r.path && (r.line !== null && inCode(r) ? <LineLink at={{ path: r.path, side: "after", line: r.line }} onLine={onLine} />
                  : <Link to={ws.link(place({ kind: "whole" }, { open: { file: r.path, line: r.line } }))} title={`${r.path}, in Explore`}>{spell(r.path.split("/").at(-1)!)}{r.line !== null && `:${r.line}`}</Link>)}</div>
              {ok ? <span className="sl-fine"><small className="ok">{r.settled ? "Settled in Explore" : `Looks fine${who ? ` to ${who}` : ""}`}</small>
                  {!r.settled && <button type="button" className="link" disabled={busy} aria-label={`Reopen: ${what}`} onClick={() => mark(r.keys, false)}>Reopen</button>}</span>
                : r.keys.length ? <button type="button" className="sl-btn" disabled={busy} aria-label={`Looks fine: ${what}`} onClick={() => mark(r.keys, true)}>Looks fine</button>
                : r.finding ? <Link className="sl-btn" to={ws.link(place({ kind: "finding", fid: r.finding }, { details: true }))} aria-label={`Settle it in Explore: ${what}`}>In Explore</Link> : null}
            </li>);
        })}
      </ul>
      {seen.length < rows.length && <button type="button" className="link" onClick={() => setAll(true)}>{seen.length ? `Show ${rows.length - seen.length} more` : `Show all ${rows.length}`}</button>}
      {refused && <p className="error" role="alert">{refused}</p>}
    </section>
  );
}
