import { memo, type ReactNode, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useDiffMode } from "../board/useDiffMode";
import Code from "../guided/Code";
import Prose from "../guided/Prose";
import { rowKey } from "../guided/anchors";
import { AskContext, useTalk } from "../guided/talk";
import { count, spell } from "../guided/text";
import type { CodeRow, FnAt } from "../guided/types";
import type { Box } from "../lib/drafts";
import { useShortcutsOn } from "../workspace/shortcuts";
import CallStack, { offersWho } from "./CallStack";
import { calledAt, useCallers } from "./callers";
import { FileDiff, Guest, type Shelf } from "./FileDiff";
import { type At, sameLine } from "./moment";
import { lineAt } from "./places";
import { type Reach, readReach } from "./reach";
import { guestsOf, sceneRows } from "./talked";
import type { LineAt, Reached, Slide } from "./types";
import { WhoCalls } from "./WhoCalls";

/** Where in the panel a line that is gone to stands, and where the line that is being read is taken to be. */
const LIT = 0.32, READ = 0.36;
/** Farther than this it jumps there, for nobody can follow so long a way. */
const FAR = 1500;
/** Words that only name the code they stand at, which its header does. */
const ONLY_NAMES = /^\s*`[^`]*`(\s*,\s*`[^`]*`)*\s*$/;

/** The comment an address leads to, and the line it stands on. `draft`: it goes to what the reader has written there, by its key. */
export interface Target { id: number; line: At | null; draft?: string }
/** What runs at this moment, and how it was reached. `key`: which moment it is, whatever becomes known of it since. `paths`: whether any
 * line of the topic has a known call path. */
export interface Now { key: string; lines: At[]; reach: Reach | null; paths: boolean; ran: boolean; values: { name: string; was: string; value: string }[] }

/** The code of a batch, every file in one scroll. It follows the animation: the line that runs is lit and in sight, with what is said of it and
 * what it changes, and under the code stands how it was reached. `now` null: nothing plays here. Until something runs, the first line
 * the topic speaks of is marked. `title`: the batch and the topic, for the panel alone in the window. `to`: the comment an address leads to, whose
 * line it goes to first. `ways`: all that the call stack gets to show here, by which it is as high at every moment; null: that isn't known in time. `still`: nothing plays, so the call stack is of the function of this line, null: of the one that is read. `comment`: opens a box on the line that stands out, where it is in sight, else on the one that is being read. */
export default memo(function Change({ slide: s, lines, runs, ways, before, now, still, full, onFull, title, to, comment }:
  { still: At | null | undefined; slide: Slide; title: string; to: Target | null; comment: React.MutableRefObject<(() => boolean) | null>; lines: LineAt[]; runs: At[]; ways: Reach[] | null; before: boolean; now: Now | null; full: boolean; onFull: (on: boolean) => void }) {
  const [mode, setMode] = useDiffMode(), named = useShortcutsOn(), phone = useMedia(PHONE), wide = useMedia(WIDE), split = mode === "split" && !phone && (wide || full);
  const byMode = useRef(false);                            // Side by side opened Full size, which goes with it
  if (!full) byMode.current = false;
  const [shut, setShut] = useState<ReadonlySet<string>>(() => new Set()), [names, setNames] = useState<Record<string, string>>({});
  // a call that was clicked, or the line of the comment that was asked for, until something else runs
  const [picked, setPicked] = useState<{ at: At; when: string } | null>(() => to?.line ? { at: to.line, when: now?.key ?? "" } : null), came = useRef(to);
  const [who, setWho] = useState<{ at: At; when: string } | null>(null);                    // a line whose function's callers are told under it, as long
  const when = now?.key ?? "", pick = picked?.when === when ? picked.at : null, whoWhen = now ? when : title, told = who?.when === whoWhen ? who.at : null;       // it goes with the topic, not with what is read
  const [reads, setReads] = useState<{ fn: FnAt; path: string; on: At } | null>(null);        // the function that is read
  const box = useRef<HTMLDivElement>(null), shelves = useRef(new Map<string, Shelf>()), pinned = useRef(true);
  const { load, functions, placeOf } = useTalk(), callers = useCallers();

  if (came.current !== to) { came.current = to; if (to?.line) setPicked({ at: to.line, when }); }

  const lit = useMemo(() => now?.lines ?? [], [now]);
  const marked = useMemo(() => (pick ? [pick] : now?.ran ? [] : lines.slice(0, 1)), [pick, now?.ran, lines]);
  const goes = useMemo(() => (pick ? [pick] : [...lit, ...marked]), [pick, lit, marked]);       // what it goes to
  const keep = useMemo(() => [...runs, ...lines], [runs, lines]);
  const guests = useMemo(() => guestsOf(s).map((path) => ({ path, rows: sceneRows(s, path) })), [s]);
  useEffect(() => { if (picked) load(picked.at.path); }, [picked, load]);

  const register = useCallback((path: string, shelf: Shelf | null) => { if (shelf) shelves.current.set(path, shelf); else shelves.current.delete(path); }, []);
  /** The line nearest to the reading line, among those of a file that are drawn. */
  const readAt = useCallback((path: string): string | null => {
    const el = box.current!, all = el.querySelector(`[data-path="${CSS.escape(path)}"]`)?.querySelectorAll<HTMLElement>("[data-key]");
    if (!all?.length) return null;
    const y = el.getBoundingClientRect().top + el.clientHeight * READ;
    let a = 0, b = all.length - 1;
    while (a < b) { const mid = (a + b + 1) >> 1; if (all[mid].getBoundingClientRect().top <= y) a = mid; else b = mid - 1; }
    return all[a].dataset.key!;
  }, []);
  const held = useRef<{ el: Element; y: number } | null>(null);
  const deep = (el: Element) => el.getBoundingClientRect().top - box.current!.getBoundingClientRect().top + box.current!.scrollTop;
  /** What is read, or written, stays where it is when something comes above it. */
  const hold = useCallback(() => { const h = held.current; if (h?.el.isConnected) box.current!.scrollTop += deep(h.el) - h.y; }, []);
  /** The file that stands at the reading line. */
  const fileAt = useCallback(() => {
    const el = box.current!, y = el.getBoundingClientRect().top + el.clientHeight * READ;
    return [...el.querySelectorAll<HTMLElement>("[data-path]")].filter((s) => s.getBoundingClientRect().top <= y).at(-1)?.dataset.path;
  }, []);
  const read = useRef({ still, functions });               // a file's functions come with its text, which is no reason to go anywhere
  read.current = { still, functions };
  const where = useCallback(() => {
    if (!box.current) return;                              // its last scroll may be told after it is gone
    const { still, functions } = read.current, here = still === null && box.current.clientHeight ? fileAt() : undefined, on = here ? lineAt(readAt(here)) : null, fn = on && fnAt(functions(on.path), on);
    if (still === null) setReads((was) => (fn ? (was && was.path === on!.path && was.fn.name === fn.name ? was : { fn, path: on!.path, on: on! }) : null));
    const { top, bottom, left } = box.current.getBoundingClientRect(), next: Record<string, string> = {};
    for (const [path, shelf] of shelves.current) {
      const at = box.current.querySelector(`[data-path="${CSS.escape(path)}"]`)?.getBoundingClientRect();
      if (at && at.bottom > top && at.top < bottom) { const key = readAt(path); next[path] = key ? shelf.nameAt(key) : ""; }
    }
    const el = (writes(box.current) ? document.activeElement : document.elementFromPoint(left + 60, top + parseFloat(getComputedStyle(box.current).scrollPaddingTop) + 2))?.closest("[data-key], .gd-box, .gd-said");
    held.current = el && box.current.contains(el) ? { el, y: deep(el) } : null;
    setNames((was) => (Object.entries(next).some(([k, v]) => was[k] !== v) ? { ...was, ...next } : was));
  }, [readAt, fileAt]);
  useLayoutEffect(() => { where(); }, [where, still, functions]);

  const follow = useCallback((smooth: boolean) => {
    const el = box.current;
    if (!el) return;                                       // told of its going, too
    const line = goes.map((a) => shelves.current.get(a.path)?.keyOf(a) ?? (marked.includes(a) && el.querySelector(`[data-key="${CSS.escape(keyAt(a))}"]`) ? keyAt(a) : null)).find((k) => k != null);
    const target = line ? el.querySelector<HTMLElement>(`[data-key="${CSS.escape(line)}"]`)
      : pick && came.current?.id ? el.querySelector<HTMLElement>(`[data-comment="${came.current.id}"]`) : null;        // it is in code that the change reaches
    if (!target || !el.clientHeight || writes(el)) return;
    const y = Math.max(0, target.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop - el.clientHeight * LIT);
    const far = Math.abs(y - el.scrollTop) > FAR || matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: y, behavior: smooth && !far ? "smooth" : "instant" });
  }, [goes, marked, pick]);
  const first = useRef(true), followNow = useRef(follow);
  followNow.current = follow;
  useLayoutEffect(() => {                                  // another line runs: to it, wherever the reader is
    pinned.current = true;
    const hidden = goes.map((a) => a.path).filter((p) => shut.has(p));
    if (hidden.length) setShut(new Set([...shut].filter((p) => !hidden.includes(p))));
    follow(!first.current);
    first.current = false;
  }, [goes]);                                              // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { followNow.current(false); where(); }, [split, full, where]);
  useEffect(() => {                                        // a file's text came, or the panel got another size: the line stays where it is, until the reader scrolls
    const el = box.current!, seen = new ResizeObserver(() => { if (pinned.current && !writes(el)) followNow.current(false); else hold(); where(); });
    seen.observe(el);
    seen.observe(el.firstElementChild!);
    return () => seen.disconnect();
  }, [where, hold]);
  const letGo = () => { pinned.current = false; };
  const canShow = useCallback((a: At) => s.files.some((f) => f.path === a.path) || shelves.current.get(a.path)?.keyOf(a) != null
    || s.reached.some((r) => r.rows.some((x) => rowKey(r.path, x) === keyAt(a))), [s]);
  const onPick = useCallback((at: At) => setPicked(now?.lines[0] && sameLine(at, now.lines[0]) ? null : { at, when }), [now, when]);
  /** The line that stands out in a file, where it is in sight. */
  const outAt = useCallback((path: string): string | null => {
    const el = box.current!, { top, bottom } = el.getBoundingClientRect(), key = goes.filter((a) => a.path === path).map((a) => shelves.current.get(path)?.keyOf(a)).find((k) => k != null);
    const at = key && el.querySelector(`[data-key="${CSS.escape(key)}"]`)?.getBoundingClientRect();
    return at && at.top >= top && at.bottom <= bottom ? key : null;
  }, [goes]);
  useEffect(() => {
    comment.current = () => {
      const el = box.current!, here = goes.map((a) => a.path).find(outAt) ?? fileAt();
      const key = el.clientHeight && here ? outAt(here) ?? readAt(here) : null;
      if (key) shelves.current.get(here!)!.comment(key);
      return !!key;
    };
    return () => { comment.current = null; };
  }, [comment, goes, outAt, readAt, fileAt]);
  const shutWho = useCallback(() => { setWho(null); box.current!.parentElement!.querySelector<HTMLElement>(".sl-stack .sl-whob")?.focus({ preventScroll: true }); }, []);
  const above = useContext(AskContext), under = offersWho(now?.reach, callers === undefined);       // "Who calls it?" stands under the code already
  const asks = useCallback((b: Box) => {
    const at = b.kind === "line" ? lineAt(placeOf(b)) : null;
    if (!at) return above!(b);
    const called = calledAt(callers, at), name = called?.name ?? functions(at.path).find((f) => f.side === at.side && f.first <= at.line && at.line <= f.last)?.name;
    return { about: name ? `${spell(name)}()` : `line ${at.line}`, more: <>{above!(b).more}{name && !under && <Who called={called} canShow={canShow} onPick={onPick} />}</> };
  }, [above, placeOf, callers, functions, canShow, onPick, under]);

  const tip = useCallback(({ path, row }: { path: string; row: CodeRow }): ReactNode => {
    const on = (a: At) => a.path === path && (a.side === "after" ? row.new : row.old) === a.line;
    const shining = lit.some(on), says = lines.filter((l) => l.says && !ONLY_NAMES.test(l.says) && on(l));
    const asked = told && on(told) ? <WhoCalls called={calledAt(callers, told)} canShow={canShow} onPick={onPick} onClose={shutWho} /> : null;
    if (!shining && !full && !marked.some(on)) return asked;
    const values = shining && now?.lines[0] && on(now.lines[0]) ? now.values : [];
    if (!says.length && !values.length) return asked;
    return <><span className={shining ? "lit" : undefined}>{says.map((l, i) => <Fragmented key={i} text={l.says} />)}
      {values.slice(0, 2).map((v) => <b key={v.name}><Prose text={v.name} />: {v.was && `${v.was} to `}{v.value}</b>)}</span>{asked}</>;
  }, [lit, marked, lines, now, full, told, callers, canShow, onPick, shutWho]);

  /** How the function in question is reached, where nothing plays: that of the point, or the one that is read. undefined: this change is in none, or
   * nothing is known of the point's line. */
  const quiet = useMemo((): Reach | null | undefined => {
    if (now || still === undefined) return undefined;
    if (still) { const f = fnAt(functions(still.path), still); return f || calledAt(callers, still) ? readReach(still, f?.name ?? "", callers) : undefined; }
    if (reads) return readReach({ path: reads.path, side: reads.fn.side, line: reads.fn.first }, reads.fn.name, callers);
    const any = s.files.some((f) => f.hunks.some((h) => h.rows.some((r) => (r.new !== null && fnAt(functions(f.path), { path: f.path, side: "after", line: r.new })) || (r.old !== null && fnAt(functions(f.path), { path: f.path, side: "before", line: r.old })))));
    return any ? null : undefined;
  }, [now, still, reads, callers, functions, s]);

  const files = (path: string) => ({ path, lit, marked, keep, split, shut: shut.has(path), tip, name: names[path] ?? "", register,
    asking: () => outAt(path) ?? readAt(path), onShut: () => { letGo(); setShut((was) => { const next = new Set(was); if (!next.delete(path)) next.add(path); return next; }); } });
  const side = () => {
    const on = !split;
    setMode(on ? "split" : "unified");
    if (on && !wide && !full) { onFull(true); byMode.current = true; } else if (!on && byMode.current) onFull(false);
  };
  return (
    <AskContext.Provider value={asks}>
    <section className="sl-change" aria-label="The change">
      <div className="sl-bar2">
        <b aria-hidden={!full || undefined}>{full ? <Prose text={title} /> : "The change"}</b><span title={named ? "C comments on the line that stands out, or on the one you are reading" : undefined}>{count(s.files.length, "file")}. Click a line to comment.</span>
        <button type="button" className="sl-btn sl-sbs" aria-pressed={split} title={wide ? undefined : "In the whole window"} onClick={side}>Side by side</button>
        <button type="button" className="sl-btn sl-fullb" aria-pressed={full} title={!full && !wide && !phone && mode === "split" ? "Side by side, as you chose" : undefined} onClick={() => onFull(!full)}>Full size</button>
      </div>
      <div className="sl-scroll" ref={box} onScroll={where} onWheel={letGo} onPointerDown={letGo} onKeyDown={letGo} tabIndex={0} role="group" aria-label="The code">
        <div>
          {s.files.map((f) => <FileDiff key={f.path} file={f} several={s.changelists.length > 1} {...files(f.path)} />)}
          {guests.map((g) => <Guest key={g.path} rows={g.rows} {...files(g.path)} />)}
          {s.reached.length > 0 && <ReachedCode all={s.reached} at={marked[0] && !s.files.some((f) => f.path === marked[0].path) && !guests.some((g) => g.path === marked[0].path) ? marked[0] : null} />}
        </div>
      </div>
      {now && <CallStack reach={now.reach} ways={ways} line={!now.paths} before={before} canShow={canShow} onPick={onPick} asked={!!told}
        onWho={() => {
          const at = now.reach!.at;
          setWho(told ? null : { at, when: whoWhen });
          if (!told && !now.lines.length) onPick(at);      // it is told under that line
        }} />}
      {quiet !== undefined && <CallStack reach={quiet} line={false} before={false} canShow={canShow} onPick={onPick} asked={!!told} none="No function at this line."
        onWho={() => { const at = still ?? reads!.on; setWho(told ? null : { at, when: whoWhen }); }} />}
    </section>
    </AskContext.Provider>
  );
});

/** The function that a line is in, the inner one of two. */
const fnAt = (all: FnAt[], a: At): FnAt | null => all.reduce<FnAt | null>((best, f) => (f.side === a.side && f.first <= a.line && a.line <= f.last && (!best || f.first > best.first) ? f : best), null);
const Fragmented = ({ text }: { text: string }) => <span><Prose text={text} /></span>;

/** "Who calls it?" under a question to the AI, which costs no call, where the call stack doesn't have it. */
function Who(p: Omit<React.ComponentProps<typeof WhoCalls>, "onClose">) {
  const [open, setOpen] = useState(false), button = useRef<HTMLButtonElement>(null);
  return <><button ref={button} type="button" className="sl-btn sl-whob" aria-expanded={open} title="From the code, without the AI" onClick={() => setOpen(!open)}>Who calls it?</button>{open && <WhoCalls {...p} onClose={() => { setOpen(false); button.current!.focus({ preventScroll: true }); }} />}</>;
}
/** Whether somebody writes in the code: then it stays where it is. */
const writes = (el: HTMLElement) => document.activeElement instanceof HTMLTextAreaElement && el.contains(document.activeElement);

/** Where there is no room for two columns of code, and where there is without Full size. */
const PHONE = "(max-width: 820px)", WIDE = "(min-width: 1400px)";
function useMedia(query: string): boolean {
  const [on, setOn] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const q = matchMedia(query), change = () => setOn(q.matches);
    q.addEventListener("change", change);
    return () => q.removeEventListener("change", change);
  }, [query]);
  return on;
}

const NO_KEYS: ReadonlySet<string> = new Set(), none = () => null;
/** The key that a line has in code that the change reaches, which has one version. */
const keyAt = (a: At) => `${a.path}|${a.side === "after" ? "new" : "old"}|${a.line}`;
/** Code that the change reaches and leaves alone, folded: who gets what it changed, and how. What was said in there opens it, until the reader
 * shuts it, and is counted. `at`: a line that is pointed out and
 * that nothing above shows, which opens it too. */
function ReachedCode({ all, at }: { all: Reached[]; at: At | null }) {
  const { lines, drafts, placeOf } = useTalk(), inside = useMemo(() => new Set(all.flatMap((r) => r.rows.map((x) => rowKey(r.path, x)))), [all]);
  const written = useSyncExternalStore(drafts.subscribe, () => drafts.boxes().filter((b) => drafts.own(b) && inside.has(placeOf(b) ?? "")).length);
  const said = [...inside].reduce((n, key) => n + (lines.get(key)?.length ?? 0), 0), notes = [said && count(said, "comment"), written && count(written, "draft")].filter(Boolean).join(", ");
  const key = at && inside.has(keyAt(at)) ? keyAt(at) : null, look = useMemo(() => ({ lit: NO_KEYS, marked: key ? new Set([key]) : undefined, tip: none }), [key]);
  const [set, setOpen] = useState<{ open: boolean; at: At | null } | null>(null), open = set && (!key || set.at === at) ? set.open : !!notes || !!key;
  return (
    <section className="sl-reached">
      <button type="button" aria-expanded={open} onClick={() => setOpen({ open: !open, at })}><span aria-hidden>{open ? "▾" : "▸"}</span> Code this change reaches <small>{count(all.length, "place")}{notes && `, ${notes}`}</small></button>
      {open && all.map((r, i) => {
        const file = r.path && r.label !== r.path, name = `${r.label}${file ? ` in ${r.path}` : ""}`;
        return (
          <section key={i} aria-label={name}>
            <header className="sl-head"><h3 title={r.path}>{spell(r.label)}</h3><span className="sl-counts">{file && spell(r.path)}{r.line !== null && `${file ? ", " : ""}line ${r.line}`}</span>
              <span className="sl-how"><Prose text={r.how} /></span></header>
            {r.rows.length > 0 && <Code path={r.path} rows={r.rows} folds={r.folds} side={null} label={name} look={look} />}
          </section>
        );
      })}
    </section>
  );
}
