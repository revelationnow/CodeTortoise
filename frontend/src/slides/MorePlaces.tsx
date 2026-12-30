import { type ReactNode, type RefObject, useContext, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { keys, load, save } from "../board/prefs";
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
import { rankOf, saysOf, UNJUDGED } from "./kinds";
import { folds } from "./contents";
import { hasFocus } from "./PointCard";
import { placesSaid } from "./points";
import type { AlsoRows, More, Slide, UnjudgedRow } from "./types";
import { useOnce } from "./useOnce";

/** More places of one kind than this are one row with their number, which opens. */
const FEW = 3;
const ofChecks = (g: AlsoRows): Row[] => g.rows.map((r) => ({ keys: [r.check], text: r.text, path: r.path, line: r.line }));
const ofFindings = (all: UnjudgedRow[]): Row[] => all.map((u) => ({ keys: u.checks, text: u.text, path: u.path, line: u.line, finding: u.finding, settled: u.state !== "open" }));
interface Row { keys: string[]; text: string; path: string; line: number | null; ai?: boolean; finding?: string; settled?: boolean }

/** What no point of a batch holds, so that nothing is hidden by not being mentioned: the open checks in groups, each settled with one press, what a
 * model said and nobody confirmed, what was never judged and what isn't known: first what somebody can decide on, last what is only not checked. "Looks fine" is the mark that Explore shows. Each place waits for its
 * own answer alone. The server's words on a press that it refused stand at the bottom of the card, which is always in sight, until the next press or
 * until they leave. */
export default function MorePlaces({ slide: s, more: m, title, onLine }: { slide: Slide; more: More; title: string; onLine: (at: At) => void }) {
  const { loadMarks } = useWs().data, told = useOnce(`places:${s.key}`), last = useRef<string | null>(null), opened = useOpened(), on = { slide: s, more: m, last, onLine, opened }, { clear } = told, read = useRef(told.refused);
  const said = placesSaid([m]), own = m.rows.find((g) => saysOf(g.label) === UNJUDGED && !g.text), effects = [...m.effects].sort((a, b) => Number(b.verdict === "side_effect") - Number(a.verdict === "side_effect"));
  const groups = [...m.rows.map((g) => ({ label: g.label, says: g.text, rows: g === own ? [...ofFindings(m.unjudged), ...ofChecks(g)] : ofChecks(g) })), ...(m.unjudged.length && !own ? [{ label: "Not judged", says: "", rows: ofFindings(m.unjudged) }] : [])]       // both kinds of these stand together
    .sort((a, b) => rankOf(a.label) - rankOf(b.label));
  read.current = told.refused;
  useEffect(() => () => { if (read.current) clear(); }, []);       // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void loadMarks().catch(() => { /* it is not told whose they are */ }); }, [loadMarks]);
  return (
    <section className="sl-card" aria-label={title}>
      <header><b>{title}</b></header>
      <div className="sl-cardin" tabIndex={0} role="group" aria-label="The places">
        {effects.length > 0 && <Group {...on} label="Suggested by AI, confirmed by nobody" few={Infinity} rows={effects.map((e) => ({ keys: [e.key], text: e.text, path: e.path, line: e.line, ai: true }))} />}
        {groups.map((g, i) => <Group key={i} {...on} label={saysOf(g.label)} says={g.says} rows={g.rows} />)}
        {m.unknown.length > 0 && <Group {...on} label="Not known" rows={m.unknown.map((u) => ({ keys: u.checks, text: u.text, path: "", line: null }))} />}
        {(m.left_out.length > 0 || m.look.length > 0) && (
          <Plain title="The AI wasn’t shown all of it">
            {m.left_out.map((t, i) => <li key={i}><div><Prose text={t} /></div></li>)}{m.look.map((t, i) => <li key={`l${i}`}><div>Look at: <Prose text={t} /></div></li>)}
          </Plain>)}
        {m.taken_out.length > 0 && (
          <details className="sl-out"><summary>{count(m.taken_out.length, "sentence")} of the AI taken out by its second look</summary>
            <p className="muted">Nobody confirmed these, nor why they went.</p>
            <ul>{m.taken_out.map((t, i) => <AiText as="li" key={i}><Prose text={t.text} />{t.why && <small>Taken out because: <Prose text={t.why} /></small>}{t.instead && <small>Put in its place: “<Prose text={t.instead} />”</small>}</AiText>)}</ul>
          </details>)}
      </div>
      <footer><div className="sl-acts">{told.refused ? <span className="error" role="alert">{told.refused}</span> : <span className="muted">{said ? said[0].toUpperCase() + said.slice(1) : "Only to know"}</span>}</div></footer>
    </section>
  );
}

function Plain({ title, children }: { title: string; children: ReactNode }) {
  return <section className="sl-group"><h3>{title}</h3><ul>{children}</ul></section>;
}

interface On { slide: Slide; more: More; last: RefObject<string | null>; onLine: (at: At) => void; opened: Opened }
/** Which places the creator went to look at, kept in this browser: so "All look fine" can say how many they didn't. */
interface Opened { has: (r: Row) => boolean; add: (r: Row) => void }
const placeOf = (r: Row) => r.finding ?? (r.keys.join() || `${r.path}:${r.line ?? ""}`);          // another check may be on the same line, and after another run at the same number
function useOpened(): Opened {
  const key = keys.placesOpened(useWs().data.id), [all, setAll] = useState<ReadonlySet<string>>(() => { const was = load<unknown>(key, []); return new Set(Array.isArray(was) ? was.filter((x) => typeof x === "string") : []); });
  return { has: (r) => all.has(placeOf(r)), add: (r) => { const next = new Set(all).add(placeOf(r)); setAll(next); save(key, [...next]); } };
}
/** What "All look fine" does, in the words beside it. */
const settles = (n: number, unseen: number) => `Settles ${n} places. ${!unseen ? "You have opened all of them." : unseen === n ? "You have opened none of them." : `You haven’t opened ${unseen} of them.`}`;
/** Marks checks as fine, or opens them again: one request at a time for `id`, whose words when it is refused stand with those of the others. When the
 * button that was pressed is gone (`stands` tells) the keyboard goes to `to`, unless another was pressed since (`last`). */
function useMark({ slide: s, last }: On, id: string, stands: string, to: () => HTMLElement | null | undefined) {
  const { data } = useWs(), did = useContext(DidContext), { busy, refused, run } = useOnce(`places:${s.key} ${id}`, `places:${s.key}`), was = useRef<string | null>(null);
  useEffect(() => {
    if (was.current === null || busy || (was.current === stands && !refused)) return;             // what became of it may be drawn after the lock is gone
    was.current = null;
    if (last.current === id && !hasFocus()) to()?.focus({ preventScroll: true });
  });
  return { busy, mark: (keys: string[], fine: boolean, landed?: () => void) => {
    was.current = stands;
    last.current = id;
    void run(() => (fine ? api.markChecks(data.id, keys) : api.unmarkChecks(data.id, keys)).then(() => { landed?.(); did.checks(keys, fine); void data.refreshMarks(); }), "It could not be saved.");
  } };
}

/** What the last press on "All look fine" settled, by the group, as long as the page is open: that alone is what its Undo opens again. What was opened
 * again since, here or elsewhere, is no part of it. */
const settled = new Map<string, string[]>();

/** Places of one kind. `says`: what they all say, in one line; more than `few` of them are one row, which opens. */
function Group({ label, says = "", few = FEW, rows, ...on }: On & { label: string; says?: string; few?: number; rows: Row[] }) {
  const [opened, setOpen] = useState(false), { many, open } = folds(rows.length, few, opened), marked = new Set(on.more.marked), list = useRef<HTMLUListElement>(null), head = useRef<HTMLHeadingElement>(null), id = useId();
  const its = `${label} ${rows.map(placeOf).join()}`, mine = `${useWs().data.id} ${on.slide.key} ${its}`;                  // two groups of a card may have one label
  const fine = (r: Row) => !!r.settled || (r.keys.length > 0 && r.keys.every((k) => marked.has(k)));
  const left = rows.filter((r) => r.keys.length && !fine(r)), named = `${label}${rows.length > 1 ? ` (${rows.length})` : ""}`;
  const { busy, mark } = useMark(on, `all ${its}`, `${left.length}`, () => head.current!.querySelector<HTMLElement>(".sl-btn") ?? list.current?.querySelector<HTMLElement>(PLACE));
  const last = (settled.get(mine) ?? []).filter((k) => marked.has(k)), again = left.length < 2 && last.length > 0, back = rows.filter((r) => r.keys.some((k) => last.includes(k))).length;
  useEffect(() => {
    const was = settled.get(mine), now = was?.filter((k) => on.more.marked.includes(k));
    if (now && now.length < was!.length) settled.set(mine, now);
  }, [mine, on.more.marked]);
  const all = () => {
    if (busy) return;
    const keys = left.flatMap((r) => r.keys).filter((k) => !marked.has(k));
    if (again) mark(last, false); else mark(keys, true, () => settled.set(mine, keys));
  };
  return (
    <section className="sl-group">
      <h3 ref={head}>{many ? <button type="button" className="sl-fold" aria-expanded={open} onClick={() => setOpen(!open)}><span aria-hidden>{open ? "▾" : "▸"} </span>{named}</button> : named}
        {(left.length > 1 || again) && <Press what={again ? "undo" : "all"} keysSoon={600} className="sl-btn" aria-disabled={busy || undefined} aria-label={`${again ? "Undo" : "All look fine"}: ${label}`} aria-describedby={id} onClick={all}><span className="sl-both"><span>{again ? "Undo" : "All look fine"}</span><span aria-hidden>All look fine</span></span></Press>}</h3>
      {(left.length > 1 || again) && <p id={id} className="sl-settles">{again ? `${count(back, "place")} settled.` : settles(left.length, left.filter((r) => !on.opened.has(r)).length)}</p>}
      {says && <p><Prose text={says} /></p>}
      {open && <ul ref={list}>{rows.map((r, i) => <Place key={i} {...on} row={r} fine={fine(r)} shut={busy} />)}</ul>}
    </section>
  );
}

/** What a place's keyboard focus goes to. */
const PLACE = ".sl-fine button, .sl-btn";
/** One place. `shut`: all of its kind are on their way. */
function Place({ row: r, fine: ok, shut, ...on }: On & { row: Row; fine: boolean; shut: boolean }) {
  const ws = useWs(), me = useViewer()?.user, item = useRef<HTMLLIElement>(null), { busy, mark } = useMark(on, r.keys.join(), `${ok}`, () => item.current!.querySelector<HTMLElement>(PLACE));
  const who = r.keys.length ? ws.data.marks?.[r.keys[0]]?.user : undefined, what = plain(r.text), s = on.slide;
  return (
    <li ref={item} className={ok ? "done" : undefined}>
      <div onClickCapture={(e) => { if ((e.target as Element).closest("a, button")) on.opened.add(r); }}>{r.ai ? <AiText as="span"><Prose text={r.text} /></AiText> : <Prose text={r.text} />}{" "}
        {r.path && (r.line !== null ? <LineLink slide={s} scene={s.scene} at={{ path: r.path, side: "after", line: r.line }} onLine={on.onLine} />
          : <Link to={ws.link(place({ kind: "whole" }, { open: { file: r.path, line: null } }))} title={`${r.path}, in Explore`}>{spell(r.path.split("/").at(-1)!)}</Link>)}</div>
      {ok ? <span className="sl-fine"><small className="ok">{r.settled ? "Settled in Explore" : `Looks fine${who ? ` to ${who === me ? "you" : who}` : ""}`}</small>
          {!r.settled && <Press what="reopen" className="link" disabled={busy || shut} aria-label={`Reopen: ${what}`} onClick={() => mark(r.keys, false)}>Reopen</Press>}</span>
        : r.keys.length ? <Press what="fine" className="sl-btn" disabled={busy || shut} aria-label={`Looks fine: ${what}`} onClick={() => mark(r.keys, true)}>Looks fine</Press>
        : r.finding ? <Link className="sl-btn" to={ws.link(place({ kind: "finding", fid: r.finding }, { details: true }))} aria-label={`Settle it in Explore: ${what}`}>Settle in Explore</Link> : null}
    </li>);
}
