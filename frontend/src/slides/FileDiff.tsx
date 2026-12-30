import { type ReactNode, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { isChange, useEnsureSource } from "../board/useSources";
import { expandRange, type Range, type Run } from "../board/fold";
import { rowKey } from "../guided/anchors";
import { Lines, type Look, useRows } from "../guided/Code";
import { asBatch, fnsOf, gapNames, headsOf, stretches } from "../guided/diff";
import { useLineBox, useTalk } from "../guided/talk";
import { count, spell } from "../guided/text";
import type { CodeRow, FileRow } from "../guided/types";
import { useWs } from "../workspace/context";
import { useCallers } from "./callers";
import { functionsIn } from "./contents";
import type { At } from "./moment";
import { useModel } from "./useModel";

/** What a file under "The change" tells the panel it is in. */
export interface Shelf {
  /** The function that a line is in, by its key; "": in none. */
  nameAt: (key: string) => string;
  /** The key of a line that the file shows; null: it has no such line. */
  keyOf: (at: At) => string | null;
  /** Opens a box for a comment on a line, by its key. */
  comment: (key: string) => void;
}
export interface FileProps {
  path: string; lit: At[]; marked: At[]; keep: At[]; split: boolean; shut: boolean; onShut: () => void;
  tip: (at: { path: string; row: CodeRow }) => ReactNode;
  /** The function that is read: of the line that was gone to, and once the reader has scrolled of the first one under the header; `asking`: the key of the line that a question is about: the one that
   * is lit, if it is in sight, else the one at the reading line. */
  name: string; asking: () => string | null;
  register: (path: string, shelf: Shelf | null) => void;
  /** Answers who calls the function that the header names, under the button that was pressed; `asked`: that stands open. null: nobody can tell of such a file. */
  onWho: ((button: HTMLElement) => void) | null; asked: boolean;
}

const NO_HUNKS: number[] = [], NO_ROWS: ReadonlySet<CodeRow> = new Set();
const has = (r: CodeRow, a: At) => (a.side === "after" ? r.new : r.old) === a.line && (a.side === "after" ? r.new !== null : r.old !== null);

/** One file of the batch: its header, which stays in sight and names the function that is being read, and its lines. What is unchanged is folded
 * once the file's text is here. */
export function FileDiff({ file: f, several, ...p }: { file: FileRow; several: boolean } & FileProps) {
  const own = useMemo(() => f.hunks.flatMap((h) => h.rows), [f]), hunks = useMemo(() => f.hunks.map((h) => h.rows.length), [f]);
  const { whole, load } = useTalk(), box = useRef<HTMLElement>(null), [near, setNear] = useState(false);
  const wanted = p.keep.some((a) => a.path === f.path);
  useEffect(() => {
    if (near) return;
    const seen = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) setNear(true); }, { rootMargin: "600px" });
    seen.observe(box.current!);
    return () => seen.disconnect();
  }, [near]);
  useEffect(() => { if (near || wanted) load(f.path); }, [near, wanted, load, f.path]);
  const text = whole(f.path), rows = useMemo(() => (text ? asBatch(text, new Set(own)) : own), [text, own]);
  const [added, removed] = useMemo(() => [own.filter((r) => r.mark === "add").length, own.filter((r) => r.mark === "del").length], [own]);
  return (
    <section className="sl-file" aria-label={f.path} data-path={f.path} ref={box}>
      <Body {...p} rows={rows} whole={!!text} hunks={hunks} several={several} note={<><span className="ok">+{added}</span> <span className="gone">−{removed}</span></>}
            hover={f.also.length ? `${f.path}, also changed in ${count(f.also.length, "other batch")}` : f.path} />
    </section>
  );
}

/** Code of a file the batch leaves alone, where the animation goes through it. */
export function Guest({ rows: parts, ...p }: { rows: CodeRow[][] } & FileProps) {
  const rows = useMemo(() => {                             // two places may overlap
    const all = new Map(parts.flat().map((r) => [rowKey(p.path, r), r]));
    return [...all.values()].sort((a, b) => (a.new ?? a.old!) - (b.new ?? b.old!));
  }, [parts, p.path]);
  const hunks = useMemo(() => {
    const out: number[] = [];
    rows.forEach((r, i) => { const was = rows[i - 1]; if (was && (r.new ?? r.old!) - (was.new ?? was.old!) <= 1) out[out.length - 1]++; else out.push(1); });
    return out;
  }, [rows]);
  return (
    <section className="sl-file" aria-label={p.path} data-path={p.path}>
      <Body {...p} rows={rows} whole={false} hunks={hunks} several={false} note="not changed in this batch" hover={p.path} />
    </section>
  );
}

/** A file that the reader went to, which neither the batch nor its animation shows: all of it as it is now, folded around the line. What other batches change is
 * marked as theirs. `mute`: nothing can be said here on a file that nobody changes, which holds none of the review's lines; `onGone`: it can't be had. */
export function Visit({ onGone, mute, ...p }: { mute: boolean; onGone: (path: string) => void } & FileProps) {
  const { of, whole, load } = useTalk(), changes = of.changed.has(p.path), { sources } = useWs(), got = useEnsureSource(changes ? null : p.path, sources);
  useEffect(() => { if (changes) load(p.path); }, [changes, load, p.path]);
  const text = !got || isChange(got) || got.status !== "ok" ? null : got.file.text, own = changes ? whole(p.path) : undefined;
  const rows = useMemo(() => (own ? asBatch(own, NO_ROWS) : text === null ? null : text.replace(/\r?\n$/, "").split(/\r?\n/).map((text, i): CodeRow => ({ old: i + 1, new: i + 1, text, mark: "", cl: null, marks: [] }))), [own, text]);
  const why = own === null ? "Its text couldn’t be loaded." : got && !isChange(got) && got.status === "error" ? `Its text couldn’t be loaded: ${got.error}` : "", gone = useRef(onGone);
  gone.current = onGone;
  useEffect(() => { if (why) gone.current(p.path); }, [why, p.path]);
  return (
    <section className="sl-file" aria-label={p.path} data-path={p.path}>
      {rows ? <Body {...p} rows={rows} whole several={false} mute={mute && !changes} note={changes ? "not changed in this batch" : "not changed in this review"} hover={p.path} />
        : <><header className="sl-head"><h3 title={p.path}><bdi>{spell(p.path)}</bdi></h3></header><p className="muted sl-visit" role="status">{why || "Loading…"}</p></>}
    </section>
  );
}

function Body({ path, rows, whole, mute = false, hunks = NO_HUNKS, several, note, hover, lit, marked, keep, split, shut, onShut, tip, name, asking, register, onWho, asked }:
  FileProps & { rows: CodeRow[]; whole: boolean; hunks?: number[]; several: boolean; mute?: boolean; note: ReactNode; hover: string }) {
  const of = useRows(path, rows), { keys } = of, { functions } = useTalk(), callers = useCallers(), fns = useMemo(() => functionsIn(functions(path), callers, path), [functions, callers, path]), ask = useLineBox(path, of.holder), ai = useModel();
  const [shown, setShown] = useState<Range[]>([]);
  const at = useMemo(() => new Map(keys.map((k, i) => [k, i])), [keys]);
  const find = useCallback((a: At) => (a.path === path ? rows.findIndex((r) => has(r, a)) : -1), [path, rows]);
  // what the animation goes through is open from the start: nothing moves while it plays
  const held = useMemo(() => new Set([...of.said, ...keep.map(find).filter((i) => i >= 0)]), [of.said, keep, find]);
  const now = useMemo(() => [...lit, ...marked].map(find).filter((i) => i >= 0), [lit, marked, find]);
  const runs = useMemo(() => {
    if (whole) return stretches(rows, shown, new Set([...held, ...now]));
    let from = 0;
    return hunks.map((n): Run => ({ kind: "show", start: from, end: (from += n) }));
  }, [whole, rows, shown, held, now, hunks]);
  const nameAt = useMemo(() => fnsOf(rows, fns), [rows, fns]), names = useMemo(() => gapNames(rows, runs), [rows, runs]);
  // the header names the function; a stretch says which changelist it is of, where the batch has several, and where it is in the file isn't known
  const heads = useCallback((upTo: number) => headsOf(rows, runs, whole ? () => "" : nameAt, !whole && several, upTo), [rows, runs, nameAt, whole, several]);
  useLayoutEffect(() => {
    register(path, { comment: (key) => { if (!mute) toggle.current(key); }, nameAt: (key) => (at.has(key) ? nameAt(at.get(key)!) : ""), keyOf: (a) => { const i = find(a); return i < 0 ? null : keys[i]; } });
    return () => register(path, null);
  }, [register, path, at, nameAt, find, keys, mute]);
  const toggle = useRef((_key: string) => { /* set below */ });
  toggle.current = (key) => { if (at.has(key)) ask.toggle(rows[at.get(key)!], document.activeElement as HTMLElement | null, true); };
  const look: Look = useMemo(() => {
    const of = (all: At[]) => new Set(all.map(find).filter((i) => i >= 0).map((i) => keys[i]));
    return { lit: of(lit), marked: of(marked), tip: (key) => tip({ path, row: rows[at.get(key)!] }) };
  }, [lit, marked, find, keys, tip, path, rows, at]);
  return (
    <>
      <header className="sl-head">
        <button type="button" className="sl-shut" aria-expanded={!shut} aria-label={`${shut ? "Show" : "Hide"} ${path}`} onClick={onShut}>{shut ? "▸" : "▾"}</button>
        <h3 title={hover}><bdi>{spell(path)}</bdi></h3>
        <span className="sl-counts">{note}</span>
        {shown.length > 0 && <button type="button" className="link" onClick={() => setShown([])}>Collapse lines</button>}
        <span className="sl-fn" title={name || undefined}>{name && <>in <b>{spell(name)}()</b></>}</span>
        {onWho && !shut && <button type="button" className={`link sl-whob${name ? "" : " none"}`} aria-expanded={asked} title={name ? `Who calls ${name}()? From the code, without the AI` : undefined} onClick={(e) => onWho(e.currentTarget)}>Who calls it?</button>}
        {ai && !shut && !mute && <button type="button" className="link sl-ask" title={now.length ? "Ask about the line that stands out" : "Ask about the line you are reading"} onClick={(e) => {
          ask.toggle(rows[at.get(asking() ?? "") ?? now[0] ?? 0], e.currentTarget, true, true);
        }}>Ask AI</button>}
      </header>
      {!shut && (
        <Lines of={of} runs={runs} side={null} split={split} heads={several || !whole ? heads : undefined} label={`Changes to ${path}`} look={look} mute={mute} need={now[0]} gap={(run, then) => {
          const before = run.start ? nameAt(run.start - 1) : "", after = run.end < rows.length ? nameAt(run.end) : "";
          return <Gap key={names.get(run.start)} hidden={run.end - run.start} others={rows.slice(run.start, run.end).filter((r) => r.mark === "other").length} name={after === before ? "" : after} first={!run.start} last={run.end === rows.length}
            onOpen={(how, n) => { const range = expandRange(run, how, n); then(range[0]); setShown([...shown, range]); }} />;
        }} />
      )}
    </>
  );
}

/** Lines that are folded, which this batch leaves alone: how many, how many of them another batch changes, what comes after them, and what
 * opens some or all. */
function Gap({ hidden, others, name, first, last, onOpen }:
  { hidden: number; others: number; name: string; first: boolean; last: boolean; onOpen: (how: "up" | "down" | "all", n?: number) => void }) {
  const some = (how: "up" | "down") => (
    <span className="sl-some"><i aria-hidden>{how === "down" ? "↓" : "↑"}</i>
      {[5, 10].filter((n) => n < hidden).map((n) =>
        <button key={n} type="button" aria-label={`Show ${n} more lines, ${how}ward`} title={`Show ${n} more lines, ${how}ward`} onClick={() => onOpen(how, n)}>{n}</button>)}
    </span>);
  return (
    <div className="sl-gap">
      <span>{others ? `${count(hidden, "line")}, ${others} changed in another batch` : count(hidden, "unchanged line")}{name && `, then ${spell(name)}()`}</span>
      <span>
        {!first && hidden > 5 && some("down")}{!last && hidden > 5 && some("up")}
        <button type="button" aria-label={`Show all ${hidden} lines`} onClick={() => onOpen("all")}>All</button>
      </span>
    </div>
  );
}
