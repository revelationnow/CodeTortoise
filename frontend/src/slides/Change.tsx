import { Fragment, memo, type ReactNode, type RefObject, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useDiffMode } from "../board/useDiffMode";
import Code, { type Look } from "../guided/Code";
import Prose from "../guided/Prose";
import { rowKey } from "../guided/anchors";
import { AskContext, useTalk } from "../guided/talk";
import { count, spell } from "../guided/text";
import type { CodeRow, FnAt } from "../guided/types";
import type { Box } from "../lib/drafts";
import { useAway } from "../lib/useAway";
import { useShortcutsOn } from "../workspace/shortcuts";
import CallStack, { SOURCES } from "./CallStack";
import { contentsOf, fnAt, functionsIn, reachedRows, type ReachedRow } from "./contents";
import { type Called, calledAt, calledOn, useCallers } from "./callers";
import { FileDiff, Guest, type Shelf, Visit } from "./FileDiff";
import { type At, sameLine } from "./moment";
import { lineAt } from "./places";
import { type Reach, readReach } from "./reach";
import { guestsOf, sceneRows } from "./talked";
import type { LineAt, Reached, SceneView, Slide } from "./types";
import { type Span, type Spot, spotOf } from "./spot";
import { WhoCalls } from "./WhoCalls";

/** Where in the panel a line that is gone to stands, and where the line that a comment is on is taken to be when none stands out. */
const LIT = 0.32, READ = 0.36;
/** Farther than this it jumps there, for nobody can follow so long a way. */
const FAR = 1500;
/** Words that only name the code they stand at, which its header does, or quote it. */
const ONLY_NAMES = /^\s*`[^`]*`(\s*,\s*`[^`]*`)*(\s*:\s*`[^`]*`)?\s*$|^\s*:\s*`[^`]*`\s*$/;

/** The comment an address leads to, and the line it stands on. `draft`: it goes to what the reader has written there, by its key. */
export interface Target { id: number; line: At | null; draft?: string }
/** What runs at this moment, and how it was reached. `key`: which moment it is, whatever becomes known of it since. `paths`: whether any
 * line of the topic has a known call path. */
export interface Now { key: string; lines: At[]; reach: Reach | null; paths: boolean; ran: boolean; values: { name: string; was: string; value: string }[] }

/** The code of a batch, every file in one scroll. It follows the animation: the line that runs is lit and in sight, with what is said of it and
 * what it changes, and under the code stands how it was reached. `now` null: nothing plays here. Until something runs, the first line
 * the topic speaks of is marked, and after it the one that ran last. `scene`: the one that is shown, whose code stands here too. `title`: the batch and the topic, for the panel alone in the window. `to`: the comment an address leads to, whose
 * line it goes to first. `ways`: all that the call stack gets to show here, by which it is as high at every moment; null: that isn't known in time. `still`: nothing plays, so the call stack is of the function of this line, null: of the one that is read. `comment`: opens a box on the line that stands out, where it is in sight, else on the one that is being read. */
export default memo(function Change({ slide: s, scene, lines, runs, ways, before, now, still, full, onFull, topic, title, to, comment }:
  { still: At | null | undefined; slide: Slide; scene: SceneView | null; topic: number; title: string; to: Target | null; comment: React.MutableRefObject<(() => boolean) | null>; lines: LineAt[]; runs: At[]; ways: Reach[] | null; before: boolean; now: Now | null; full: boolean; onFull: (on: boolean) => void }) {
  const [mode, setMode] = useDiffMode(), named = useShortcutsOn(), phone = useMedia(PHONE), wide = useMedia(WIDE), split = mode === "split" && !phone && (wide || full);
  const byMode = useRef(false);                            // Side by side opened Full size, which goes with it
  if (!full) byMode.current = false;
  const [shut, setShut] = useState<ReadonlySet<string>>(() => new Set()), [names, setNames] = useState<Record<string, string>>({}), [olds, setOlds] = useState<Record<string, boolean>>({});       // whether it is the function in the old code
  // a call that was clicked, or the line of the comment that was asked for, until something else runs
  const [picked, setPicked] = useState<{ at: At; when: string } | null>(() => to?.line ? { at: to.line, when: now?.key ?? "" } : null), came = useRef(to);
  const [who, setWho] = useState<Who | null>(null);                   // who calls a function, which the reader asked: until they shut it, go on or something else runs
  const [left, setLeft] = useState<{ key: string; y: number; of: string } | null>(null), from = left?.of === title ? left : null, stays = useRef(false);     // where they were when they went to a caller
  const when = now?.key ?? "", pick = picked?.when === when ? picked.at : null, asksAt = `${title}|${when}`, told = who?.of === asksAt ? who : null;
  const [reads, setReads] = useState<{ fn: FnAt; path: string; on: At } | null>(null);        // the function that is read
  const box = useRef<HTMLDivElement>(null), panel = useRef<HTMLElement>(null), shelves = useRef(new Map<string, Shelf>()), pinned = useRef(true);
  const { of, load, functions: known, placeOf, index } = useTalk(), callers = useCallers(), functions = useCallback((path: string) => functionsIn(known(path), callers, path), [known, callers]);
  /** The line that was gone to, and how far below the panel's top it comes to stand (`off`: how far it is from there yet; `there`: it has arrived). Its function is the one that is read, whatever stands on top, until the reader scrolls. */
  const went = useRef<{ at: At; find: string; y: number; off: number; there: boolean } | null>(null);

  if (came.current !== to) { came.current = to; if (to?.line) setPicked({ at: to.line, when }); }
  const [on, setOn] = useState(topic);
  if (on !== topic) {                                   // what was gone to belongs to the topic before. One that is about no line leads nowhere
    setOn(topic);
    if (!to?.line) { setPicked(null); stays.current = !lines.length; }
  }

  const lit = useMemo(() => now?.lines ?? [], [now]);
  const ended = now?.reach?.when === "last" ? now.reach.at : null;                            // nothing runs any more, or not yet again: where it was
  const marked = useMemo(() => (pick ? [pick] : !now?.ran ? lines.slice(0, 1) : ended ? [ended] : []), [pick, now?.ran, lines, ended]);
  const goes = useMemo(() => (pick ? [pick] : [...lit, ...marked]), [pick, when, JSON.stringify([lit, marked])]);       // eslint-disable-line react-hooks/exhaustive-deps -- what it goes to: the callers that come late lead nobody back to it
  const keep = useMemo(() => [...runs, ...lines], [runs, lines]);
  // the files that the reader went to and that nothing here has: they stay, each once, with all of its text; `lost`: those that can't be had
  const [visits, setVisits] = useState<string[]>([]), [lost, setLost] = useState<ReadonlySet<string>>(() => new Set()), isLost = useCallback((path: string) => setLost((was) => new Set(was).add(path)), []);
  const inScene = useMemo(() => guestsOf(s, scene), [s, scene]);
  const guests = useMemo(() => inScene.filter((path) => !visits.includes(path)).map((path) => ({ path, rows: sceneRows(scene!, path) })), [inScene, scene, visits]);
  useEffect(() => { if (picked && of.changed.has(picked.at.path)) load(picked.at.path); }, [picked, load, of]);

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
  /** The first line of a file that is in sight under its header, which stays on top. */
  const topAt = useCallback((path: string): string | null => {
    const el = box.current!.querySelector(`[data-path="${CSS.escape(path)}"]`), all = el?.querySelectorAll<HTMLElement>("[data-key]");
    if (!all?.length) return null;
    const y = el!.querySelector(".sl-head")!.getBoundingClientRect().bottom + 4;
    let a = 0, b = all.length - 1;
    while (a < b) { const mid = (a + b) >> 1; if (all[mid].getBoundingClientRect().bottom > y) b = mid; else a = mid + 1; }
    return all[a].dataset.key!;
  }, []);
  const held = useRef<{ el: Element; y: number } | null>(null), putAgain = useRef<(() => void) | null>(null);        // places the answer anew, once the code has come to its line
  const deep = (el: Element) => el.getBoundingClientRect().top - box.current!.getBoundingClientRect().top + box.current!.scrollTop;
  /** What is read, or written, stays where it is when something comes above it. */
  const hold = useCallback(() => { const h = held.current; if (box.current && h?.el.isConnected) box.current.scrollTop += deep(h.el) - h.y; }, []);
  /** The file that stands at the reading line, or on top. */
  const fileAt = useCallback((deep = READ) => {
    const el = box.current!, y = el.getBoundingClientRect().top + el.clientHeight * deep + 1;
    return [...el.querySelectorAll<HTMLElement>("[data-path]")].filter((s) => s.getBoundingClientRect().top <= y).at(-1)?.dataset.path;
  }, []);
  const read = useRef({ still, functions });               // a file's functions come with its text, which is no reason to go anywhere
  read.current = { still, functions };
  /** The line of a file whose function is read. */
  const readIn = useCallback((path: string): At | null => (went.current?.at.path === path ? went.current.at : lineAt(topAt(path))), [topAt]);
  const where = useCallback(() => {
    if (!box.current) return;                              // its last scroll may be told after it is gone
    const { still, functions } = read.current, here = still === null && box.current.clientHeight ? went.current?.at.path ?? fileAt(0) : undefined, on = here ? readIn(here) : null, fn = on && fnAt(functions(on.path), on);
    if (still === null) setReads((was) => (fn ? (was && was.path === on!.path && was.fn.name === fn.name ? was : { fn, path: on!.path, on: on! }) : null));
    const { top, bottom, left } = box.current.getBoundingClientRect(), next: Record<string, string> = {}, old: Record<string, boolean> = {};
    for (const [path, shelf] of shelves.current) {
      const at = box.current.querySelector(`[data-path="${CSS.escape(path)}"]`)?.getBoundingClientRect();
      if (at && at.bottom > top && at.top < bottom) { const at = readIn(path), key = at && shelf.keyOf(at); next[path] = key ? shelf.nameAt(key) : ""; old[path] = at?.side === "before"; }
    }
    const el = (writes(box.current) ? document.activeElement : document.elementFromPoint(left + 60, top + parseFloat(getComputedStyle(box.current).scrollPaddingTop) + 2))?.closest("[data-key], .gd-box, .gd-said");
    held.current = el && box.current.contains(el) ? { el, y: deep(el) } : null;
    setNames((was) => (Object.entries(next).some(([k, v]) => was[k] !== v) ? { ...was, ...next } : was));
    setOlds((was) => (Object.entries(old).some(([k, v]) => was[k] !== v) ? { ...was, ...old } : was));
  }, [readIn, fileAt]);
  /** A scroll that is neither on its way to the line that was gone to nor its end is the reader's; so are lines opened above it that move it away. */
  const onScroll = useCallback(() => {
    const el = box.current, w = went.current;
    if (el?.clientHeight && w) {
      const line = el.querySelector(w.find), off = line ? Math.abs(line.getBoundingClientRect().top - el.getBoundingClientRect().top - w.y) : Infinity;
      if (off <= 2) { w.there = true; putAgain.current?.(); } else if (w.there || off > w.off + 2) went.current = null;          // a press on the way there, as on the header, is no scroll
      w.off = off;
    }
    where();
  }, [where]);
  useLayoutEffect(() => { where(); }, [where, still, functions]);

  const follow = useCallback((smooth: boolean) => {
    const el = box.current;
    if (!el) return;                                       // told of its going, too
    const found = goes.map((at) => ({ at, key: shelves.current.get(at.path)?.keyOf(at) ?? (marked.some((a) => sameLine(a, at)) && el.querySelector(`[data-key="${CSS.escape(keyAt(at))}"]`) ? keyAt(at) : null) })).find((x) => x.key != null), line = found?.key;
    const find = line ? `[data-key="${CSS.escape(line)}"]` : pick && came.current?.id ? `[data-comment="${came.current.id}"]` : "";        // that is in code that the change reaches
    const target = find ? el.querySelector<HTMLElement>(find) : null;
    if (!target || !el.clientHeight || writes(el)) return;
    const from = target.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop, y = Math.max(0, from - el.clientHeight * LIT);
    const far = Math.abs(y - el.scrollTop) > FAR || matchMedia("(prefers-reduced-motion: reduce)").matches;
    el.scrollTo({ top: y, behavior: smooth && !far ? "smooth" : "instant" });
    const end = Math.min(y, el.scrollHeight - el.clientHeight), at = found?.at ?? pick, off = Math.abs(el.scrollTop - end);
    went.current = at && { at, find, y: from - end, off, there: off <= 2 };
  }, [goes, marked, pick]);
  const first = useRef(true), followNow = useRef(follow);
  followNow.current = follow;
  useLayoutEffect(() => {                                  // another line runs: to it, wherever the reader is
    pinned.current = true;
    const hidden = goes.map((a) => a.path).filter((p) => shut.has(p));
    if (hidden.length) setShut(new Set([...shut].filter((p) => !hidden.includes(p))));
    went.current = null;
    hold();                                                // before `where` below takes the place it has got for the one it had
    if (stays.current) pinned.current = false; else follow(!first.current);
    first.current = false;
    where();
  }, [goes]);                                              // eslint-disable-line react-hooks/exhaustive-deps
  useLayoutEffect(() => { stays.current = false; });
  useLayoutEffect(() => { followNow.current(false); where(); }, [split, full, where]);
  useEffect(() => {                                        // a file's text came, or the panel got another size: the line stays where it is, until the reader scrolls
    const el = box.current!, seen = new ResizeObserver(() => { if ((pinned.current || (went.current && !went.current.there)) && !writes(el)) followNow.current(false); else hold(); onScroll(); });
    seen.observe(el);
    seen.observe(el.firstElementChild!);
    return () => seen.disconnect();
  }, [onScroll, hold]);
  const letGo = () => { pinned.current = false; };
  /** The wheel, or a finger that moves it: wherever it was going, it is the reader who scrolls now. */
  const scrolls = () => { letGo(); if (!went.current?.there) went.current = null; };
  const has = useCallback((a: At) => s.files.some((f) => f.path === a.path) || shelves.current.get(a.path)?.keyOf(a) != null
    || (!inScene.includes(a.path) && s.reached.some((r) => r.rows.some((x) => rowKey(r.path, x) === keyAt(a)))), [s, inScene]);
  const canShow = useCallback((a: At) => has(a) || !lost.has(a.path), [has, lost]);
  const onPick = useCallback((at: At) => {
    const runs = now?.lines[0] && sameLine(at, now.lines[0]);
    setPicked(runs ? null : { at, when });
    if (runs) { pinned.current = true; followNow.current(true); where(); }                                         // it stands out already, but the reader may have scrolled away
  }, [now, when, where]);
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
  /** The same function asked again shuts the answer. `up`: it is asked at the call stack, under the code. */
  const ask = useCallback((at: At, name: string, up = false) => {
    setWho((was) => (was?.of === asksAt && was.name === name && was.path === at.path && was.at.side === at.side && was.up === up ? null
      : { called: calledAt(callers, at), at, name, path: at.path, of: asksAt, up }));
  }, [callers, asksAt]);
  const shutWho = useCallback(() => {
    const el = panel.current!, path = told?.path;
    setWho(null);
    el.querySelector<HTMLElement>(told?.up || !path ? ".sl-stack button.sl-unknown" : `[data-path="${CSS.escape(path)}"] .sl-whob`)?.focus({ preventScroll: true });
  }, [told]);
  /** The header that it was asked from is out of sight. Who had the keyboard in the answer has it at the code. */
  const whoGone = useCallback(() => {
    if (panel.current!.querySelector(".sl-told-who")?.contains(document.activeElement)) box.current!.focus({ preventScroll: true });
    setWho(null);
  }, []);
  /** To a caller, with a way back to what is read now. */
  const away = useCallback((at: At) => {
    const el = box.current!, path = fileAt(0), key = path ? topAt(path) : null, row = key && el.querySelector(`[data-key="${CSS.escape(key)}"]`);
    if (row) setLeft((was) => (was?.of === title ? was : { key: key!, y: row.getBoundingClientRect().top - el.getBoundingClientRect().top, of: title }));
    setWho(null);
    if (!has(at)) setVisits((was) => (was.includes(at.path) ? was : [...was, at.path]));
    onPick(at);
  }, [fileAt, topAt, title, onPick, has]);
  const goBack = () => {
    const el = box.current!, row = el.querySelector(`[data-key="${CSS.escape(from!.key)}"]`);
    stays.current = pick !== null;
    pinned.current = false;
    went.current = null;
    setPicked(null);
    setLeft(null);
    if (row) el.scrollTop += row.getBoundingClientRect().top - el.getBoundingClientRect().top - from!.y;
    el.focus({ preventScroll: true });
  };
  const above = useContext(AskContext);
  const asks = useCallback((b: Box) => {
    const key = b.kind === "line" ? placeOf(b) : null, at = lineAt(key);
    if (!at) return above!(b);
    const name = (calledAt(callers, at) ?? fnAt(functions(at.path), at))?.name, all = calledOn(callers, at, index.get(key!)?.text ?? "");
    return { about: name ? `${spell(name)}()` : `line ${at.line}`, more: above!(b).more, names: all.length > 0 && <Names all={all} canShow={canShow} onPick={away} /> };
  }, [above, placeOf, callers, functions, index, canShow, away]);

  const tip = useCallback(({ path, row }: { path: string; row: CodeRow }): ReactNode => {
    const on = (a: At) => a.path === path && (a.side === "after" ? row.new : row.old) === a.line;
    const shining = lit.some(on), says = lines.filter((l) => l.says && !ONLY_NAMES.test(l.says) && on(l));
    if (!shining && !full && !marked.some(on)) return null;
    const values = shining && now?.lines[0] && on(now.lines[0]) ? now.values : [];
    if (!says.length && !values.length) return null;
    return <span className={shining ? "lit" : undefined}>{says.map((l, i) => <Fragmented key={i} text={l.says} />)}
      {values.slice(0, 2).map((v) => <b key={v.name}><Prose text={v.name} />: {v.was && `${v.was} to `}{v.value}</b>)}</span>;
  }, [lit, marked, lines, now, full]);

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
    asking: () => outAt(path) ?? readAt(path), asked: !!told && !told.up && told.path === path && told.name === names[path] && (told.at.side === "before") === !!olds[path],
    onWho: SOURCES.test(path) ? () => { const at = readIn(path); if (at) ask(at, names[path] ?? ""); } : null, onShut: () => { letGo(); setShut((was) => { const next = new Set(was); if (!next.delete(path)) next.add(path); return next; }); } });
  /** To a file without a line that can stand out. */
  const toFile = (path: string) => {
    const el = box.current!, at = el.querySelector(`[data-path="${CSS.escape(path)}"]`);
    pinned.current = false;
    went.current = null;
    if (at) el.scrollTop += at.getBoundingClientRect().top - el.getBoundingClientRect().top;
  };
  const [reached, setReached] = useState(0);               // how often it was asked for from the list
  const toReached = () => { pinned.current = false; went.current = null; setReached((n) => n + 1); };
  useEffect(() => {
    const el = box.current!, at = reached ? el.querySelector<HTMLElement>(".sl-reached") : null;
    if (!at) return;
    el.scrollTop += at.getBoundingClientRect().top - el.getBoundingClientRect().top;
    at.querySelector("button")!.focus({ preventScroll: true });
  }, [reached]);
  const side = () => {
    const on = !split;
    setMode(on ? "split" : "unified");
    if (on && !wide && !full) { onFull(true); byMode.current = true; } else if (!on && byMode.current) onFull(false);
  };
  return (
    <AskContext.Provider value={asks}>
    <section className="sl-change" aria-label="The change" ref={panel}>
      <div className="sl-scroll" ref={box} onScroll={onScroll} onWheel={scrolls} onPointerCancel={scrolls} onPointerDown={letGo} onKeyDown={letGo} tabIndex={0} role="group" aria-label="The code">
        <div>
          {s.files.map((f) => <FileDiff key={f.path} file={f} several={s.changelists.length > 1} {...files(f.path)} />)}
          {guests.map((g) => <Guest key={g.path} rows={g.rows} {...files(g.path)} />)}
          {visits.map((path) => <Visit key={path} mute={!inScene.includes(path)} onGone={isLost} {...files(path)} />)}
          {s.reached.length > 0 && <ReachedCode all={s.reached} asked={reached} files={s.files.map((f) => f.path)} at={marked[0] && !s.files.some((f) => f.path === marked[0].path) && !guests.some((g) => g.path === marked[0].path) && !visits.includes(marked[0].path) ? marked[0] : null} />}
        </div>
      </div>
      {now && <CallStack reach={now.reach} ways={ways} line={!now.paths} before={before} canShow={canShow} onPick={away} onWho={() => ask(now.reach!.at, now.reach!.called!.name, true)} />}
      {quiet !== undefined && <CallStack reach={quiet} line={false} before={false} canShow={canShow} onPick={away} none="No function at this line." onWho={() => ask(quiet!.at, quiet!.called!.name, true)} />}
      {told && <Beside panel={panel} code={box} path={told.path} up={told.up} again={putAgain} onGone={whoGone}><WhoCalls called={told.called ?? calledAt(callers, told.at)} name={told.name} side={told.at.side} canShow={canShow} onPick={away} onClose={shutWho} /></Beside>}
      <div className="sl-bar2">
        {s.files.length > 1 || s.reached.length > 0 ? <Contents slide={s} onPick={onPick} onFile={toFile} onReached={toReached} /> : <small>{count(s.files.length, "file")}</small>}
        <b aria-hidden={!full || undefined}>{full && <Prose text={title} />}</b>
        {from ? <span><button type="button" className="link sl-return" onClick={goBack}>Back to {spell(lineAt(from.key)!.path.split("/").at(-1)!)}:{lineAt(from.key)!.line}</button></span>
          : <span title={named ? "C comments on the line that stands out, or on the one you are reading" : undefined}>Click a line to comment.</span>}
        <button type="button" className="sl-btn sl-sbs" aria-pressed={split} title={wide ? undefined : "In the whole window"} onClick={side}>Side by side</button>
        <button type="button" className="sl-btn sl-fullb" aria-pressed={full} title={!full && !wide && !phone && mode === "split" ? "Side by side, as you chose" : undefined} onClick={() => onFull(!full)}>Full size</button>
      </div>
    </section>
    </AskContext.Provider>
  );
});

const Fragmented = ({ text }: { text: string }) => <span><Prose text={text} /></span>;

/** An answer to "Who calls it?": of which function, `of` which topic and moment, `up`: it was asked at the call stack. */
interface Who { called: Called | null; at: At; name: string; path: string; of: string; up: boolean }

/** Puts an answer over the code where it covers neither the line that runs, with what is said under it, nor the header of the file `path`, nor the one on top: under its header,
 * or over the call stack when it was asked there (`up`); else over the header; else wherever there is room. What has room nowhere scrolls in the widest place.
 * It is put anew when it, the panel or the code in it gets another size, and by `again`, not while the reader scrolls. Once the header that it was asked from is out of sight it is `onGone`. */
function Beside({ panel, code, path, up, again, onGone, children }:
  { panel: RefObject<HTMLElement | null>; code: RefObject<HTMLElement | null>; path: string; up: boolean; again: RefObject<(() => void) | null>; onGone: () => void; children: ReactNode }) {
  const el = useRef<HTMLDivElement>(null), [at, setAt] = useState<Spot | null>(null), gone = useRef(onGone);
  gone.current = onGone;
  useLayoutEffect(() => {
    const box = code.current!, inSight = (e: Element) => { const a = box.getBoundingClientRect(), b = e.getBoundingClientRect(); return b.bottom > a.top + 2 && b.top < a.bottom - 2; };
    const left = () => {                                   // on a phone that shows another part nothing is out of sight
      const head = !up && box.clientHeight > 0 && box.querySelector(`[data-path="${CSS.escape(path)}"] .sl-head`);
      if (head && !inSight(head)) gone.current();
      return head && !inSight(head);
    };
    const put = () => {
      if (!panel.current || !code.current?.clientHeight || left()) return;
      const top = panel.current.getBoundingClientRect().top + panel.current.clientTop, area = code.current.getBoundingClientRect(), span = (e: Element): Span => { const b = e.getBoundingClientRect(); return { top: b.top - top, bottom: b.bottom - top }; };
      const head = code.current.querySelector(`[data-path="${CSS.escape(path)}"] .sl-head`);
      const onTop = [...code.current.querySelectorAll(".sl-head")].find((h) => inSight(h) && h.getBoundingClientRect().top <= area.top + 1), lit = [...code.current.querySelectorAll(".gd-line.lit, .gd-tip > .lit"), ...(onTop && onTop !== head ? [onTop] : [])].map(span);
      const next = spotOf(el.current!.firstElementChild!.getBoundingClientRect().height + 1, { top: area.top - top, bottom: area.bottom - top }, head && span(head), lit, up);
      setAt((was) => (was && was.top === next.top && was.high === next.high && was.over === next.over ? was : next));
    };
    put();
    const seen = new ResizeObserver(put);
    for (const e of [panel.current!, box, el.current!.firstElementChild!]) seen.observe(e);
    again.current = put;
    box.addEventListener("scroll", left, { passive: true });
    return () => { seen.disconnect(); again.current = null; box.removeEventListener("scroll", left); };
  }, [panel, code, path, up, again]);
  return <div ref={el} className={`sl-told-who${at?.over ? " up" : ""}`} style={at ? { top: at.top, height: at.high } : { visibility: "hidden" }}>{children}</div>;
}

/** The files of the batch and the functions that it changes in them, from the panel's own bar. Each leads to its first changed line. Over them is the way
 * to the code that the change reaches, which stands under all of theirs. */
function Contents({ slide: s, onPick, onFile, onReached }: { slide: Slide; onPick: (at: At) => void; onFile: (path: string) => void; onReached: () => void }) {
  const [open, setOpen] = useState(false), { functions } = useTalk(), button = useRef<HTMLButtonElement>(null), all = useMemo(() => (open ? contentsOf(s.files, functions) : []), [open, s, functions]);
  const shut = useCallback(() => setOpen(false), []);
  useAway(open, () => { setOpen(false); button.current!.focus({ preventScroll: true }); }, ".sl-files, .sl-filesb");
  const go = (path: string, at: At | null) => { shut(); if (at) onPick(at); else onFile(path); button.current!.focus({ preventScroll: true }); };
  return (
    <>
      <button ref={button} type="button" className="link sl-filesb" aria-expanded={open} onClick={() => setOpen(!open)}>{count(s.files.length, "file")}</button>
      {open && (
        <ul className="sl-files" aria-label="Files and changed functions">
          {s.reached.length > 0 && <li><button type="button" className="sl-toreached" onClick={() => { shut(); onReached(); }}>Code this change reaches: {count(s.reached.length, "place")}</button></li>}
          {all.map((f) => (
            <li key={f.path}>
              <button type="button" className="sl-path" title={f.path} onClick={() => go(f.path, f.at)}><bdi>{spell(f.path)}</bdi></button>
              {f.functions.length > 0 && <ul>{f.functions.map((x, i) => <li key={i}><button type="button" className="sl-in" title={`${x.name}()`} onClick={() => go(f.path, x.at)}><span>{spell(x.name)}()</span>{x.more && <small> {x.more}</small>}</button></li>)}</ul>}
            </li>))}
        </ul>)}
    </>
  );
}

/** The functions that a line names, under a comment on it: who calls them, answered from the code. One of a name that several have says where it is. */
function Names({ all, ...places }: { all: Called[]; canShow: (at: At) => boolean; onPick: (at: At) => void }) {
  const [open, setOpen] = useState<Called | null>(null), list = useRef<HTMLDivElement>(null), says = (f: Called) => `Who calls ${spell(f.name)}()?`;
  useEffect(() => { if (open) list.current!.querySelector(".sl-who")!.scrollIntoView({ block: "nearest" }); }, [open]);                  // it was asked for: all of it is in sight
  return (
    <div className="sl-names-on" ref={list}>
      {all.map((f, i) => <button key={i} type="button" className="link sl-whob" aria-expanded={open === f} title="From the code, without the AI" onClick={() => setOpen(open === f ? null : f)}>{says(f)}{all.some((x) => x !== f && x.name === f.name) && <small> {spell(f.path.split("/").at(-1)!)}:{f.first}</small>}</button>)}
      {open && <WhoCalls called={open} {...places} onClose={() => { const i = all.indexOf(open); setOpen(null); list.current!.querySelectorAll<HTMLElement>(".sl-whob")[i]?.focus({ preventScroll: true }); }} />}
    </div>
  );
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
 * shuts it, and is counted. `at`: a line that is pointed out and that nothing above shows, which opens it too, as does who asks for it (`asked`). */
function ReachedCode({ all, files, at, asked }: { all: Reached[]; files: string[]; at: At | null; asked: number }) {
  const { lines, drafts, placeOf } = useTalk(), inside = useMemo(() => keysIn(all), [all]), rows = useMemo(() => reachedRows(all, files), [all, files.join("\n")]);       // eslint-disable-line react-hooks/exhaustive-deps
  const drafted = useSyncExternalStore(drafts.subscribe, () => JSON.stringify(drafts.boxes().filter((b) => drafts.own(b)).map((b) => placeOf(b) ?? "").filter((k) => inside.has(k)))), written: string[] = useMemo(() => JSON.parse(drafted), [drafted]);
  const noted = (keys: ReadonlySet<string>) => [[...keys].reduce((n, key) => n + (lines.get(key)?.length ?? 0), 0), written.filter((k) => keys.has(k)).length] as const;
  const [said, own] = noted(inside), notes = [said && count(said, "comment"), own && count(own, "draft")].filter(Boolean).join(", ");
  const key = at && inside.has(keyAt(at)) ? keyAt(at) : null, look = useMemo(() => ({ lit: NO_KEYS, marked: key ? new Set([key]) : undefined, tip: none }), [key]);
  const [set, setOpen] = useState<{ open: boolean; at: At | null } | null>(null), [was, setWas] = useState(false), open = set && (!key || set.at === at) ? set.open : was || !!notes || !!key;
  if (open && !was) setWas(true);                          // what stood open doesn't shut by itself: the code would move
  const [last, setLast] = useState(asked);
  if (last !== asked) { setLast(asked); setOpen({ open: true, at }); }
  return (
    <section className="sl-reached">
      <button type="button" aria-expanded={open} onClick={() => setOpen({ open: !open, at })}><span aria-hidden>{open ? "▾" : "▸"}</span> Code this change reaches <small>{count(all.length, "place")}{notes && `, ${notes}`}</small></button>
      {open && rows.map((r) => {
        const keys = r.places.length > 1 ? keysIn(r.places) : NO_KEYS, [said, own] = noted(keys);
        return <ReachedPlace key={`${r.label}|${r.path}|${r.changed}`} row={r} look={look} pointed={key !== null && keys.has(key) ? key : null} noted={said + own > 0} />;
      })}
    </section>
  );
}
const keysIn = (all: Reached[]) => new Set(all.flatMap((r) => r.rows.map((x) => rowKey(r.path, x))));

/** One function that the change reaches, with its code. Where it does so at several places they are one row, which opens, each with its line and what it does there; what was said there, or is
 * pointed out, opens it, until the reader shuts it. */
function ReachedPlace({ row: r, look, pointed, noted }: { row: ReachedRow; look: Look; pointed: string | null; noted: boolean }) {
  const many = r.places.length > 1, file = r.path && r.label !== r.path, name = `${r.label}${file ? ` in ${r.path}` : ""}`, line = many ? null : r.places[0].line;
  const [set, setOpen] = useState<{ open: boolean; pointed: string | null } | null>(null), [was, setWas] = useState(false), open = !many || (set && (!pointed || set.pointed === pointed) ? set.open : was || noted || !!pointed);
  if (open && !was) setWas(true);
  return (
    <section aria-label={name}>
      <header className="sl-head">
        <h3 title={r.path}>{many ? <button type="button" aria-expanded={open} onClick={() => setOpen({ open: !open, pointed })}><span aria-hidden>{open ? "▾" : "▸"} </span>{spell(r.label)}<small> {count(r.places.length, "place")}</small></button> : spell(r.label)}</h3>
        <span className="sl-counts">{file && spell(r.path)}{line !== null && `${file ? ", " : ""}line ${line}`}</span><span className="sl-how"><Prose text={r.how} /></span>
      </header>
      {open && r.places.map((p, i) => (
        <Fragment key={i}>
          {many && <p className="sl-place">{p.line !== null && <b>line {p.line}</b>}<span><Prose text={p.how} /></span></p>}
          {p.rows.length > 0 && <Code path={p.path} rows={p.rows} folds={p.folds} side={null} label={many ? `${name}, line ${p.line}` : name} look={look} />}
        </Fragment>))}
    </section>
  );
}
