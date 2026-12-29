import { type ReactNode, useContext, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import AiText from "../components/AiText";
import Prose from "../guided/Prose";
import { count, plain, spell } from "../guided/text";
import { DidContext } from "../guided/useGuided";
import Press from "../lib/Press";
import { useViewer } from "../viewer";
import { at as place } from "../workspace/address";
import { useWs } from "../workspace/context";
import { LineLink } from "./Lines";
import type { At } from "./moment";
import { saysOf, UNJUDGED } from "./kinds";
import { hasFocus } from "./PointCard";
import { placesSaid } from "./points";
import type { AlsoRows, More, Slide, UnjudgedRow } from "./types";
import { type Once, useOnce } from "./useOnce";

const ofChecks = (g: AlsoRows): Row[] => g.rows.map((r) => ({ keys: [r.check], text: r.text, path: r.path, line: r.line }));
const ofFindings = (all: UnjudgedRow[]): Row[] => all.map((u) => ({ keys: u.checks, text: u.text, path: u.path, line: u.line, finding: u.finding, settled: u.state !== "open" }));
interface Row { keys: string[]; text: string; path: string; line: number | null; ai?: boolean; finding?: string; settled?: boolean }

/** What no point of a batch holds, so that nothing is hidden by not being mentioned: the open checks in groups, each settled with one press, what a
 * model said and nobody confirmed, what was never judged and what isn't known. "Looks fine" is the mark that Explore shows. The server's words on a
 * press that it refused stand at the bottom of the card, which is always in sight. */
export default function MorePlaces({ slide: s, more: m, title, onLine }: { slide: Slide; more: More; title: string; onLine: (at: At) => void }) {
  const { loadMarks } = useWs().data, once = useOnce(`places:${s.key}`), on = { slide: s, more: m, once, onLine };
  const own = m.rows.findIndex((g) => saysOf(g.label) === UNJUDGED && !g.text), said = placesSaid([m]);            // both kinds of these stand together
  useEffect(() => { void loadMarks().catch(() => { /* it is not told whose they are */ }); }, [loadMarks]);
  return (
    <section className="sl-card" aria-label={title}>
      <header><b>{title}</b></header>
      <div className="sl-cardin" tabIndex={0} role="group" aria-label="The places">
        {m.rows.map((g, i) => <Group key={i} {...on} label={saysOf(g.label)} says={g.text} shown={g.shown + (i === own ? m.unjudged.length : 0)} rows={i === own ? [...ofFindings(m.unjudged), ...ofChecks(g)] : ofChecks(g)} />)}
        {m.unjudged.length > 0 && own < 0 && <Group {...on} label={UNJUDGED} rows={ofFindings(m.unjudged)} />}
        {m.effects.length > 0 && <Group {...on} label="Suggested by AI, confirmed by nobody"
          rows={m.effects.map((e) => ({ keys: [e.key], text: e.text, path: e.path, line: e.line, ai: true }))} />}
        {m.unknown.length > 0 && <Group {...on} label="Not known" rows={m.unknown.map((u) => ({ keys: u.checks, text: u.text, path: "", line: null }))} />}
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
      <footer><div className="sl-acts">{once.refused ? <span className="error" role="alert">{once.refused}</span> : <span className="muted">{said ? said[0].toUpperCase() + said.slice(1) : "Only to know"}</span>}</div></footer>
    </section>
  );
}

function Plain({ title, children }: { title: string; children: ReactNode }) {
  return <section className="sl-group"><h3>{title}</h3><ul>{children}</ul></section>;
}

/** Places of one kind. `says`: what they all say, in one line; `shown`: how many are seen before the rest is asked for. */
function Group({ slide: s, more: m, once: { busy, refused, run }, label, says = "", shown = Infinity, rows, onLine }: { slide: Slide; more: More; once: Once; label: string; says?: string; shown?: number; rows: Row[]; onLine: (at: At) => void }) {
  const ws = useWs(), { data } = ws, did = useContext(DidContext), me = useViewer()?.user, [all, setAll] = useState(false), on = new Set(m.marked);
  const list = useRef<HTMLUListElement>(null), held = useRef<{ row: number; was: string[] } | null>(null);
  const fine = (r: Row) => !!r.settled || (r.keys.length > 0 && r.keys.every((k) => on.has(k)));
  const left = rows.filter((r) => r.keys.length && !fine(r)), seen = all ? rows : rows.slice(0, shown);
  useEffect(() => {                                        // the button that was pressed is gone: the keyboard stays with its place
    if (held.current === null || busy || (held.current.was === m.marked && !refused)) return;       // the marks may be drawn after the lock is gone
    const row = list.current!.children[held.current.row];
    held.current = null;
    if (!hasFocus()) row?.querySelector<HTMLElement>(".sl-fine button, .sl-btn")?.focus({ preventScroll: true });
  });
  const mark = (row: number, keys: string[], fine: boolean) => { held.current = { row, was: m.marked }; void run(() => (fine ? api.markChecks(data.id, keys) : api.unmarkChecks(data.id, keys)).then(() => { did.checks(keys, fine); void data.refreshMarks(); }), "It could not be saved."); };
  const inCode = (r: Row) => s.files.some((f) => f.path === r.path) || s.reached.some((x) => x.path === r.path && x.rows.some((l) => l.new === r.line));
  return (
    <section className="sl-group">
      <h3>{label}{rows.length > 1 && ` (${rows.length})`}
        {left.length > 1 && <Press what="all" className="sl-btn" disabled={busy} aria-label={`All look fine: ${label}`} onClick={() => mark(Math.max(0, seen.indexOf(left[0])), left.flatMap((r) => r.keys), true)}>All look fine</Press>}</h3>
      {says && <p><Prose text={says} /></p>}
      <ul ref={list}>
        {seen.map((r, i) => {
          const ok = fine(r), who = r.keys.length ? data.marks?.[r.keys[0]]?.user : undefined, what = plain(r.text);
          return (
            <li key={i} className={ok ? "done" : undefined}>
              <div>{r.ai ? <AiText as="span"><Prose text={r.text} /></AiText> : <Prose text={r.text} />}{" "}
                {r.path && (r.line !== null && inCode(r) ? <LineLink at={{ path: r.path, side: "after", line: r.line }} onLine={onLine} />
                  : <Link to={ws.link(place({ kind: "whole" }, { open: { file: r.path, line: r.line } }))} title={`${r.path}, in Explore`}>{spell(r.path.split("/").at(-1)!)}{r.line !== null && `:${r.line}`}</Link>)}</div>
              {ok ? <span className="sl-fine"><small className="ok">{r.settled ? "Settled in Explore" : `Looks fine${who ? ` to ${who === me ? "you" : who}` : ""}`}</small>
                  {!r.settled && <Press what="reopen" className="link" disabled={busy} aria-label={`Reopen: ${what}`} onClick={() => mark(i, r.keys, false)}>Reopen</Press>}</span>
                : r.keys.length ? <Press what="fine" className="sl-btn" disabled={busy} aria-label={`Looks fine: ${what}`} onClick={() => mark(i, r.keys, true)}>Looks fine</Press>
                : r.finding ? <Link className="sl-btn" to={ws.link(place({ kind: "finding", fid: r.finding }, { details: true }))} aria-label={`Settle it in Explore: ${what}`}>Settle in Explore</Link> : null}
            </li>);
        })}
      </ul>
      {seen.length < rows.length && <button type="button" className="link" onClick={() => setAll(true)}>{seen.length ? `Show ${rows.length - seen.length} more` : `Show all ${rows.length}`}</button>}
    </section>
  );
}
